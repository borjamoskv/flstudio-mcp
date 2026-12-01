# name=Antigravity MCP Controller
# deviceNameMatches=Antigravity MCP Out, Antigravity*
# url=https://github.com/borjamoskv/flstudio-mcp
#
# Antigravity MCP <-> FL Studio controller script (v9.0, protocol 1).
#
# Primary path: SysEx commands with (session, request_id). Every command is
# executed through the FL Studio MIDI scripting API, the resulting state is
# read back through the same API, and an ACK JSON is written to a private
# per-user directory (~/.antigravity_mcp/acks, mode 0700/0600). The MCP server
# treats a command as done only when that ACK matches what was requested.
#
# Every FL API call in this file is checked in CI against the published
# FL Studio API stubs (tests/test_fl_api_conformance.py).
#
# Legacy path: the original per-channel CC map is still handled (fixed) for
# external controllers / fl_send_raw_midi, but it has no ACK.

import json
import time

import arrangement
import channels
import device
import general
import midi
import mixer
import transport
import ui

try:
    import os
except ImportError:  # very old FL builds ship a reduced stdlib
    os = None

SCRIPT_VERSION = "9.0"

# ── protocol constants (keep in sync with antigravity_protocol.py) ─────────
HEADER = (0x7D, 0x41, 0x47)
PROTOCOL_VERSION = 1
OP_HELLO = 0x01
OP_MIXER_VOLUME = 0x10
OP_MIXER_PAN = 0x11
OP_MIXER_MUTE = 0x12
OP_MIXER_SOLO = 0x13
OP_MIXER_STEREO_SEP = 0x14
OP_MIXER_ROUTE = 0x15
OP_MIXER_SELECT = 0x16
OP_TEMPO = 0x20
OP_TRANSPORT = 0x21
OP_UNDO = 0x22
OP_CHANNEL = 0x30
OP_MARKER = 0x31
OP_WINDOW = 0x32
OP_READ_STATE = 0x40
SCALE = 1000000

_last_telemetry_time = 0.0
_session = None  # last server session seen in a valid frame


def _simulated():
    return bool(getattr(general, "ANTIGRAVITY_SIMULATED_HOST", False))


# ── private runtime directory ──────────────────────────────────────────────
def _runtime_dir():
    if os is None:
        return None
    base = os.environ.get("ANTIGRAVITY_RUNTIME_DIR") or os.path.join(os.path.expanduser("~"), ".antigravity_mcp")
    try:
        if not os.path.isdir(base):
            os.makedirs(base, 0o700)
        st = os.lstat(base)
        if hasattr(os, "getuid") and st.st_uid != os.getuid():
            return None
        if os.name == "posix" and (st.st_mode & 0o077):
            os.chmod(base, 0o700)
        return base
    except OSError:
        return None


def _write_private_json(path, data):
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f)
    os.replace(tmp, path)


# ── telemetry ──────────────────────────────────────────────────────────────
def _tempo():
    t = mixer.getCurrentTempo()
    # Some FL builds report BPM, others BPM*1000. Normalise and keep raw.
    return (t / 1000.0 if t > 1000 else float(t)), t


def _versions():
    return {
        "fl_version": ui.getVersion(),
        "fl_major": ui.getVersion(0),
        "api_version": general.getVersion(),
        "script_version": SCRIPT_VERSION,
        "simulated": _simulated(),
    }


def UpdateTelemetry(force=False):
    global _last_telemetry_time
    now = time.time()
    if not force and (now - _last_telemetry_time < 0.5):
        return
    _last_telemetry_time = now
    base = _runtime_dir()
    if base is None:
        return
    try:
        bpm, _raw = _tempo()
        data = {
            "session": _session,
            "timestamp": now,
            "bpm": round(bpm, 3),
            "is_playing": bool(transport.isPlaying()),
            "is_recording": bool(transport.isRecording()),
            "loop_mode": transport.getLoopMode(),
            "song_pos": round(transport.getSongPos(), 6),
            "focused_track": mixer.trackNumber(),
            "master_volume": round(mixer.getTrackVolume(0), 6),
            "master_pan": round(mixer.getTrackPan(0), 6),
            "channel_count": channels.channelCount(),
            "selected_channel": channels.selectedChannel(),
            "status": "LIVE_DAW_CONNECTED",
        }
        data.update(_versions())
        _write_private_json(os.path.join(base, "telemetry.json"), data)
    except Exception as e:  # never break FL's UI loop
        print("[Antigravity MCP] telemetry error: %s" % e)


# ── command execution (each returns (ok, readback_dict, error)) ────────────
def _u(data, off, n):
    v = 0
    for i in range(n):
        v = (v << 7) | data[off + i]
    return v


def _check_track(t):
    n = mixer.trackCount()
    if t < 0 or t >= n:
        raise ValueError("mixer track %d out of range (trackCount=%d)" % (t, n))


def _check_channel(c):
    n = channels.channelCount()
    if c < 0 or c >= n:
        raise ValueError("channel %d out of range (channelCount=%d)" % (c, n))


def _route_matrix():
    n = mixer.trackCount()
    return set((s, d) for s in range(n) for d in range(n) if s != d and mixer.getRouteSendActive(s, d))


def _exec(op, p):
    if op == OP_HELLO:
        return True, _versions(), None
    if op == OP_READ_STATE:
        bpm, raw = _tempo()
        return True, {"bpm": bpm, "tempo_raw": raw, "is_playing": bool(transport.isPlaying()),
                      "title": ui.getProgTitle(), "changed_flag": general.getChangedFlag(),
                      "mixer_tracks": mixer.trackCount(), "channels": channels.channelCount()}, None

    if op == OP_MIXER_VOLUME:
        t, mode, v = _u(p, 0, 2), p[2], _u(p, 3, 3)
        _check_track(t)
        before = mixer.getTrackVolume(t)
        if mode == 0:
            target = v / float(SCALE)
            mixer.setTrackVolume(t, target)
            rb = mixer.getTrackVolume(t)
            ok = abs(rb - target) < 0.002
        else:
            target_db = v / 1000.0 - 100.0
            lo, hi = 0.0, 1.0
            mixer.setTrackVolume(t, hi)
            if mixer.getTrackVolume(t, 1) < target_db - 0.05:
                return False, {"max_db": mixer.getTrackVolume(t, 1)}, "target dB above fader maximum"
            for _ in range(30):  # bisection on FL's own fader->dB curve
                mid = (lo + hi) / 2.0
                mixer.setTrackVolume(t, mid)
                if mixer.getTrackVolume(t, 1) < target_db:
                    lo = mid
                else:
                    hi = mid
            mixer.setTrackVolume(t, hi)
            rb = mixer.getTrackVolume(t)
            ok = abs(mixer.getTrackVolume(t, 1) - target_db) < 0.05
        return ok, {"track": t, "fader": rb, "db": mixer.getTrackVolume(t, 1), "before": before}, None if ok else "read-back mismatch"

    if op == OP_MIXER_PAN:
        t, target = _u(p, 0, 2), _u(p, 2, 3) / float(SCALE) - 1.0
        _check_track(t)
        before = mixer.getTrackPan(t)
        mixer.setTrackPan(t, target)
        rb = mixer.getTrackPan(t)
        ok = abs(rb - target) < 0.002
        return ok, {"track": t, "pan": rb, "before": before}, None if ok else "read-back mismatch"

    if op == OP_MIXER_STEREO_SEP:
        t, target = _u(p, 0, 2), _u(p, 2, 3) / float(SCALE) - 1.0
        _check_track(t)
        before = mixer.getTrackStereoSep(t)
        mixer.setTrackStereoSep(t, target)
        rb = mixer.getTrackStereoSep(t)
        ok = abs(rb - target) < 0.002
        return ok, {"track": t, "stereo_sep": rb, "before": before}, None if ok else "read-back mismatch"

    if op == OP_MIXER_MUTE:
        t, on = _u(p, 0, 2), bool(p[2])
        _check_track(t)
        before = bool(mixer.isTrackMuted(t))
        mixer.muteTrack(t, 1 if on else 0)
        rb = bool(mixer.isTrackMuted(t))
        return rb == on, {"track": t, "muted": rb, "before": before}, None if rb == on else "read-back mismatch"

    if op == OP_MIXER_SOLO:
        t, on = _u(p, 0, 2), bool(p[2])
        _check_track(t)
        before = bool(mixer.isTrackSolo(t))
        mixer.soloTrack(t, 1 if on else 0)
        rb = bool(mixer.isTrackSolo(t))
        return rb == on, {"track": t, "solo": rb, "before": before}, None if rb == on else "read-back mismatch"

    if op == OP_MIXER_ROUTE:
        src, dst, on = _u(p, 0, 2), _u(p, 2, 2), bool(p[4])
        _check_track(src)
        _check_track(dst)
        if src == dst:
            return False, {}, "cannot route a track to itself"
        before = _route_matrix()
        mixer.setRouteTo(src, dst, on)
        mixer.afterRoutingChanged()
        after = _route_matrix()
        added, removed = sorted(after - before), sorted(before - after)
        active = bool(mixer.getRouteSendActive(src, dst))
        was_active = (src, dst) in before
        expected_change = {(src, dst)}
        spurious = [r for r in added + removed if r not in expected_change]
        ok = active == on and not spurious
        rb = {"src": src, "dst": dst, "active": active, "added": added, "removed": removed, "spurious": spurious,
              "before": was_active}
        return ok, rb, None if ok else ("spurious routes changed" if spurious else "read-back mismatch")

    if op == OP_MIXER_SELECT:
        t = _u(p, 0, 2)
        _check_track(t)
        mixer.setTrackNumber(t)
        rb = mixer.trackNumber()
        return rb == t, {"focused_track": rb}, None if rb == t else "read-back mismatch"

    if op == OP_TEMPO:
        target = _u(p, 0, 3) / 1000.0
        before, _ = _tempo()
        general.processRECEvent(midi.REC_Tempo, int(round(target * 1000)), midi.REC_Control | midi.REC_UpdateControl)
        bpm, raw = _tempo()
        ok = abs(bpm - target) < 0.01
        return ok, {"bpm": bpm, "tempo_raw": raw, "before": before}, None if ok else "read-back mismatch"

    if op == OP_TRANSPORT:
        a = p[0]
        if a == 1:  # play (idempotent)
            if not transport.isPlaying():
                transport.start()
            rb = bool(transport.isPlaying())
            return rb, {"is_playing": rb}, None if rb else "not playing after start"
        if a == 2:  # pause: start() toggles play/pause
            if transport.isPlaying():
                transport.start()
            rb = bool(transport.isPlaying())
            return not rb, {"is_playing": rb}, None if not rb else "still playing"
        if a == 3:
            transport.stop()
            rb = bool(transport.isPlaying())
            return not rb, {"is_playing": rb, "song_pos": transport.getSongPos()}, None if not rb else "still playing"
        if a == 4:
            before = bool(transport.isRecording())
            transport.record()
            rb = bool(transport.isRecording())
            return rb != before, {"is_recording": rb}, None if rb != before else "record state unchanged"
        if a == 5:
            before = transport.getLoopMode()
            transport.setLoopMode()
            rb = transport.getLoopMode()
            return rb != before, {"loop_mode": rb}, None if rb != before else "loop mode unchanged"
        if a == 6:
            before = bool(ui.isMetronomeEnabled())
            transport.globalTransport(midi.FPT_Metronome, 1)
            rb = bool(ui.isMetronomeEnabled())
            return rb != before, {"metronome": rb}, None if rb != before else "metronome unchanged"
        if a == 7:
            transport.globalTransport(midi.FPT_Save, 1)
            rb = general.getChangedFlag()
            return rb == 0, {"changed_flag": rb}, None if rb == 0 else "project still marked as changed"
        return False, {}, "unknown transport action %d" % a

    if op == OP_UNDO:
        before = general.getUndoHistoryPos()
        if p[0] == 0:
            general.undoUp()      # undo
        else:
            general.undoDown()    # redo
        rb = general.getUndoHistoryPos()
        return rb != before, {"undo_pos_before": before, "undo_pos": rb}, None if rb != before else "nothing to undo/redo"

    if op == OP_CHANNEL:
        c, action, val = _u(p, 0, 2), p[2], bool(p[3])
        _check_channel(c)
        if action == 0:
            channels.selectOneChannel(c)
            rb = channels.selectedChannel()
            return rb == c, {"selected_channel": rb}, None if rb == c else "read-back mismatch"
        if action == 1:
            channels.muteChannel(c, 1 if val else 0)
            rb = bool(channels.isChannelMuted(c))
            return rb == val, {"channel": c, "muted": rb}, None if rb == val else "read-back mismatch"
        if action == 2:
            if bool(channels.isChannelSolo(c)) != val:
                channels.soloChannel(c)  # toggles; second arg would be useGlobalIndex
            rb = bool(channels.isChannelSolo(c))
            return rb == val, {"channel": c, "solo": rb}, None if rb == val else "read-back mismatch"
        return False, {}, "unknown channel action %d" % action

    if op == OP_MARKER:
        a = p[0]
        if a in (1, 2):
            before = transport.getSongPos()
            arrangement.jumpToMarker(-1 if a == 1 else 1, False)
            rb = transport.getSongPos()
            return rb != before, {"song_pos_before": before, "song_pos": rb}, None if rb != before else "no marker in that direction"
        if a == 3:
            before = transport.getLoopMode()
            transport.setLoopMode()
            rb = transport.getLoopMode()
            return rb != before, {"loop_mode": rb}, None if rb != before else "mode unchanged"
        return False, {}, "unknown marker action %d" % a

    if op == OP_WINDOW:
        w = p[0]
        if w > 4:
            return False, {}, "unknown window %d" % w
        ui.showWindow(w)
        ui.setFocused(w)
        rb = bool(ui.getFocused(w))
        return rb, {"window": w, "focused": rb}, None if rb else "window not focused"

    return False, {}, "unknown op 0x%02x" % op


READ_ONLY_OPS = (OP_HELLO, OP_READ_STATE)


def _safe_to_edit():
    # general.safeToEdit exists since API 29; older builds have no such gate.
    fn = getattr(general, "safeToEdit", None)
    return True if fn is None else bool(fn())


def _ack(session, request, op, ok, readback, error, blocked=False):
    base = _runtime_dir()
    if base is None:
        return
    acks = os.path.join(base, "acks")
    try:
        if not os.path.isdir(acks):
            os.makedirs(acks, 0o700)
        data = {"session": session, "request": request, "op": op, "ok": bool(ok),
                "readback": readback, "error": error, "blocked": bool(blocked), "timestamp": time.time(),
                "simulated": _simulated()}
        _write_private_json(os.path.join(acks, "%07x-%06x.json" % (session, request)), data)
    except Exception as e:
        print("[Antigravity MCP] ACK write failed: %s" % e)


def OnSysEx(event):
    global _session
    data = list(event.sysex or [])
    if data and data[0] == 0xF0:
        data = data[1:]
    if data and data[-1] == 0xF7:
        data = data[:-1]
    if len(data) < 12 or tuple(data[:3]) != HEADER:
        return  # not ours: leave unhandled
    event.handled = True
    if data[3] != PROTOCOL_VERSION or any(b > 0x7F for b in data):
        return
    op, session, request, payload = data[4], _u(data, 5, 4), _u(data, 9, 3), data[12:]
    _session = session
    blocked = False
    if op not in READ_ONLY_OPS and not _safe_to_edit():
        ok, readback, error, blocked = False, {}, "FL Studio is not safe to edit right now (general.safeToEdit() is False)", True
    else:
        try:
            ok, readback, error = _exec(op, payload)
        except Exception as e:  # report, never crash FL
            ok, readback, error = False, {}, "%s: %s" % (type(e).__name__, e)
    _ack(session, request, op, ok, readback, error, blocked)
    UpdateTelemetry(force=True)


# ── FL lifecycle callbacks ─────────────────────────────────────────────────
def OnInit():
    print("[Antigravity MCP] controller v%s initialised (%s)" % (SCRIPT_VERSION, ui.getVersion()))
    device.setHasMeters()
    ui.setHintMsg("Antigravity MCP %s connected" % SCRIPT_VERSION)
    UpdateTelemetry(force=True)


def OnDeInit():
    ui.setHintMsg("Antigravity MCP disconnected")
    base = _runtime_dir()
    if base is not None:
        try:
            _write_private_json(os.path.join(base, "telemetry.json"),
                                {"session": _session, "timestamp": time.time(), "status": "DISCONNECTED"})
        except Exception:
            pass


def OnRefresh(flags):
    UpdateTelemetry()


def OnIdle():
    UpdateTelemetry()


# ── legacy CC path (no ACK; kept for external controllers) ─────────────────
def OnMidiMsg(event):
    if event.handled or (event.status & 0xF0) != midi.MIDI_CONTROLCHANGE:
        return
    ch, cc, val = event.status & 0x0F, event.data1, event.data2
    try:
        _legacy_cc(event, ch, cc, val)
    except Exception as e:
        print("[Antigravity MCP] legacy CC error: %s" % e)
    if event.handled:
        UpdateTelemetry(force=True)


def _legacy_cc(event, ch, cc, val):
    n_tracks = mixer.trackCount()
    if ch in (0, 1, 2, 3, 4, 8, 9) and cc >= n_tracks:
        return
    if ch == 0:
        mixer.setTrackVolume(cc, val / 127.0)
    elif ch == 1:
        mixer.setTrackPan(cc, max(-1.0, (val - 64) / 63.0))
    elif ch == 2:
        mixer.muteTrack(cc, 1 if val > 64 else 0)
    elif ch == 3:
        mixer.soloTrack(cc, 1 if val > 64 else 0)
    elif ch == 4:
        mixer.setTrackStereoSep(cc, max(-1.0, (val - 64) / 63.0))
    elif ch == 6:
        group, idx = cc // 16, cc % 16
        if group > 2 or idx >= channels.channelCount():
            return
        if group == 0:
            channels.selectOneChannel(idx)
        elif group == 1:
            channels.muteChannel(idx, 1 if val > 64 else 0)
        elif bool(channels.isChannelSolo(idx)) != (val > 64):
            channels.soloChannel(idx)
    elif ch == 7:
        if cc in (1, 2):
            arrangement.jumpToMarker(-1 if cc == 1 else 1, False)
        elif cc == 3:
            transport.setLoopMode()
        else:
            return
    elif ch == 8:
        if val >= n_tracks or val == cc:
            return
        mixer.setRouteTo(cc, val, True)
        mixer.afterRoutingChanged()
    elif ch == 9:
        mixer.setTrackNumber(cc)
    elif ch == 10:
        if cc > 4:
            return
        ui.showWindow(cc)
        ui.setFocused(cc)
    elif ch == 15:
        if cc == 10:
            if (val > 64) != bool(transport.isPlaying()):
                transport.start()
        elif cc == 11:
            transport.stop()
        elif cc == 12:
            transport.record()
        elif cc == 13:
            transport.setLoopMode()
        elif cc == 14:
            transport.globalTransport(midi.FPT_Metronome, 1)
        elif cc == 15:
            general.processRECEvent(midi.REC_Tempo, (val + 60) * 1000, midi.REC_Control | midi.REC_UpdateControl)
        elif cc == 16:
            general.undoUp()
        elif cc == 17:
            general.undoDown()
        elif cc == 19:
            transport.globalTransport(midi.FPT_Save, 1)
        else:
            return  # CC18 (route from focused track) removed: it created spurious routes
    else:
        return
    event.handled = True
