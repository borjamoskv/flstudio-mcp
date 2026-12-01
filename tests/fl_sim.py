"""
Simulated FL Studio host for tests.

Provides stateful fake versions of the FL scripting modules, loads the REAL
hardware/device_Antigravity_MCP.py against them and exposes a fake MIDI port
whose send() delivers SysEx to the script's OnSysEx, closing the loop
server -> SysEx -> FL script -> FL API -> read-back -> ACK file -> server.

Everything here is SIMULATED: the device script reports simulated=True and
the server labels results SIMULATED, never PASS_VERIFIED. Passing these tests
is not evidence that the bridge works inside a real FL Studio.
"""

from __future__ import annotations

import importlib.util
import math
import sys
import types
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEVICE_SCRIPT = REPO / "hardware" / "device_Antigravity_MCP.py"
FL_MODULES = ("arrangement", "channels", "device", "general", "midi", "mixer", "transport", "ui")
SIM_DB_K = 5.6 / math.log10(1.25)  # sim-only fader curve: 0.8 -> 0 dB, 1.0 -> +5.6 dB


class FLState:
    def __init__(self, tracks: int = 127, chans: int = 8):
        self.tracks = tracks
        self.vol = [0.8] * tracks
        self.pan = [0.0] * tracks
        self.sep = [0.0] * tracks
        self.muted = [False] * tracks
        self.solo = [False] * tracks
        self.routes: set[tuple[int, int]] = {(t, 0) for t in range(1, tracks)}  # default: all -> master
        self.focused = 0
        self.tempo = 140.0
        self.playing = False
        self.recording = False
        self.loop_mode = 0
        self.metronome = False
        self.song_pos = 0.0
        self.markers = [0.25, 0.5, 0.75]
        self.changed = 1
        self.undo_pos = 5
        self.chan_count = chans
        self.chan_muted = [False] * chans
        self.chan_solo = [False] * chans
        self.selected_chan = 0
        self.focused_window = None
        self.fault_extra_route = None  # inject: (s, d) added on next setRouteTo
        self.safe_to_edit = True        # inject False: general.safeToEdit() refuses edits
        self.calls: list[tuple] = []


def _make_modules(st: FLState) -> dict[str, types.ModuleType]:
    m = {name: types.ModuleType(name) for name in FL_MODULES}

    def rec(name):
        def deco(fn):
            def w(*a):
                st.calls.append((name, a))
                return fn(*a)
            return w
        return deco

    midi = m["midi"]
    midi.MIDI_CONTROLCHANGE = 0xB0
    midi.REC_Tempo = 0x10005
    midi.REC_UpdateValue = 1
    midi.REC_UpdateControl = 1 << 4
    midi.REC_Control = 0x3F
    midi.FPT_Metronome = 110
    midi.FPT_Save = 92

    mixer = m["mixer"]
    mixer.trackCount = lambda: st.tracks
    mixer.setTrackVolume = rec("mixer.setTrackVolume")(lambda i, v, pm=0: st.vol.__setitem__(i, min(1.0, max(0.0, v))))
    mixer.getTrackVolume = lambda i, mode=0: (
        st.vol[i] if mode == 0 else (SIM_DB_K * math.log10(st.vol[i] / 0.8) if st.vol[i] > 0 else -math.inf))
    mixer.setTrackPan = rec("mixer.setTrackPan")(lambda i, v, pm=0: st.pan.__setitem__(i, v))
    mixer.getTrackPan = lambda i: st.pan[i]
    mixer.setTrackStereoSep = rec("mixer.setTrackStereoSep")(lambda i, v, pm=0: st.sep.__setitem__(i, v))
    mixer.getTrackStereoSep = lambda i: st.sep[i]
    mixer.muteTrack = rec("mixer.muteTrack")(lambda i, v=-1: st.muted.__setitem__(i, (not st.muted[i]) if v == -1 else bool(v)))
    mixer.isTrackMuted = lambda i: st.muted[i]
    mixer.soloTrack = rec("mixer.soloTrack")(lambda i, v=-1, mode=-1: st.solo.__setitem__(i, (not st.solo[i]) if v == -1 else bool(v)))
    mixer.isTrackSolo = lambda i: st.solo[i]

    def set_route(s, d, on, update_ui=False):
        (st.routes.add if on else st.routes.discard)((s, d))
        if st.fault_extra_route:
            st.routes.add(st.fault_extra_route)
            st.fault_extra_route = None
    mixer.setRouteTo = rec("mixer.setRouteTo")(set_route)
    mixer.getRouteSendActive = lambda s, d: (s, d) in st.routes
    mixer.afterRoutingChanged = rec("mixer.afterRoutingChanged")(lambda: None)
    mixer.setTrackNumber = rec("mixer.setTrackNumber")(lambda t, flags=0: setattr(st, "focused", t))
    mixer.trackNumber = lambda: st.focused
    mixer.getCurrentTempo = lambda asInt=False: st.tempo

    general = m["general"]
    general.ANTIGRAVITY_SIMULATED_HOST = True
    general.getVersion = lambda: 37

    def process_rec(event, value, flags):
        if event == midi.REC_Tempo:
            st.tempo = value / 1000.0
        return 0
    general.processRECEvent = rec("general.processRECEvent")(process_rec)
    general.getUndoHistoryPos = lambda: st.undo_pos
    general.undoUp = rec("general.undoUp")(lambda: setattr(st, "undo_pos", st.undo_pos - 1))
    general.undoDown = rec("general.undoDown")(lambda: setattr(st, "undo_pos", st.undo_pos + 1))
    general.getChangedFlag = lambda: st.changed
    general.safeToEdit = lambda: st.safe_to_edit

    transport = m["transport"]
    transport.isPlaying = lambda: st.playing
    transport.isRecording = lambda: st.recording
    transport.start = rec("transport.start")(lambda: setattr(st, "playing", not st.playing))
    transport.stop = rec("transport.stop")(lambda: (setattr(st, "playing", False), setattr(st, "song_pos", 0.0)))
    transport.record = rec("transport.record")(lambda: setattr(st, "recording", not st.recording))
    transport.getLoopMode = lambda: st.loop_mode
    transport.setLoopMode = rec("transport.setLoopMode")(lambda: setattr(st, "loop_mode", 1 - st.loop_mode))
    transport.getSongPos = lambda mode=-1: st.song_pos

    def global_transport(cmd, value, *a):
        if cmd == midi.FPT_Metronome:
            st.metronome = not st.metronome
        elif cmd == midi.FPT_Save:
            st.changed = 0
        return 1
    transport.globalTransport = rec("transport.globalTransport")(global_transport)

    arrangement = m["arrangement"]

    def jump(delta, select):
        if delta > 0:
            nxt = [x for x in st.markers if x > st.song_pos]
            if nxt:
                st.song_pos = nxt[0]
        else:
            prv = [x for x in st.markers if x < st.song_pos]
            if prv:
                st.song_pos = prv[-1]
    arrangement.jumpToMarker = rec("arrangement.jumpToMarker")(jump)

    channels = m["channels"]
    channels.channelCount = lambda globalCount=False: st.chan_count
    channels.selectedChannel = lambda *a: st.selected_chan
    channels.selectOneChannel = rec("channels.selectOneChannel")(lambda i, g=False: setattr(st, "selected_chan", i))
    channels.muteChannel = rec("channels.muteChannel")(
        lambda i, v=-1, g=False: st.chan_muted.__setitem__(i, (not st.chan_muted[i]) if v == -1 else bool(v)))
    channels.isChannelMuted = lambda i, g=False: st.chan_muted[i]

    def solo_channel(i, use_global=False):
        assert use_global is False, "second positional arg of soloChannel is useGlobalIndex"
        st.chan_solo[i] = not st.chan_solo[i]
    channels.soloChannel = rec("channels.soloChannel")(solo_channel)
    channels.isChannelSolo = lambda i, g=False: st.chan_solo[i]

    ui = m["ui"]
    ui.getVersion = lambda mode=4: 2026 if mode == 0 else "SIMULATED FL Studio 2026"
    ui.isMetronomeEnabled = lambda: st.metronome
    ui.showWindow = rec("ui.showWindow")(lambda w: None)
    ui.setFocused = rec("ui.setFocused")(lambda w: setattr(st, "focused_window", w))
    ui.getFocused = lambda w: st.focused_window == w
    ui.setHintMsg = lambda msg: None
    ui.getProgTitle = lambda: "SIMULATED project - FL Studio 2026"

    m["device"].setHasMeters = lambda: None
    return m


class FakeEvent:
    def __init__(self, sysex: bytes):
        self.sysex = sysex
        self.handled = False


class SimulatedFL:
    """Owns the fake modules + the loaded device script."""

    def __init__(self, **kw):
        self.state = FLState(**kw)
        self.modules = _make_modules(self.state)
        saved = {n: sys.modules.get(n) for n in FL_MODULES}
        sys.modules.update(self.modules)
        try:
            spec = importlib.util.spec_from_file_location("device_Antigravity_MCP_sim", DEVICE_SCRIPT)
            self.script = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(self.script)
        finally:
            for n, mod in saved.items():
                if mod is None:
                    sys.modules.pop(n, None)
                else:
                    sys.modules[n] = mod
        self.script.OnInit()
        self.alive = True  # set False to emulate FL not answering

    def deliver(self, msg) -> None:
        if not self.alive or msg.type != "sysex":
            return
        self.script.OnSysEx(FakeEvent(bytes([0xF0, *msg.data, 0xF7])))


class FakePort:
    def __init__(self, fl: SimulatedFL | None, fail_sends: int = 0):
        self.fl = fl
        self.sent: list = []
        self.closed = False
        self.fail_sends = fail_sends

    def send(self, msg):
        if self.closed:
            raise OSError("port closed")
        if self.fail_sends > 0:
            self.fail_sends -= 1
            raise OSError("simulated CoreMIDI send failure")
        self.sent.append(msg)
        if self.fl is not None:
            self.fl.deliver(msg)

    def close(self):
        self.closed = True
