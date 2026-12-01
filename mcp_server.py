#!/usr/bin/env python3
"""
Antigravity FL Studio Native MCP Server v7.0 (SOTA Zenith)
Full Model Context Protocol Server providing native AI control, microtonal tuning,
two-way hardware controller integration, binary reverse-engineering, and MIDI orchestration
for FL Studio 2025 via FastMCP.

Aligned with:
- device_Antigravity_MCP.py (125 mixer tracks, Channel rack, markers, transport)
- Centralized Music Assets Invariant (~/Music/FL Studio Bounces/)
- 26 Scala Tunings & Sethares/Plomp-Levelt psychoacoustics
- 19 SOTA Piano Roll Scripts (including Dark Cyber-Flamenco, Euclidean, Cellular Automata)
- Binary Header Inspection (.flp FLhd and .wav RIFF)
- Live AppleScript Window & Export Automation
"""

import ast
import contextlib
import functools
import inspect
import json
import logging
import math
import os
import struct
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import mido
from mcp.server.fastmcp import FastMCP

import antigravity_protocol as proto
from antigravity_bridge import CommandResult, get_bridge
from antigravity_security import (
    Capability,
    PathGuard,
    SecurityError,
    deploy_enabled,
    validate_choice,
    validate_filename,
    validate_float,
    validate_int,
)
from antigravity_truth import Status, classify_result, tag, verify_artifacts

# ═══════════════════════════════════════════════════════════════
# Paths & Invariants  (no filesystem side effects at import time)
# ═══════════════════════════════════════════════════════════════
BASE_DIR = Path(__file__).resolve().parent
SCRIPTS_DIR = BASE_DIR / "scripts"
SCALINGS_DIR = BASE_DIR / "scalings"
SAMPLES_DIR = BASE_DIR / "samples"

FL_USER_DIR = Path.home() / "Documents/Image-Line"
FL_SETTINGS = FL_USER_DIR / "FL Studio/Settings"
FL_PIANOROLL = FL_SETTINGS / "Piano roll scripts"
FL_HARDWARE = FL_SETTINGS / "Hardware"
FL_TUNING = FL_SETTINGS / "Tuning"

SKILLS_DIR = Path.home() / ".gemini/config/skills/flstudio-mcp-production"
SKILLS_EXAMPLES = SKILLS_DIR / "examples"
SKILLS_SCRIPTS = SKILLS_DIR / "scripts"

MUSIC_DIR = Path.home() / "Music"
MUSIC_BOUNCES_DIR = Path(os.environ.get("ANTIGRAVITY_BOUNCES_DIR") or (MUSIC_DIR / "FL Studio Bounces")).expanduser()

# Add scripts directory to path for legacy and custom modules
sys.path.insert(0, str(SCRIPTS_DIR))
sys.path.insert(0, str(BASE_DIR))
sys.path.insert(0, str(SKILLS_SCRIPTS))

# ═══════════════════════════════════════════════════════════════
# Logging Configuration
# ═══════════════════════════════════════════════════════════════
logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)s %(name)s — %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("FLStudio-MCP")

# ═══════════════════════════════════════════════════════════════
# Initialize FastMCP Server
# ═══════════════════════════════════════════════════════════════
mcp = FastMCP("FLStudio-MCP-Bridge")
VERSION = "22.0-REALITY-HARDENED"


# ═══════════════════════════════════════════════════════════════
# Security boundary: every path-like tool argument goes through PathGuard
# ═══════════════════════════════════════════════════════════════
def path_guard() -> PathGuard:
    return PathGuard.from_environment(
        bounces_dir=MUSIC_BOUNCES_DIR,
        repo_dir=BASE_DIR,
        fl_user_dir=FL_USER_DIR,
        fl_pianoroll_dir=FL_PIANOROLL,
        fl_tuning_dir=FL_TUNING,
    )


AUDIO_IN = (".wav", ".flac", ".aif", ".aiff")
# parameter name -> (kind, allowed suffixes). Unknown path-like names fail closed
# at import time (see _PATHLIKE_HINTS), so a new tool cannot bypass the guard.
PATH_PARAMS: Dict[str, Tuple[str, Tuple[str, ...]]] = {
    "file_path": ("read_file", ()),
    "input_wav": ("read_file", AUDIO_IN),
    "wav_path": ("read_file", AUDIO_IN),
    "stem_a_path": ("read_file", AUDIO_IN),
    "stem_b_path": ("read_file", AUDIO_IN),
    "carrier_wav": ("read_file", AUDIO_IN),
    "modulator_wav": ("read_file", AUDIO_IN),
    "reference_wav": ("read_file", AUDIO_IN),
    "resonance_source_wav": ("read_file", AUDIO_IN),
    "secondary_wav": ("read_file", AUDIO_IN),
    "input_fsc": ("read_file", (".fsc",)),
    "source_audio": ("read_file", AUDIO_IN + (".mp3",)),  # Demucs input (fl_remix_mira_ninita_deep_house)
    "vocal_stem": ("read_file", AUDIO_IN),
    "stems_dir": ("read_dir", ()),
    "tracks_dir": ("read_dir", ()),
    "plugins_root": ("read_dir", ()),
    "real_io_evidence_dir": ("read_dir", ()),
    "output_wav": ("write_file", (".wav",)),
    "output_fsc": ("write_file", (".fsc",)),
    "output_json": ("write_file", (".json",)),
    "output_midi": ("write_file", (".mid", ".midi")),
    "output_flp": ("write_file", (".flp",)),
    "output_path": ("write_file", (".fsc", ".flp")),
    "output_dir": ("write_dir", ()),
    "evidence_dir": ("write_dir_absent", ()),
}
_PATHLIKE_HINTS = ("path", "_dir", "_wav", "_fsc", "_json", "_midi", "_flp", "_root", "file")
_NOT_PATHS = {"room_profile", "window_name", "track_name", "script_name", "plugin_name", "follow_symlinks",
              "execute_midi", "send_live_midi", "compile_midi", "compile_flp", "pitch_midi",
              "write_artifacts", "root_pitch", "key_root_hz",
              "profile_name"}  # mastering-profile key (dict lookup), not a path


def _guard_arguments(fn_name: str, bound: inspect.BoundArguments) -> List[Path]:
    """Validate/canonicalise path arguments in place. Returns reserved outputs."""
    guard = path_guard()
    reserved: List[Path] = []
    for name, value in list(bound.arguments.items()):
        spec = PATH_PARAMS.get(name)
        if spec is None or value is None:
            continue
        kind, suffixes = spec
        if kind == "read_file":
            bound.arguments[name] = str(guard.check_read(value, suffixes=suffixes))
        elif kind == "read_dir":
            bound.arguments[name] = str(guard.check_read(value, want_dir=True))
        elif kind == "write_file":
            p = guard.reserve_output_file(value, suffixes=suffixes)
            reserved.append(p)
            bound.arguments[name] = str(p)
        elif kind == "write_dir":
            p = guard.reserve_output_dir(value)
            reserved.append(p)
            bound.arguments[name] = str(p)
        elif kind == "write_dir_absent":
            # Containment + no symlink hops only; the callee creates it with
            # exist_ok=False and owns the "never reuse evidence" decision.
            root, rel, leaf = guard._split_for_write(value, Capability.WRITE)
            if os.path.isdir(root.joinpath(*rel)):
                os.close(guard._open_parent_nofollow(root, rel, create=False))
            bound.arguments[name] = str(root.joinpath(*rel, leaf))
    return reserved


def _guarded(fn):
    sig = inspect.signature(fn)
    for pname in sig.parameters:
        if pname not in PATH_PARAMS and pname not in _NOT_PATHS and any(h in pname for h in _PATHLIKE_HINTS):
            raise RuntimeError(f"{fn.__name__}.{pname} looks like a path but has no PathGuard policy")

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        bound = sig.bind(*args, **kwargs)
        MUSIC_BOUNCES_DIR.mkdir(parents=True, exist_ok=True)  # at call time, never at import
        try:
            reserved = _guard_arguments(fn.__name__, bound)
        except SecurityError as e:
            logger.warning("SECURITY %s rejected: %s", fn.__name__, e)
            msg = f"security boundary: {e}"
            if sig.return_annotation in (str, "str"):
                return tag(Status.BLOCKED, msg)
            return {"status": Status.BLOCKED.value, "security_boundary": True, "error": msg}
        try:
            # stdout is the MCP stdio channel: legacy scripts print() progress,
            # which would corrupt JSON-RPC framing. Route it to stderr.
            with contextlib.redirect_stdout(sys.stderr):
                return fn(*bound.args, **bound.kwargs)
        finally:
            for p in reserved:
                PathGuard.release_if_empty(p)

    return wrapper


_fastmcp_tool = mcp.tool


def _tool(*dargs, **dkwargs):
    register = _fastmcp_tool(*dargs, **dkwargs)

    def deco(fn):
        g = _guarded(fn)
        register(g)
        return g

    return deco


mcp.tool = _tool  # every @mcp.tool() below is wrapped by the guard


# ═══════════════════════════════════════════════════════════════
# FL bridge helpers
# ═══════════════════════════════════════════════════════════════
def get_midi_port():
    """Compatibility shim: returns the (reconnecting) bridge port or None."""
    return get_bridge().port()


def _result_text(res: CommandResult, what: str) -> str:
    rb = res.ack.get("readback") if res.ack else None
    suffix = f" (request {res.request_id}"
    suffix += f", read-back {json.dumps(rb, sort_keys=True)})" if rb is not None else ")"
    if res.ok:
        host = " [simulated FL host — not evidence of real integration]" if res.status is Status.SIMULATED else ""
        return tag(res.status, f"{what}{suffix}{host}")
    return tag(res.status, f"{what} NOT verified: {res.detail}{suffix}")


def _invalid(msg: str) -> str:
    return tag(Status.FAIL, f"invalid argument: {msg}")


def _track(track_id) -> int:
    return validate_int(track_id, 0, 126, "track_id")


@mcp.tool()
def fl_handshake() -> Dict[str, Any]:
    """
    Bidirectional handshake with the FL Studio controller script. Returns the
    real FL version (ui.getVersion), the scripting API version
    (general.getVersion) and the script version, read from FL itself.
    """
    b = get_bridge()
    res = b.hello()
    return {
        "status": res.status.value,
        "detail": res.detail,
        "session": f"{b.session_id:07x}",
        "request_id": res.request_id,
        "handshake": b.handshake,
        "port_error": b.last_error,
    }


# ═══════════════════════════════════════════════════════════════
# 1. HEALTH & DIAGNOSTICS
# ═══════════════════════════════════════════════════════════════
@mcp.tool()
def fl_health_check() -> str:
    """
    Runtime diagnostics: verifies FL Studio app, CoreMIDI virtual port,
    hardware controller script, Piano Roll scripts, and Scala tunings.
    """
    report_lines = ["═══ FL Studio MCP SOTA Health Check (v9.0) ═══"]

    # 1. CoreMIDI Port + FL handshake (a port alone proves nothing about FL)
    port = get_midi_port()
    if port:
        report_lines.append("✅ CoreMIDI Port: ACTIVE ('Antigravity MCP Out')")
    else:
        report_lines.append(f"❌ CoreMIDI Port: OFFLINE ({get_bridge().last_error})")
    hs = get_bridge().hello(timeout=1.0) if port else None
    if hs is not None and hs.ok:
        report_lines.append(f"✅ FL Handshake: {hs.status.value} {get_bridge().handshake}")
    else:
        report_lines.append(f"❌ FL Handshake: {hs.status.value if hs else 'BLOCKED'} — {hs.detail if hs else 'no port'}")

    # 2. FL Studio Application
    fl_apps = [
        Path("/Applications/FL Studio 2026.app"),
        Path("/Applications/FL Studio 2025.app"),
        Path("/Applications/FL Studio 24.app"),
        Path("/Applications/FL Studio 21.app"),
    ]
    found_app = next((app for app in fl_apps if app.exists()), None)  # see also _find_fl_app
    if found_app:
        report_lines.append(f"✅ FL Studio App: INSTALLED ({found_app})")
    else:
        report_lines.append("⚠️ FL Studio App: not found in default /Applications")

    # 3. Hardware Controller Script
    hw_script = FL_HARDWARE / "AntigravityMCP/device_Antigravity_MCP.py"
    if hw_script.exists():
        report_lines.append(f"✅ Hardware Controller: INSTALLED ({hw_script})")
    else:
        report_lines.append("❌ Hardware Controller NOT INSTALLED in FL Studio Settings")

    # 4. Piano Roll Scripts
    if FL_PIANOROLL.exists():
        scripts_count = len(list(FL_PIANOROLL.glob("*.py")) + list(FL_PIANOROLL.glob("*.pyscript")))
        report_lines.append(f"✅ Piano Roll Scripts: {scripts_count} installed in {FL_PIANOROLL}")
    else:
        report_lines.append("❌ Piano Roll scripts directory missing")

    # 5. Scala Tuning Files
    if FL_TUNING.exists():
        scl_count = len(list(FL_TUNING.glob("*.scl")))
        report_lines.append(f"✅ Scala Tunings: {scl_count} profiles in {FL_TUNING}")
    else:
        report_lines.append("❌ Scala tuning directory missing")

    # 6. Music Assets Centralization
    if MUSIC_BOUNCES_DIR.exists():
        report_lines.append(f"✅ Centralized Music: ACTIVE ({MUSIC_BOUNCES_DIR})")

    report = "\n".join(report_lines)
    logger.info("Health check completed:\n%s", report)
    return report




# ═══════════════════════════════════════════════════════════════
# 2. TRANSPORT & MASTER DAW CONTROLS  (SysEx + ACK + read-back)
# ═══════════════════════════════════════════════════════════════
@mcp.tool()
def fl_transport_control(action: str) -> str:
    """
    Executes transport actions in FL Studio and verifies them by read-back:
    'play', 'pause', 'stop', 'record', 'loop', 'metronome', 'undo', 'redo', 'save'.
    Returns '[PASS_VERIFIED] ...' only when FL confirms the new state.
    """
    act = str(action).lower()
    valid = list(proto.TRANSPORT_ACTIONS) + list(proto.UNDO_ACTIONS)
    if act not in valid:
        return f"Invalid action '{action}'. Valid actions: {valid}"
    b = get_bridge()
    if act in proto.UNDO_ACTIONS:
        res = b.command(proto.OP_UNDO, [proto.UNDO_ACTIONS[act]])
    else:
        res = b.command(proto.OP_TRANSPORT, [proto.TRANSPORT_ACTIONS[act]])
    logger.info("Transport %s → %s", act.upper(), res.status.value)
    return _result_text(res, f"Transport action '{act.upper()}'")


@mcp.tool()
def fl_set_tempo(bpm: float) -> str:
    """
    Sets the project tempo (10.0 - 522.0 BPM, 0.001 resolution) and reads it back.
    """
    try:
        bpm = validate_float(bpm, 10.0, 522.0, "bpm")
    except SecurityError as e:
        return _invalid(str(e))
    res = get_bridge().command(proto.OP_TEMPO, proto.enc_u(int(round(bpm * 1000)), 3))
    shown = f"{bpm:g}"
    return _result_text(res, f"FL Studio project tempo set to {shown} BPM")


# ═══════════════════════════════════════════════════════════════
# 3. MIXER CONTROLS
# ═══════════════════════════════════════════════════════════════
@mcp.tool()
def fl_set_mixer_volume(track_id: int, volume: Optional[float] = None, volume_db: Optional[float] = None) -> str:
    """
    Sets a mixer track volume (0 = Master) and reads it back.
    volume: FL fader position 0.0-1.0 (FL native scale: 0.8 = 0 dB, 1.0 ≈ +5.6 dB).
    volume_db: target in dB (-100 .. +5.6); FL converts with its own fader curve.
    Give exactly one of them.
    """
    try:
        t = _track(track_id)
        if (volume is None) == (volume_db is None):
            raise SecurityError("give exactly one of volume / volume_db")
        if volume is not None:
            v = validate_float(volume, 0.0, 1.0, "volume")
            payload = [*proto.enc_u(t, 2), proto.VOLUME_MODE_FADER, *proto.enc_unit(v)]
            what = f"Mixer track {t} volume set to {v:.2f}"
        else:
            d = validate_float(volume_db, -100.0, 5.6, "volume_db")
            payload = [*proto.enc_u(t, 2), proto.VOLUME_MODE_DB, *proto.enc_u(int(round((d + 100.0) * 1000)), 3)]
            what = f"Mixer track {t} volume set to {d:+.2f} dB"
    except SecurityError as e:
        return _invalid(str(e))
    return _result_text(get_bridge().command(proto.OP_MIXER_VOLUME, payload), what)


@mcp.tool()
def fl_set_mixer_pan(track_id: int, pan: float) -> str:
    """
    Sets stereo pan for a mixer track (0 = Master): -1.0 left, 0.0 centre, +1.0 right.
    """
    try:
        t, p = _track(track_id), validate_float(pan, -1.0, 1.0, "pan")
    except SecurityError as e:
        return _invalid(str(e))
    res = get_bridge().command(proto.OP_MIXER_PAN, [*proto.enc_u(t, 2), *proto.enc_signed_unit(p)])
    return _result_text(res, f"Mixer track {t} panning set to {p:+.2f}")


def _mixer_bool(op: int, track_id, on: bool, label_on: str, label_off: str) -> str:
    try:
        t = _track(track_id)
    except SecurityError as e:
        return _invalid(str(e))
    res = get_bridge().command(op, [*proto.enc_u(t, 2), 1 if on else 0])
    return _result_text(res, f"Mixer track {t} {label_on if on else label_off}")


@mcp.tool()
def fl_mute_track(track_id: int, mute: bool) -> str:
    """Mutes or unmutes a mixer track and verifies with mixer.isTrackMuted."""
    return _mixer_bool(proto.OP_MIXER_MUTE, track_id, bool(mute), "Muted", "Unmuted")


@mcp.tool()
def fl_solo_track(track_id: int, solo: bool) -> str:
    """Solos or unsolos a mixer track and verifies with mixer.isTrackSolo."""
    return _mixer_bool(proto.OP_MIXER_SOLO, track_id, bool(solo), "Soloed", "Unsoloed")


@mcp.tool()
def fl_set_mixer_stereo_separation(track_id: int, separation: float) -> str:
    """
    Sets stereo separation (-1.0 = 100% centred/mono, 0.0 = normal, +1.0 = 100% separated)
    via mixer.setTrackStereoSep and reads it back.
    """
    try:
        t, s = _track(track_id), validate_float(separation, -1.0, 1.0, "separation")
    except SecurityError as e:
        return _invalid(str(e))
    res = get_bridge().command(proto.OP_MIXER_STEREO_SEP, [*proto.enc_u(t, 2), *proto.enc_signed_unit(s)])
    return _result_text(res, f"Track {t} stereo separation set to {s:+.2f}")


@mcp.tool()
def fl_read_daw_state() -> Dict[str, Any]:
    """
    Reads tempo, transport, project title, changed flag and mixer/channel counts
    directly from FL Studio through the controller script (request/ACK).
    """
    res = get_bridge().command(proto.OP_READ_STATE, [])
    out: Dict[str, Any] = {"status": res.status.value, "detail": res.detail, "request_id": res.request_id}
    if res.ack:
        out["state"] = res.ack.get("readback")
    return out


@mcp.tool()
def fl_setup_sidechain(source_track: int, target_track: int, enabled: bool = True) -> str:
    """
    Creates a mixer route source_track -> target_track (mixer.setRouteTo) and
    verifies, by diffing the full routing matrix before/after, that exactly that
    route changed and nothing else (enabled=False removes it the same way).
    The FL API has no "sidechain-only" route
    type: to make it duck, pick this source as the sidechain input in the
    compressor/limiter on target_track (manual step, reported as such).
    """
    try:
        src = validate_int(source_track, 0, 126, "source_track")
        dst = validate_int(target_track, 0, 126, "target_track")
        if src == dst:
            raise SecurityError("source_track and target_track must differ")
    except SecurityError as e:
        return _invalid(str(e))
    res = get_bridge().command(proto.OP_MIXER_ROUTE, [*proto.enc_u(src, 2), *proto.enc_u(dst, 2), 1 if enabled else 0])
    if not enabled:
        return _result_text(res, f"Route Track {src:02d} -/-> Track {dst:02d} removed")
    note = " — manual step: select it as sidechain input in the target's dynamics plugin" if res.ok else ""
    return _result_text(res, f"Sidechain route Track {src:02d} ===> Track {dst:02d}") + note


@mcp.tool()
def fl_select_mixer_track(track_id: int) -> str:
    """Selects/focuses a mixer track and verifies with mixer.trackNumber()."""
    try:
        t = _track(track_id)
    except SecurityError as e:
        return _invalid(str(e))
    return _result_text(get_bridge().command(proto.OP_MIXER_SELECT, proto.enc_u(t, 2)), f"FL Studio mixer track {t} selected")


@mcp.tool()
def fl_toggle_window(window_name: str) -> str:
    """
    Shows and focuses an FL Studio window via ui.showWindow/ui.setFocused and
    verifies with ui.getFocused: 'mixer', 'channel_rack', 'playlist', 'piano_roll', 'browser'.
    """
    w = str(window_name).lower().replace(" ", "_")
    if w not in proto.WINDOW_IDS:
        return f"Unknown window '{window_name}'. Supported: {list(proto.WINDOW_IDS)}"
    res = get_bridge().command(proto.OP_WINDOW, [proto.WINDOW_IDS[w]])
    return _result_text(res, f"FL Studio window '{w}' focus")


# ═══════════════════════════════════════════════════════════════
# 4. CHANNEL RACK & TIMELINE NAVIGATION
# ═══════════════════════════════════════════════════════════════
@mcp.tool()
def fl_channel_rack_control(channel_index: int, action: str = "select", value: bool = True) -> str:
    """
    Channel Rack control with read-back. channel_index: 0 .. channelCount-1 (checked in FL).
    action: 'select', 'mute' (value=True mutes), 'solo' (value=True solos; idempotent).
    """
    try:
        c = validate_int(channel_index, 0, 16383, "channel_index")
        a = validate_choice(action, proto.CHANNEL_ACTIONS, "action")
    except SecurityError as e:
        return f"Unknown action '{action}'. Choose from {list(proto.CHANNEL_ACTIONS)}." if "action" in str(e) else _invalid(str(e))
    res = get_bridge().command(proto.OP_CHANNEL, [*proto.enc_u(c, 2), proto.CHANNEL_ACTIONS[a], 1 if value else 0])
    return _result_text(res, f"Channel {c} {a}")


@mcp.tool()
def fl_marker_navigation(action: str) -> str:
    """
    Timeline navigation verified by song position / loop mode read-back:
    'prev', 'next' (arrangement.jumpToMarker), 'toggle_song_mode'.
    """
    if action not in proto.MARKER_ACTIONS:
        return f"Invalid action '{action}'. Valid actions: {list(proto.MARKER_ACTIONS)}"
    res = get_bridge().command(proto.OP_MARKER, [proto.MARKER_ACTIONS[action]])
    return _result_text(res, f"Timeline marker navigation '{action}'")


# ═══════════════════════════════════════════════════════════════
# 5. SOTA GENERATION ENGINES (CENTRALIZED TO ~/Music/)
# ═══════════════════════════════════════════════════════════════
@mcp.tool()
def fl_generate_dark_cyber_flamenco(bars: int = 64) -> str:
    """
    Generates the complete 64-bar 'Dark Cyber-Flamenco' (Synthwave x Flamenco Oscuro, 112 BPM)
    masterpiece MIDI with 8 discrete tracks and timeline markers into ~/Music/FL Studio Bounces/.
    """
    try:
        script_path = SCRIPTS_DIR / "generate_flamenco_masterpiece_64bars.py"
        subprocess.run([sys.executable, str(script_path)], check=True)
        out_path = MUSIC_BOUNCES_DIR / "Dark_Cyber_Flamenco_Masterpiece_64Bars.mid"
        logger.info("Generated 64-bar Dark Cyber-Flamenco → %s", out_path)
        return f"Dark Cyber-Flamenco (64 Bars, 112 BPM) generated successfully! Saved to: {out_path}"
    except Exception as e:
        logger.error("fl_generate_dark_cyber_flamenco failed: %s", e)
        return f"Error generating Dark Cyber-Flamenco: {e}"


@mcp.tool()
def fl_render_headless_audio_preview() -> str:
    """
    Synthesizes a 16-bar Dark Cyber-Flamenco audio preview (WAV, 44.1kHz, 16-bit Stereo PCM)
    using pure Python standard library DSP into ~/Music/FL Studio Bounces/.
    No DAW startup required.
    """
    try:
        from scripts.render_synthwave_flamenco_audio_preview import render_dark_cyber_flamenco_wav
        out_wav = MUSIC_BOUNCES_DIR / "Dark_Cyber_Flamenco_Audio_Preview_16Bars.wav"
        render_dark_cyber_flamenco_wav(out_wav)
        size_mb = out_wav.stat().st_size / (1024.0 * 1024.0)
        logger.info("Rendered headless audio preview → %s (%.2f MB)", out_wav, size_mb)
        return f"Rendered 16-bar Headless Audio Preview ({size_mb:.2f} MB): {out_wav}"
    except Exception as e:
        logger.error("fl_render_headless_audio_preview failed: %s", e)
        return f"Error rendering headless audio: {e}"


@mcp.tool()
def fl_apply_exergic_mixer_matrix() -> str:
    """
    Injects the complete 7-track C5-REAL Exergic Mixing Matrix into FL Studio 2025:
    Configures volume faders, panning, stereo field width, and sidechain ducking routes
    across Tracks 1-7 via CoreMIDI virtual bus.
    """
    matrix = [
        {"track": 1, "name": "Maceo Kick DSP", "vol": 0.50, "pan": 0.0, "sep": 1.0},
        {"track": 2, "name": "Minimoog Sub-Bass", "vol": 0.40, "pan": 0.0, "sep": 0.8, "sc_src": 1},
        {"track": 3, "name": "Fender Rhodes 73", "vol": 0.25, "pan": -0.15, "sep": -0.35, "sc_src": 1},
        {"track": 4, "name": "Solina Strings Pad", "vol": 0.20, "pan": 0.15, "sep": -0.80, "sc_src": 1},
        {"track": 5, "name": "Maceo 303 Acid Lead", "vol": 0.32, "pan": 0.0, "sep": -0.40},
        {"track": 6, "name": "AIR Vocoder Lead Synth", "vol": 0.35, "pan": 0.0, "sep": -0.50},
        {"track": 7, "name": "Swung Hats & Percs", "vol": 0.20, "pan": 0.10, "sep": -0.60},
    ]

    applied = []
    statuses = []
    for item in matrix:
        t_id = item["track"]
        steps = [
            fl_set_mixer_volume(t_id, item["vol"]),
            fl_set_mixer_pan(t_id, item["pan"]),
            fl_set_mixer_stereo_separation(t_id, item["sep"]),
        ]
        if "sc_src" in item:
            steps.append(fl_setup_sidechain(item["sc_src"], t_id))
        statuses += [classify_result(x)[0] for x in steps]
        applied.append(f"Track {t_id} ({item['name']}): Vol={item['vol']}, Pan={item['pan']:+.2f}, Sep={item['sep']:+.2f}")
        applied += [f"    {x}" for x in steps]

    if all(st is Status.PASS_VERIFIED for st in statuses):
        overall = Status.PASS_VERIFIED
    elif all(st in (Status.PASS_VERIFIED, Status.SIMULATED) for st in statuses):
        overall = Status.SIMULATED
    elif any(st is Status.FAIL for st in statuses):
        overall = Status.FAIL
    else:
        overall = Status.BLOCKED
    verified = sum(st in (Status.PASS_VERIFIED, Status.SIMULATED) for st in statuses)
    logger.info("Exergic Mixer Matrix: %s (%d/%d verified)", overall.value, verified, len(statuses))
    head = (f"Successfully applied C5-REAL Exergic Mixer Matrix to FL Studio ({verified}/{len(statuses)} mutations verified):"
            if overall in (Status.PASS_VERIFIED, Status.SIMULATED)
            else f"C5-REAL Exergic Mixer Matrix NOT fully applied ({verified}/{len(statuses)} mutations verified):")
    return tag(overall, head) + "\n" + "\n".join(applied)


@mcp.tool()
def fl_render_multitrack_stems_pack() -> Dict[str, Any]:
    """
    Synthesizes discrete broadcast WAV stems (Kick, Snare/Clap, Bass, Chords, Master)
    and an orchestration manifest into ~/Music/FL Studio Bounces/Stems/Dark_Cyber_Flamenco_Stems_16Bars/.
    """
    try:
        from scripts.render_multitrack_stems_pack import render_multitrack_stems
        out_dir = MUSIC_BOUNCES_DIR / "Stems/Dark_Cyber_Flamenco_Stems_16Bars"
        manifest = render_multitrack_stems(out_dir)
        logger.info("Exported multitrack stems pack (%d stems) → %s", manifest.get("total_stems"), out_dir)
        return manifest
    except Exception as e:
        logger.error("fl_render_multitrack_stems_pack failed: %s", e)
        return {"error": f"Multitrack synthesis error: {e}"}


@mcp.tool()
def fl_generate_euclidean_rhythm(
    pulses: int = 7,
    steps: int = 12,
    bars: int = 8,
    bpm: float = 112.0,
    note_number: int = 69,
    swing_percent: float = 62.0,
    track_name: str = "Palmas Bulerias"
) -> str:
    """
    Generates microtonal Euclidean polyrhythm MIDI clips using the Bjorklund E(k, n) algorithm
    with swing percentages and velocity dynamics. Saved to ~/Music/FL Studio Bounces/.
    """
    try:
        from scripts.euclidean_rhythm_generator import generate_euclidean_midi_clip
        out_path = MUSIC_BOUNCES_DIR / f"Euclidean_E_{pulses}_{steps}_{int(bpm)}BPM_{track_name.replace(' ', '_')}.mid"
        res = generate_euclidean_midi_clip(
            pulses=pulses, steps=steps, bars=bars, bpm=bpm,
            note_number=note_number, swing_percent=swing_percent,
            output_path=out_path, track_name=track_name
        )
        logger.info("Generated Euclidean MIDI E(%d,%d) → %s", pulses, steps, res)
        return f"Generated Euclidean MIDI E({pulses},{steps}) [{track_name}] saved to: {res}"
    except Exception as e:
        logger.error("fl_generate_euclidean_rhythm failed: %s", e)
        return f"Error generating Euclidean rhythm: {e}"


@mcp.tool()
def fl_export_web_audio_hud() -> str:
    """
    Exports a standalone, reactive HTML5 Web Audio cockpit & visualizer
    (FFT spectrum, oscilloscope, 8-channel mixer peak meters, closed-loop telemetry)
    to ~/Music/FL Studio Bounces/fl_studio_cyber_hud.html.
    """
    try:
        from scripts.export_web_audio_hud import export_web_audio_hud
        out_html = MUSIC_BOUNCES_DIR / "fl_studio_cyber_hud.html"
        export_web_audio_hud(out_html)
        logger.info("Exported Cyber HUD → %s", out_html)
        return f"Exported standalone Cyber HUD ({out_html.stat().st_size / 1024:.1f} KB): {out_html}"
    except Exception as e:
        logger.error("fl_export_web_audio_hud failed: %s", e)
        return f"Error exporting Cyber HUD: {e}"



FL_APP_CANDIDATES = [
    Path("/Applications/FL Studio 2026.app"),
    Path("/Applications/FL Studio 2025.app"),
    Path("/Applications/FL Studio 24.app"),
    Path("/Applications/FL Studio 21.app"),
]


def _find_fl_app() -> Optional[Path]:
    return next((app for app in FL_APP_CANDIDATES if app.exists()), None)


@mcp.tool()
def fl_open_project_or_midi(file_path: str, auto_confirm: bool = True) -> str:
    """
    Opens an .flp project or imports a .mid file in the installed FL Studio (macOS).
    file_path must be inside an allowed read root. auto_confirm presses Enter on
    the import dialog; whether the import happened is NOT verifiable from here,
    so success is reported as NOT_TESTED, never as confirmed.
    """
    path = Path(file_path)
    if path.suffix.lower() not in (".flp", ".mid", ".midi"):
        return tag(Status.FAIL, f"refusing to open {path.name}: only .flp/.mid/.midi")
    if sys.platform != "darwin":
        return tag(Status.UNSUPPORTED, "opening files in FL Studio is implemented for macOS only")
    app = _find_fl_app()
    if app is None:
        return tag(Status.BLOCKED, "FL Studio app not found in /Applications")
    try:
        subprocess.run(["open", "-a", str(app), str(path)], check=True, timeout=30)
        rc = None
        if auto_confirm:
            time.sleep(1.5)
            apple_script = 'tell application "System Events" to tell process "OsxFL" to key code 36'
            rc = subprocess.run(["osascript", "-e", apple_script], check=False, timeout=10).returncode
        logger.info("Opened %s in %s", path, app.name)
        return tag(Status.NOT_TESTED,
                   f"Asked {app.name} to open '{path}' (open rc=0, confirm keypress rc={rc}); "
                   "load not verified — check with fl_handshake / fl_get_live_telemetry.")
    except Exception as e:
        logger.error("fl_open_project_or_midi failed: %s", e)
        return tag(Status.FAIL, f"Error opening file in FL Studio: {e}")


@mcp.tool()
def fl_generate_maceo_plex_kick(fundamental_hz: float = 43.65, bpm: float = 124.0, length_bars: int = 4) -> str:
    """
    Generates an authentic Maceo Plex Melodic Techno kick drum + sub-rumble pattern
    with phase-decoupled semicorcheas. Saved to ~/Music/FL Studio Bounces/.
    """
    try:
        from scripts.maceo_plex_kick_synthesizer import generate_maceo_plex_kick_pattern
        out_path = MUSIC_BOUNCES_DIR / "maceo_plex_kick_pattern.mid"
        res = generate_maceo_plex_kick_pattern(output_path=str(out_path), fundamental_hz=fundamental_hz, bpm=bpm, length_bars=length_bars)
        logger.info("Maceo Plex kick generated → %s", res)
        return f"Maceo Plex Kick & Sub-Rumble MIDI saved to: {res}"
    except Exception as e:
        logger.error("fl_generate_maceo_plex_kick failed: %s", e)
        return f"Error generating Maceo Plex kick: {e}"


@mcp.tool()
def fl_generate_satin_jackets_penrose(bpm: float = 116.0) -> str:
    """
    Generates Satin Jackets infinite non-resolving Penrose Stair chord loop (Abmaj7 -> Bb9 -> Cm9 -> Fm9)
    with false drop to Picardy Third. Saved to ~/Music/FL Studio Bounces/.
    """
    try:
        from scripts.flstudio_infinite_harmonic_loop import generate_satin_jackets_infinite_loop
        out_path = MUSIC_BOUNCES_DIR / "satin_jackets_penrose_stair.mid"
        res = generate_satin_jackets_infinite_loop(output_path=str(out_path), bpm=bpm)
        logger.info("Satin Jackets loop generated → %s", res)
        return f"Satin Jackets Penrose Loop MIDI saved to: {res}"
    except Exception as e:
        logger.error("fl_generate_satin_jackets_penrose failed: %s", e)
        return f"Error generating Satin Jackets loop: {e}"


@mcp.tool()
def fl_generate_air_moon_safari_multitrack(bpm: float = 88.0) -> str:
    """
    Generates full 3-track Space-Pop arrangement (Rhodes, Minimoog, Solina Strings) in the style of AIR.
    Saved to ~/Music/FL Studio Bounces/.
    """
    try:
        from scripts.air_moon_safari_engine import generate_air_moon_safari_multitrack
        out_path = MUSIC_BOUNCES_DIR / "air_moon_safari_multitrack.mid"
        res = generate_air_moon_safari_multitrack(output_path=str(out_path), bpm=bpm)
        logger.info("AIR Moon Safari multitrack generated → %s", res)
        return f"AIR Moon Safari Multi-Track MIDI saved to: {res}"
    except Exception as e:
        logger.error("fl_generate_air_moon_safari_multitrack failed: %s", e)
        return f"Error generating AIR Moon Safari: {e}"


# ═══════════════════════════════════════════════════════════════
# 6. PSYCHOACOUSTICS & XENARMONICS (26 SCALA PROFILES)
# ═══════════════════════════════════════════════════════════════
def _scala_systems() -> Dict[str, Any]:
    from scripts.flstudio_microtonal import MICROTONAL_SYSTEMS
    return MICROTONAL_SYSTEMS


@mcp.tool()
def fl_generate_scala_tunings(temperament: str = "all") -> str:
    """
    Writes Scala (.scl) profiles plus a default A440 keyboard map (.kbm) into FL
    Studio's Settings/Tuning folder, in-process (no shell). Existing files are
    never overwritten; they are reported as skipped.
    temperament: 'all' or one of the systems actually implemented in
    scripts/flstudio_microtonal.py (e.g. '19tet', '24tet', '31tet',
    'just_intonation', 'bohlen_pierce', 'makam_bayati', 'makam_rast', 'slendro',
    'pelog', 'wendy_carlos_alpha', 'partch_43'). '-' and '_' are interchangeable.
    """
    from scripts.flstudio_microtonal import export_scala_kbm_file, export_scala_scl_file

    systems = _scala_systems()
    norm = str(temperament).strip().lower().replace("-", "_")
    by_norm = {k.replace("-", "_").lower(): k for k in systems}
    by_norm.update({k.replace("_", ""): v for k, v in list(by_norm.items())})
    if norm == "all":
        names = list(systems)
    elif norm in by_norm or norm.replace("_", "") in by_norm:
        names = [by_norm.get(norm) or by_norm[norm.replace("_", "")]]
    else:
        return tag(Status.UNSUPPORTED, f"Unknown temperament '{temperament}'. Implemented: {sorted(systems)}")

    guard = path_guard()
    written, skipped = [], []
    targets = [(f"{n}.scl", n) for n in names] + [("default_a440.kbm", None)]
    for fname, sysname in targets:
        try:
            out = guard.reserve_output_file(str(FL_TUNING / fname), suffixes=(".scl", ".kbm"))
        except SecurityError as e:
            skipped.append(f"{fname}: {e}")
            continue
        if sysname is None:
            export_scala_kbm_file(output_path=str(out), middle_note=60, ref_note=69, ref_freq=440.0)
        else:
            export_scala_scl_file(system_name=sysname, output_path=str(out))
        written.append(str(out))
    status = Status.PASS_VERIFIED if written and all(Path(p).stat().st_size > 0 for p in written) else (
        Status.BLOCKED if not written else Status.FAIL)
    logger.info("Scala tunings: %d written, %d skipped", len(written), len(skipped))
    return tag(status, f"Scala tunings into {FL_TUNING}: {len(written)} written, {len(skipped)} skipped."
               + ("\nwritten: " + ", ".join(Path(p).name for p in written) if written else "")
               + ("\nskipped: " + "; ".join(skipped) if skipped else ""))


@mcp.tool()
def fl_calculate_sensory_dissonance(f1: float, f2: float) -> str:
    """
    Calculates the psychoacoustic sensory dissonance between two frequencies (Hz)
    using the Sethares / Plomp-Levelt formula.
    """
    f_min, f_max = min(f1, f2), max(f1, f2)
    if f_min == f_max or f_min <= 0:
        return f"Sensory Dissonance between {f1:.1f}Hz and {f2:.1f}Hz: 0.0000 (Pure Unison)"

    s1, s2 = 0.0207, 18.96
    s = 0.24 / (s1 * f_min + s2)
    diff = f_max - f_min
    a, b = 3.5, 5.75
    d = max(0.0, math.exp(-a * s * diff) - math.exp(-b * s * diff))
    return f"Sensory Dissonance between {f1:.1f}Hz and {f2:.1f}Hz: {d:.4f} (Sethares Roughness Index)"


# ═══════════════════════════════════════════════════════════════
# 7. PIANO ROLL SCRIPT MANAGEMENT & DEPLOYMENT
# ═══════════════════════════════════════════════════════════════
@mcp.tool()
def fl_list_piano_roll_scripts() -> str:
    """Lists all installed Piano Roll scripts (.py and .pyscript) in FL Studio 2025."""
    if not FL_PIANOROLL.exists():
        return f"Directory not found: {FL_PIANOROLL}"
    scripts = sorted(list(FL_PIANOROLL.glob("*.py")) + list(FL_PIANOROLL.glob("*.pyscript")))
    lines = [f"Installed Piano Roll Scripts in FL Studio ({len(scripts)} total):"]
    for s in scripts:
        lines.append(f"  • {s.name}")
    return "\n".join(lines)


DEPLOY_MARKER = "# deployed-by: antigravity-mcp"


@mcp.tool()
def fl_deploy_custom_piano_roll_script(script_name: str, code_content: str, overwrite: bool = False) -> str:
    """
    Deploys a Piano Roll script into FL Studio's 'Piano roll scripts' folder.

    PRIVILEGED: the script runs inside FL Studio with the user's rights. The AST
    check below is a sanity filter, NOT a sandbox. Deployment is disabled unless
    the operator sets ANTIGRAVITY_ALLOW_SCRIPT_DEPLOY=1.
    script_name: bare file name [A-Za-z0-9 _.-], '.py'/'.pyscript' added if missing.
    overwrite=True only replaces scripts previously deployed by this server.
    """
    name = str(script_name)
    if not name.endswith((".py", ".pyscript")):
        name += ".py"
    try:
        validate_filename(name, (".py", ".pyscript"), "script_name")
    except SecurityError as e:
        return tag(Status.BLOCKED, f"security boundary: {e}")

    try:
        tree = ast.parse(code_content, filename=name)
    except SyntaxError as se:
        return f"SyntaxError in script at line {se.lineno}: {se.msg}"
    func_names = {node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}
    has_create_score = "createScore" in func_names
    has_dialog_apply = ("createDialog" in func_names and "apply" in func_names)
    if not (has_create_score or has_dialog_apply):
        return f"Missing required entrypoints: script must define 'createScore()' or 'createDialog()' + 'apply(form)'. Found: {func_names}"

    if not deploy_enabled():
        return tag(Status.BLOCKED, "script deployment is a privileged capability; set "
                   "ANTIGRAVITY_ALLOW_SCRIPT_DEPLOY=1 for this server to enable it")

    guard = path_guard()
    target = FL_PIANOROLL / name
    body = f"{DEPLOY_MARKER}\n{code_content}"
    try:
        if overwrite and target.exists():
            with open(target, encoding="utf-8", errors="replace") as fh:
                if fh.readline().rstrip("\n") != DEPLOY_MARKER:
                    return tag(Status.BLOCKED, f"{target} was not deployed by this server; refusing to overwrite")
            tmp = guard.reserve_output_file(str(FL_PIANOROLL / f".{name}.{os.getpid()}.tmp"), cap=Capability.EXEC)
            tmp.write_text(body, encoding="utf-8")
            os.replace(tmp, target)
        else:
            out = guard.reserve_output_file(str(target), suffixes=(".py", ".pyscript"), cap=Capability.EXEC)
            out.write_text(body, encoding="utf-8")
    except SecurityError as e:
        return tag(Status.BLOCKED, f"Script already exists or path refused: {e}. Set overwrite=True only for scripts this server deployed.")
    mode = "Interactive Dialog" if has_dialog_apply else "Direct Batch"
    logger.info("Deployed custom Piano Roll script: %s [%s]", name, mode)
    return tag(Status.PASS_VERIFIED, f"Successfully deployed '{name}' [{mode}] to {target} ({target.stat().st_size} bytes).")


# ═══════════════════════════════════════════════════════════════
# 8. BINARY REVERSE ENGINEERING & HEADER INSPECTOR
# ═══════════════════════════════════════════════════════════════
@mcp.tool()
def fl_inspect_binary_header(file_path: str) -> Dict[str, Any]:
    """
    Reverse-engineers and parses the binary header of an FL Studio project (.flp)
    or an uncompressed RIFF WAVE (.wav) stem, extracting sample rate, bit depth,
    duration, PPQ resolution, and bars.
    """
    path = Path(os.path.expanduser(file_path))
    if not path.exists():
        return {"error": f"File does not exist: {path}"}

    with open(path, "rb") as f:
        data = f.read(256)

    # 1. FL Studio Project Binary (.flp)
    if data[:4] == b'FLhd':
        struct.unpack('<I', data[4:8])[0]
        fmt_type, channels, ppq = struct.unpack('<HHH', data[8:14])
        chunk_type = data[14:18].decode('ascii', errors='ignore')
        return {
            "file_type": "FL Studio Project Binary",
            "file_path": str(path),
            "magic_header": "FLhd",
            "format_type": fmt_type,
            "channel_count": channels,
            "ppq_resolution": ppq,
            "data_chunk_header": chunk_type,
            "file_size_bytes": path.stat().st_size
        }

    # 2. RIFF WAVE Audio Binary (.wav)
    elif data[:4] == b'RIFF' and data[8:12] == b'WAVE':
        chunk_size = struct.unpack('<I', data[4:8])[0]
        audio_format, channels, sample_rate, byte_rate, block_align, bits_per_sample = struct.unpack('<HHIIHH', data[20:36])
        duration_sec = (chunk_size - 36) / byte_rate if byte_rate > 0 else 0
        return {
            "file_type": "RIFF WAVE Audio Stem",
            "file_path": str(path),
            "audio_format": "PCM Uncompressed" if audio_format == 1 else "IEEE Float",
            "channels": channels,
            "sample_rate_hz": sample_rate,
            "bits_per_sample": bits_per_sample,
            "duration_sec": round(duration_sec, 2),
            "bars_at_112bpm": round((duration_sec / 60.0) * (112.0 / 4), 2),
            "file_size_bytes": path.stat().st_size
        }

    return {
        "file_type": "Generic Binary / Unknown",
        "file_path": str(path),
        "header_hex": data[:16].hex(),
        "file_size_bytes": path.stat().st_size
    }


@mcp.tool()
def fl_analyze_audio_spectrum(file_path: str) -> Dict[str, Any]:
    """
    Performs comprehensive spectral, loudness (ITU-R BS.1770 / EBU R128),
    crest factor (dynamic punch), spectral centroid, and exergy audit on a WAV audio stem.
    """
    path = Path(os.path.expanduser(file_path))
    if not path.exists():
        return {"error": f"Audio file not found: {path}"}
    try:
        from scripts.spectral_audio_auditor import analyze_audio_spectrum
        return analyze_audio_spectrum(path)
    except Exception as e:
        logger.error("fl_analyze_audio_spectrum failed: %s", e)
        return {"error": f"Spectral analysis error: {e}"}


@mcp.tool()
def fl_decompile_binary_preset(file_path: str) -> Dict[str, Any]:
    """
    Decompiles and parses raw FL Studio binary project (.flp) or plugin preset (.fst)
    chunks, extracting channel headers, event streams, and binary metadata.
    """
    path = Path(os.path.expanduser(file_path))
    if not path.exists():
        return {"error": f"File not found: {path}"}
    try:
        from scripts.fl_fst_decompiler_and_patcher_builder import FLBinaryDecompiler
        decompiler = FLBinaryDecompiler(str(path))
        return decompiler.load_and_decompile()
    except Exception as e:
        logger.error("fl_decompile_binary_preset failed: %s", e)
        return {"error": f"Decompilation error: {e}"}


# ═══════════════════════════════════════════════════════════════
# 9. RAW MIDI INJECTION & HARDWARE BUS
# ═══════════════════════════════════════════════════════════════
@mcp.tool()
def fl_send_raw_midi(channel: int, message_type: str, data1: int, data2: int = 0) -> str:
    """
    Sends one raw MIDI event to 'Antigravity MCP Out' (fire-and-forget: there is
    no ACK for raw events, so the result is never PASS_VERIFIED).
    channel: 0-15. message_type: 'control_change', 'note_on', 'note_off', 'pitchwheel', 'program_change'.
    data1: note / CC (0-127), program (0-127) or pitch (-8192..8191). data2: 0-127.
    """
    try:
        mtype = validate_choice(str(message_type).lower(),
                                ["control_change", "note_on", "note_off", "pitchwheel", "program_change"],
                                "message_type")
        chan = validate_int(channel, 0, 15, "channel")
        if mtype == "pitchwheel":
            d1 = validate_int(data1, -8192, 8191, "data1")
        else:
            d1 = validate_int(data1, 0, 127, "data1")
        d2 = validate_int(data2, 0, 127, "data2")
    except SecurityError as e:
        return f"Unsupported or invalid MIDI event: {e}"

    if mtype == "control_change":
        msg = mido.Message("control_change", channel=chan, control=d1, value=d2)
    elif mtype in ("note_on", "note_off"):
        msg = mido.Message(mtype, channel=chan, note=d1, velocity=d2)
    elif mtype == "pitchwheel":
        msg = mido.Message("pitchwheel", channel=chan, pitch=d1)
    else:
        msg = mido.Message("program_change", channel=chan, program=d1)
    try:
        get_bridge().send(msg)
    except Exception as e:
        return tag(Status.BLOCKED, f"MIDI not sent: {e}")
    return tag(Status.NOT_TESTED, f"Sent MIDI {msg} on 'Antigravity MCP Out' (no ACK for raw events; effect unverified).")


# ═══════════════════════════════════════════════════════════════
# 10. MUSIC ASSETS CATALOG & BOUNCE SYNC
# ═══════════════════════════════════════════════════════════════
@mcp.tool()
def fl_catalog_music_bounces(follow_symlinks: bool = True) -> Dict[str, Any]:
    """
    Catalogs and audits all exported audio, stems, and MIDI projects in ~/Music/FL Studio Bounces/
    verifying compliance with the Music Centralization Invariant.
    """
    if not MUSIC_BOUNCES_DIR.exists():
        return {"error": f"Directory not found: {MUSIC_BOUNCES_DIR}"}

    catalog = []
    for root, dirs, files in os.walk(str(MUSIC_BOUNCES_DIR), followlinks=follow_symlinks):
        for fname in sorted(files):
            if fname.startswith('.'):
                continue
            fpath = Path(root) / fname
            try:
                st = fpath.stat()
                rel_path = str(fpath.relative_to(MUSIC_BOUNCES_DIR))
                catalog.append({
                    "relative_path": rel_path,
                    "filename": fname,
                    "extension": fpath.suffix.lower(),
                    "size_kb": round(st.st_size / 1024.0, 1),
                    "modified": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_mtime)),
                    "path": str(fpath)
                })
            except Exception as e:
                logger.warning("Could not stat %s: %s", fpath, e)

    return {
        "catalog_root": str(MUSIC_BOUNCES_DIR),
        "total_files": len(catalog),
        "assets": catalog
    }


# ═══════════════════════════════════════════════════════════════
# 11. APPLEScript DAW WINDOW STATE & EXPORT SHORTCUT
# ═══════════════════════════════════════════════════════════════
@mcp.tool()
def fl_query_daw_window_state() -> Dict[str, Any]:
    """
    Inspects macOS System Events to verify whether FL Studio 2025 ('OsxFL')
    is running, frontmost, and lists open window titles.
    """
    try:
        check_proc = 'tell application "System Events" to (name of processes) contains "OsxFL"'
        is_running = subprocess.check_output(["osascript", "-e", check_proc], text=True).strip() == "true"
        
        if not is_running:
            return {"fl_studio_running": False, "status": "FL Studio 2025 is not running"}

        check_front = 'tell application "System Events" to (name of first application process whose frontmost is true) is "OsxFL"'
        is_front = subprocess.check_output(["osascript", "-e", check_front], text=True).strip() == "true"

        get_windows = 'tell application "System Events" to tell process "OsxFL" to get name of every window'
        windows = subprocess.check_output(["osascript", "-e", get_windows], text=True).strip().split(", ")

        return {
            "fl_studio_running": True,
            "is_frontmost": is_front,
            "active_windows": [w for w in windows if w.strip()]
        }
    except Exception as e:
        return {"error": f"AppleScript inspection failed: {e}"}


@mcp.tool()
def fl_get_live_telemetry() -> Dict[str, Any]:
    """
    Returns FL Studio telemetry written by the controller script into the private
    runtime dir (~/.antigravity_mcp, 0700). Accepted only if the file is owned by
    this user with no group/other permissions, carries THIS server session id
    and is fresher than 3 s. Otherwise reports BLOCKED and falls back to
    process inspection, clearly labelled as such.
    """
    b = get_bridge()
    status, data, reason = b.read_telemetry()
    now = time.time()
    if status in (Status.PASS_VERIFIED, Status.SIMULATED):
        data.update(evidence_status=status.value, telemetry_source="HARDWARE_CONTROLLER_CLOSED_LOOP",
                    evidence_reason=reason)
        return data

    daw_state = fl_query_daw_window_state()
    return {
        "status": "DAW_ONLINE_NO_CONTROLLER" if daw_state.get("fl_studio_running") else "DAW_OFFLINE",
        "evidence_status": status.value,
        "evidence_reason": reason,
        "telemetry_source": "PROCESS_FALLBACK",
        "fl_studio_running": daw_state.get("fl_studio_running", False),
        "is_frontmost": daw_state.get("is_frontmost", False),
        "active_windows": daw_state.get("active_windows", []),
        "midi_port_open": b.port() is not None,
        "timestamp": now,
        "iso_time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
    }


@mcp.tool()
def fl_trigger_export_shortcut(format: str = "wav") -> str:
    """
    Sends export keyboard shortcut to FL Studio 2025 via macOS System Events:
    format: 'wav' (Cmd+R), 'mp3' (Cmd+Shift+R), 'midi' (Cmd+Shift+M).
    """
    fmt = format.lower()
    try:
        if fmt == "wav":
            script = 'tell application "System Events" to tell process "OsxFL" to keystroke "r" using command down'
        elif fmt == "mp3":
            script = 'tell application "System Events" to tell process "OsxFL" to keystroke "r" using {command down, shift down}'
        elif fmt == "midi":
            script = 'tell application "System Events" to tell process "OsxFL" to keystroke "m" using {command down, shift down}'
        else:
            return f"Unsupported export format '{format}'. Choose from 'wav', 'mp3', 'midi'."

        subprocess.run(["osascript", "-e", script], check=True)
        return f"Triggered export dialog for '{fmt.upper()}' in FL Studio."
    except Exception as e:
        return f"Failed to trigger export shortcut: {e}"


# ═══════════════════════════════════════════════════════════════
# 11. ADVANCED PROCEDURAL ENGINES & SOVEREIGN COCKPIT (v10.0)
# ═══════════════════════════════════════════════════════════════
@mcp.tool()
def fl_generate_fsc_score(
    output_path: Optional[str] = None,
    root_pitch: int = 50,
    bars: int = 4
) -> Dict[str, Any]:
    """
    Generates a native FL Studio Piano Roll Score (.fsc) binary file matching
    Image-Line event specification (FLhd + FLdt note stream).
    Defaults to saving in ~/Music/FL Studio Bounces/Scores/Dark_Cyber_Flamenco_Score.fsc.
    """
    try:
        from scripts.fl_fsc_score_builder import FLScoreBuilder
        if not output_path:
            out_file = MUSIC_BOUNCES_DIR / "Scores" / "Dark_Cyber_Flamenco_Score.fsc"
        else:
            out_file = Path(output_path).expanduser().resolve()

        builder = FLScoreBuilder(ppq=96)
        builder.add_flamenco_compas(root_pitch=root_pitch, bars=bars)
        res = builder.export_fsc(str(out_file))
        logger.info(f"Generated FL Studio Score (.fsc) → {out_file}")
        return res
    except Exception as e:
        logger.error(f"Failed to generate FSC score: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_slice_audio_transients(
    input_wav: Optional[str] = None,
    output_dir: Optional[str] = None,
    sensitivity: float = 1.6,
    min_slice_ms: float = 80.0,
    bpm: float = 112.0
) -> Dict[str, Any]:
    """
    Slices an audio WAV file into sample-accurate zero-crossing chops,
    exporting slice WAV files, a chromatic trigger MIDI file, and a native .fsc score.
    Defaults to slicing ~/Music/FL Studio Bounces/Dark_Cyber_Flamenco_Audio_Preview_16Bars.wav.
    """
    try:
        from scripts.audio_transient_slicer import slice_audio_file
        if not input_wav:
            target_wav = MUSIC_BOUNCES_DIR / "Dark_Cyber_Flamenco_Audio_Preview_16Bars.wav"
        else:
            target_wav = Path(input_wav).expanduser().resolve()

        res = slice_audio_file(
            input_wav=str(target_wav),
            output_dir=output_dir,
            sensitivity=sensitivity,
            min_slice_ms=min_slice_ms,
            bpm=bpm
        )
        logger.info(f"Sliced {res.get('total_slices', 0)} audio transients → {res.get('directory')}")
        return res
    except Exception as e:
        logger.error(f"Failed to slice audio transients: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_generate_midi_cc_automation(
    curve_type: str = "all",
    bars: int = 4,
    bpm: float = 112.0
) -> Dict[str, Any]:
    """
    Generates high-resolution continuous MIDI CC and 14-bit Pitch Bend curves:
    - 'vibrato': Flamenco microtonal guitar tremolo and pitch-bends
    - 'sidechain': Cyberpunk exponential pumping ducking curve (CC #20)
    - 'filter': Resonant acid cutoff sweep (CC #74)
    - 'pan': Stereo autopan LFO (CC #10)
    - 'all': All four automation curves into ~/Music/FL Studio Bounces/Automation/
    """
    try:
        from scripts.midi_cc_automation_generator import build_automation_pack
        res = build_automation_pack(curve_type=curve_type, bars=bars, bpm=bpm)
        logger.info(f"Generated MIDI CC automation pack ({curve_type}) → {res.get('directory')}")
        return res
    except Exception as e:
        logger.error(f"Failed to generate MIDI CC automation: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_generate_sytrus_microtonal_preset() -> Dict[str, Any]:
    """
    Generates and installs native microtonal Scala tunings (.scl, .kbm) and
    preset files (.fst) for Sytrus and Harmor directly into FL Studio directories
    and mirrors them to ~/Music/FL Studio Bounces/Presets/.
    """
    try:
        from scripts.sytrus_harmor_preset_generator import build_sytrus_harmor_presets
        res = build_sytrus_harmor_presets()
        logger.info(f"Generated {res.get('total_installed')} Sytrus/Harmor presets and tunings")
        return res
    except Exception as e:
        logger.error(f"Failed to generate Sytrus/Harmor presets: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_start_cockpit_server(port: int = 8844) -> Dict[str, Any]:
    """
    Starts the live bidirectional HTTP/SSE Web Cockpit server on port 8844.
    Enables tactile browser control of FL Studio (Safari / Chrome), live telemetry,
    and direct CoreMIDI CC dispatching.
    """
    try:
        from scripts.fl_live_cockpit_server import start_cockpit_server
        res = start_cockpit_server(port=port)
        logger.info(f"Cockpit server: {res}")
        return res
    except Exception as e:
        logger.error(f"Failed to start cockpit server: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_stop_cockpit_server() -> Dict[str, Any]:
    """
    Stops the running live bidirectional HTTP/SSE Web Cockpit server.
    """
    try:
        from scripts.fl_live_cockpit_server import stop_cockpit_server
        res = stop_cockpit_server()
        logger.info(f"Cockpit server shutdown: {res}")
        return res
    except Exception as e:
        logger.error(f"Failed to stop cockpit server: {e}")
        return {"status": "ERROR", "error": str(e)}


# ═══════════════════════════════════════════════════════════════
# 11.2 TOPOLOGICAL JUMP & KERNEL CO-PROCESSING (v11.0)
# ═══════════════════════════════════════════════════════════════
@mcp.tool()
def fl_commit_causal_mix_transaction(
    mutations: List[Dict[str, Any]],
    execute_midi: bool = True
) -> Dict[str, Any]:
    """
    Executes an ACID transactional mutation on the FL Studio mixer routing DAG.
    Validates headroom constraints (prevents digital clipping) and cycle detection
    (prevents acoustic feedback loops) before dispatching to CoreMIDI.
    Performs automatic topological rollback if any hardware dispatch error occurs.
    """
    try:
        from scripts.c5_causal_mixer_dag import CausalMixerDAG
        dag = CausalMixerDAG()
        res = dag.commit_transaction(mutations, execute_midi=execute_midi)
        logger.info(f"Causal mix transaction: {res.get('status')} (tx: {res.get('transaction_id')})")
        return res
    except Exception as e:
        logger.error(f"Failed to execute causal mix transaction: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_audit_shm_telemetry() -> Dict[str, Any]:
    """
    Reads the real-time FL Studio telemetry from the POSIX Shared Memory ring-buffer
    at sub-microsecond latency (zero disk I/O, lock-free sequence consistency).
    """
    try:
        from scripts.c5_shm_telemetry_ring import C5SharedMemoryRing
        ring = C5SharedMemoryRing(create_if_missing=True)
        res = ring.read_frame()
        return res
    except Exception as e:
        logger.error(f"Failed to read SHM telemetry: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_diagnose_daw_health_kernel() -> Dict[str, Any]:
    """
    Performs deep kernel-level inspection of FL Studio (OsxFL) on macOS without
    truncating command-line arguments (strict compliance with process_diagnostics_invariant).
    Audits Mach thread count, CPU duty cycle, RSS memory footprint, and spinlock states.
    """
    try:
        from scripts.c5_fl_watchdog_guard import inspect_fl_process_kernel
        res = inspect_fl_process_kernel()
        logger.info(f"Kernel watchdog diagnostic: {res.get('status')} ({res.get('health')})")
        return res
    except Exception as e:
        logger.error(f"Failed to diagnose DAW kernel health: {e}")
        return {"status": "ERROR", "error": str(e)}


# ═══════════════════════════════════════════════════════════════
# 11.3 TRANSCENDENTAL PROCEDURAL & COGNITIVE ENGINES (v12.0)
# ═══════════════════════════════════════════════════════════════
@mcp.tool()
def fl_transcribe_audio_to_score(
    wav_path: Optional[str] = None,
    hop_ms: float = 30.0,
    bpm: float = 112.0
) -> Dict[str, Any]:
    """
    Transcribes monophonic/polyphonic audio stems to native FL Studio Piano Roll Score (.fsc)
    using YIN fundamental frequency extraction and microtonal deviation calculation (cents).
    Defaults to transcribing ~/Music/FL Studio Bounces/Stems/Dark_Cyber_Flamenco_Stems_16Bars/03_Rolling_Cyber_Bass.wav.
    """
    try:
        from scripts.audio_to_score_transcriber import transcribe_audio_to_notes
        if not wav_path:
            target = MUSIC_BOUNCES_DIR / "Stems" / "Dark_Cyber_Flamenco_Stems_16Bars" / "03_Rolling_Cyber_Bass.wav"
        else:
            target = Path(wav_path).expanduser().resolve()

        res = transcribe_audio_to_notes(str(target), hop_ms=hop_ms, bpm=bpm)
        logger.info(f"Transcribed {res.get('total_notes_detected', 0)} notes → {res.get('exported_fsc')}")
        return res
    except Exception as e:
        logger.error(f"Failed to transcribe audio: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_rearrange_slices_generative(
    style: str = "bulerias_cyber_drill",
    bars: int = 4,
    bpm: float = 112.0,
    random_seed: int = 42
) -> Dict[str, Any]:
    """
    Generates algorithmic breakbeat and compás arrangements triggering transient slices.
    styles: 'bulerias_cyber_drill' (12-beat compás with drill rolls), 'markov_breakcore', 'tangos_funk'.
    Exports native .fsc score directly into ~/Music/FL Studio Bounces/Generative_Arrangements/.
    """
    try:
        from scripts.slice_breakbeat_rearranger import generate_slice_arrangement
        res = generate_slice_arrangement(style=style, bars=bars, bpm=bpm, random_seed=random_seed)
        logger.info(f"Generated generative arrangement ({style}) → {res.get('exported_fsc')}")
        return res
    except Exception as e:
        logger.error(f"Failed to generate slice arrangement: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_render_tui_cockpit() -> str:
    """
    Renders an ASCII ANSI terminal dashboard snapshot displaying live DAW state,
    VU meters, CoreMIDI status, and POSIX SHM memory latency.
    """
    try:
        from scripts.fl_tui_cockpit import render_ascii_dashboard_snapshot
        return render_ascii_dashboard_snapshot()
    except Exception as e:
        return f"Failed to render TUI cockpit: {e}"


@mcp.tool()
def fl_calculate_microtonal_retuning(
    temperament: str = "just_intonation_5limit"
) -> Dict[str, Any]:
    """
    Calculates cent-level pitch deviations and 14-bit pitch bend offsets for
    Just Intonation (5-limit/7-limit) or Flamenco Hijaz (24-TET) relative to 12-TET.
    temperaments: 'just_intonation_5limit', 'flamenco_hijaz'.
    """
    try:
        from scripts.microtonal_retuning_matrix import compute_retuning_offsets
        res = compute_retuning_offsets(temperament=temperament)
        logger.info(f"Calculated microtonal retuning ({temperament}) → {res.get('exported_json')}")
        return res
    except Exception as e:
        logger.error(f"Failed to calculate microtonal retuning: {e}")
        return {"status": "ERROR", "error": str(e)}


# ═══════════════════════════════════════════════════════════════
# 11.4 AUTOPOIETIC SYNTHESIS & OMEGA BINARY COMPILER (v13.0)
# ═══════════════════════════════════════════════════════════════
@mcp.tool()
def fl_compile_flp_project(output_path: Optional[str] = None) -> Dict[str, Any]:
    """
    Compiles a complete, native FL Studio Project (.flp) binary file from pure Python
    without requiring FL Studio to be open. Sets up channels, notes, BPM (112),
    and title. Defaults to ~/Music/FL Studio Bounces/Projects/Dark_Cyber_Flamenco_Master_v13.flp.
    """
    try:
        from scripts.fl_flp_project_builder import compile_dark_cyber_flamenco_flp
        res = compile_dark_cyber_flamenco_flp(output_file=output_path)
        logger.info(f"Compiled native FL Studio project (.flp) → {res.get('project_file')}")
        return res
    except Exception as e:
        logger.error(f"Failed to compile FLP project: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_carve_psychoacoustic_masking(
    stem_a_path: Optional[str] = None,
    stem_b_path: Optional[str] = None,
    name_a: str = "Kick",
    name_b: str = "Bass"
) -> Dict[str, Any]:
    """
    Analyzes mutual auditory spectral masking across the 24 Bark critical bands (Zwicker model)
    between two conflicting audio stems, calculating SMR (Signal-to-Mask Ratio) and
    generating dynamic parametric EQ carving recommendations (notch frequencies, Q, and dB cuts).
    Defaults to comparing Kick vs Bass stems.
    """
    try:
        from scripts.psychoacoustic_masking_carver import analyze_spectral_masking
        if not stem_a_path:
            file_a = str(MUSIC_BOUNCES_DIR / "Stems" / "Dark_Cyber_Flamenco_Stems_16Bars" / "01_Kick_4onTheFloor.wav")
        else:
            file_a = stem_a_path

        if not stem_b_path:
            file_b = str(MUSIC_BOUNCES_DIR / "Stems" / "Dark_Cyber_Flamenco_Stems_16Bars" / "03_Rolling_Cyber_Bass.wav")
        else:
            file_b = stem_b_path

        res = analyze_spectral_masking(file_a, file_b, name_a=name_a, name_b=name_b)
        logger.info(f"Psychoacoustic masking analysis: {res.get('total_critical_clashes')} clashes found")
        return res
    except Exception as e:
        logger.error(f"Failed to analyze psychoacoustic masking: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_synthesize_neuroacoustic_entrainment(
    wave_type: str = "gamma_40hz",
    duration_sec: float = 34.29,
    carrier_freq_hz: float = 146.83
) -> Dict[str, Any]:
    """
    Synthesizes phase-coherent neuroacoustic brainwave entrainment stems:
    - 'gamma_40hz': 40 Hz Gamma binaural beat (focus, analytical binding)
    - 'theta_6hz': 6 Hz Theta binaural beat (deep trance, meditative flow)
    - 'isochronic_gamma': 40 Hz Isochronic pulse with Hann amplitude modulation
    Tuned to the musical root harmonic (D3 = 146.83 Hz).
    """
    try:
        from scripts.neuroacoustic_brainwave_entrainment import synthesize_entrainment_stem
        res = synthesize_entrainment_stem(
            wave_type=wave_type,
            duration_sec=duration_sec,
            carrier_freq_hz=carrier_freq_hz
        )
        logger.info(f"Synthesized neuroacoustic entrainment ({wave_type}) → {res.get('output_file')}")
        return res
    except Exception as e:
        logger.error(f"Failed to synthesize neuroacoustic entrainment: {e}")
        return {"status": "ERROR", "error": str(e)}


# ═══════════════════════════════════════════════════════════════
# 11.5 SPATIAL CONTINUUM & SPECTRAL DEMIXING ENGINES (v14.0)
# ═══════════════════════════════════════════════════════════════
@mcp.tool()
def fl_encode_ambisonics_bformat(
    input_wav: Optional[str] = None,
    output_wav: Optional[str] = None,
    azimuth_deg: float = 45.0,
    elevation_deg: float = 0.0,
    distance_m: float = 2.0,
    rotate_yaw_deg: float = 0.0,
    rotate_pitch_deg: float = 0.0,
    rotate_roll_deg: float = 0.0
) -> Dict[str, Any]:
    """
    Encodes mono/stereo audio stems into 1st-Order Ambisonics (FOA) B-format (ambiX ACN-SN3D)
    with full SO(3) Euler head-tracking rotation (yaw, pitch, roll) and 3D spherical coordinates (azimuth, elevation, distance).
    Channels: W (Omni), Y (Left-Right), Z (Up-Down), X (Front-Back).
    """
    try:
        from scripts.ambisonics_bformat_encoder import encode_to_ambisonics_bformat
        if not input_wav:
            in_file = str(MUSIC_BOUNCES_DIR / "Dark_Cyber_Flamenco_Audio_Preview_16Bars.wav")
        else:
            in_file = input_wav

        res = encode_to_ambisonics_bformat(
            input_wav=in_file,
            output_wav=output_wav,
            azimuth_deg=azimuth_deg,
            elevation_deg=elevation_deg,
            distance_m=distance_m,
            rotate_yaw_deg=rotate_yaw_deg,
            rotate_pitch_deg=rotate_pitch_deg,
            rotate_roll_deg=rotate_roll_deg
        )
        logger.info(f"Ambisonics B-Format encoded → {res.get('output_file')}")
        return res
    except Exception as e:
        logger.error(f"Failed to encode Ambisonics B-Format: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_spatialize_binaural_3d(
    input_wav: Optional[str] = None,
    output_wav: Optional[str] = None,
    azimuth_deg: float = 30.0,
    elevation_deg: float = 10.0,
    distance_m: float = 1.8
) -> Dict[str, Any]:
    """
    Spatializes audio stems into fully exteriorized 3D Binaural sound via Woodworth spherical head model
    (exact ITD delay calculation + Brown & Duda frequency-dependent ILD head shadow IIR filter + pinna notch elevation cue).
    Anti in-head localization.
    """
    try:
        from scripts.binaural_woodworth_spatializer import spatialize_binaural_woodworth
        if not input_wav:
            in_file = str(MUSIC_BOUNCES_DIR / "Dark_Cyber_Flamenco_Audio_Preview_16Bars.wav")
        else:
            in_file = input_wav

        res = spatialize_binaural_woodworth(
            input_wav=in_file,
            output_wav=output_wav,
            azimuth_deg=azimuth_deg,
            elevation_deg=elevation_deg,
            distance_m=distance_m
        )
        logger.info(f"Binaural 3D spatialized → {res.get('output_file')}")
        return res
    except Exception as e:
        logger.error(f"Failed to spatialize Binaural 3D: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_separate_harmonic_percussive(
    input_wav: Optional[str] = None,
    output_dir: Optional[str] = None,
    time_kernel_frames: int = 31,
    freq_kernel_bins: int = 17,
    mask_power: float = 2.0
) -> Dict[str, Any]:
    """
    Dissects composite audio stems into pure continuous Harmonic tones and transient Percussive bursts
    via 2D STFT median filtering (FitzGerald / Ono algorithm) with energy-conserving soft Wiener power masks.
    """
    try:
        from scripts.spectral_hpss_demixer import separate_harmonic_percussive
        if not input_wav:
            in_file = str(MUSIC_BOUNCES_DIR / "Dark_Cyber_Flamenco_Audio_Preview_16Bars.wav")
        else:
            in_file = input_wav

        res = separate_harmonic_percussive(
            input_wav=in_file,
            output_dir=output_dir,
            time_kernel_frames=time_kernel_frames,
            freq_kernel_bins=freq_kernel_bins,
            mask_power=mask_power
        )
        logger.info(f"HPSS spectral demixing: Harmonic={res.get('energy_ratio_harmonic')}, Percussive={res.get('energy_ratio_percussive')}")
        return res
    except Exception as e:
        logger.error(f"Failed to execute HPSS spectral demixing: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_compile_playlist_arrangement(
    bpm: float = 112.0,
    output_path: Optional[str] = None
) -> Dict[str, Any]:
    """
    Compiles a complete 64-bar multi-section song arrangement (Intro, Bulerías Verse, Cyber Drop,
    Hijaz Breakdown, Climax Outro) directly into a native .flp binary project file and timeline arrangement manifest.
    """
    try:
        from scripts.fl_playlist_arranger import compile_playlist_song_arrangement
        res = compile_playlist_song_arrangement(bpm=bpm, output_path=output_path)
        logger.info(f"Compiled 64-bar song arrangement FLP → {res.get('flp_project_file')}")
        return res
    except Exception as e:
        logger.error(f"Failed to compile playlist song arrangement: {e}")
        return {"status": "ERROR", "error": str(e)}


# ═══════════════════════════════════════════════════════════════
# 11.6 FORMAL VERIFICATION & ZENITH MASTERING SUITE (v15.0)
# ═══════════════════════════════════════════════════════════════
@mcp.tool()
def fl_verify_mixer_gain_staging(
    faders: Optional[Dict[int, float]] = None,
    sends: Optional[List[Dict[str, Any]]] = None,
    target_headroom_db: float = 1.0
) -> Dict[str, Any]:
    """
    Formally verifies mixer DAG gain-staging, transfer gains, and master bus accumulation
    using Linear Programming to guarantee True-Peak headroom and eliminate digital clipping.
    Automatically computes optimal Pareto-safe fader remediations if headroom is violated.
    """
    try:
        from scripts.c5_gain_staging_formal_verifier import verify_mixer_gain_staging
        res = verify_mixer_gain_staging(faders=faders, sends=sends, target_headroom_db=target_headroom_db)
        logger.info(f"Formally verified mixer gain staging → {res.get('status')} (Headroom={res.get('coherent_headroom_db')} dB)")
        return res
    except Exception as e:
        logger.error(f"Failed to formally verify gain staging: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_synthesize_granular_cloud(
    input_wav: Optional[str] = None,
    output_wav: Optional[str] = None,
    grain_duration_ms: float = 45.0,
    density_grains_per_sec: float = 40.0,
    time_stretch_ratio: float = 0.5,
    pitch_scatter_cents: float = 35.0,
    output_duration_sec: float = 12.0
) -> Dict[str, Any]:
    """
    Synthesizes a dense stochastic Curtis Roads granular cloud texture from an audio stem,
    with microtonal pitch scatter, spatial pan distribution, and time-stretching.
    """
    try:
        from scripts.granular_cloud_texture_synthesizer import synthesize_granular_cloud
        if not input_wav:
            in_file = str(MUSIC_BOUNCES_DIR / "Dark_Cyber_Flamenco_Audio_Preview_16Bars.wav")
        else:
            in_file = input_wav

        res = synthesize_granular_cloud(
            input_wav=in_file,
            output_wav=output_wav,
            grain_duration_ms=grain_duration_ms,
            density_grains_per_sec=density_grains_per_sec,
            time_stretch_ratio=time_stretch_ratio,
            pitch_scatter_cents=pitch_scatter_cents,
            output_duration_sec=output_duration_sec
        )
        logger.info(f"Synthesized granular cloud ({res.get('total_grains_rendered')} grains) → {res.get('output_file')}")
        return res
    except Exception as e:
        logger.error(f"Failed to synthesize granular cloud: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_convolve_acoustic_space(
    input_wav: Optional[str] = None,
    output_wav: Optional[str] = None,
    room_profile: str = "alhambra_flamenco_cave",
    wet_mix: float = 0.35
) -> Dict[str, Any]:
    """
    Convolves an audio stem with a physical room impulse response (Sabine RT60 + specular early reflections).
    Room profiles:
    - 'alhambra_flamenco_cave': Intimate limestone cave (RT60 ~1.8s)
    - 'cyber_cathedral': Cavernous marble space (RT60 ~4.2s)
    - 'concrete_bunker': Industrial bare concrete (RT60 ~2.4s)
    """
    try:
        from scripts.convolution_reverb_acoustician import convolve_acoustic_space
        if not input_wav:
            in_file = str(MUSIC_BOUNCES_DIR / "Dark_Cyber_Flamenco_Audio_Preview_16Bars.wav")
        else:
            in_file = input_wav

        res = convolve_acoustic_space(
            input_wav=in_file,
            output_wav=output_wav,
            room_profile=room_profile,
            wet_mix=wet_mix
        )
        logger.info(f"Convolved acoustic space ({res.get('room_name')}) → {res.get('output_file')}")
        return res
    except Exception as e:
        logger.error(f"Failed to convolve acoustic space: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_master_audio_ebu_r128(
    input_wav: Optional[str] = None,
    output_wav: Optional[str] = None,
    target_lufs: float = -14.0,
    target_true_peak_dbtp: float = -1.0,
    bass_mono_crossover_hz: float = 120.0
) -> Dict[str, Any]:
    """
    Applies a broadcast-grade EBU R128 / ITU-R BS.1770-4 mastering chain:
    low-end mono-maker (<120 Hz), integrated loudness normalization to -14 LUFS,
    and 4x oversampled lookahead soft-knee true-peak brickwall limiter.
    """
    try:
        from scripts.mastering_chain_ebu_r128 import master_audio_ebu_r128
        if not input_wav:
            in_file = str(MUSIC_BOUNCES_DIR / "Dark_Cyber_Flamenco_Audio_Preview_16Bars.wav")
        else:
            in_file = input_wav

        res = master_audio_ebu_r128(
            input_wav=in_file,
            output_wav=output_wav,
            target_lufs=target_lufs,
            target_true_peak_dbtp=target_true_peak_dbtp,
            bass_mono_crossover_hz=bass_mono_crossover_hz
        )
        logger.info(f"Mastered audio EBU R128 ({res.get('lufs_before')} → {res.get('lufs_after')} LUFS) → {res.get('output_file')}")
        return res
    except Exception as e:
        logger.error(f"Failed to master audio: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_master_audio_club_c5(
    input_wav: Optional[str] = None,
    output_wav: Optional[str] = None,
    profile_name: str = "club_c5",
    target_lufs: Optional[float] = None,
    target_true_peak_dbtp: Optional[float] = None,
    bit_depth: int = 24,
) -> Dict[str, Any]:
    """
    Applies the C5-REAL 5-stage Reverse-Engineered FL Studio Mastering chain:
    - True-bypass DC removal + zero-phase Linkwitz-Riley LR4 (<120 Hz) mono-maker
    - Program-dependent VCA glue compression
    - Bilinear BS.1770-4 gated integrated loudness & LRA
    - 4x oversampled lookahead True-Peak brickwall limiter + high-pass TPDF dither
    - Rubin acoustic audit (Crest >= 8.5 dB, LPC <120 Hz >= 0.95, SFM < 0.15).
    """
    try:
        from scripts.mastering_reverse_engine_fl import master_audio_reverse_engineered

        in_file = input_wav or str(MUSIC_BOUNCES_DIR / "Dark_Cyber_Flamenco_Audio_Preview_16Bars.wav")
        res = master_audio_reverse_engineered(
            input_wav=in_file,
            output_wav=output_wav,
            profile_name=profile_name,
            custom_target_lufs=target_lufs,
            custom_target_dbtp=target_true_peak_dbtp,
            bit_depth=bit_depth,
        )
        logger.info(
            "Club C5 Master (%s: %s -> %s LUFS, %s dBTP) -> %s",
            profile_name,
            res.get("lufs_before"),
            res.get("lufs_after"),
            res.get("true_peak_dbtp_after"),
            res.get("output_file"),
        )
        return res
    except Exception as e:
        logger.error(f"Failed to run Club C5 mastering: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_morph_spectral_cross_synthesis(
    carrier_wav: Optional[str] = None,
    modulator_wav: Optional[str] = None,
    output_wav: Optional[str] = None,
    morph_factor: float = 0.5,
    formant_preservation: bool = True
) -> Dict[str, Any]:
    """
    Executes continuous non-stationary STFT spectral morphing between two audio streams,
    interpolating between carrier harmonics and modulator formant structures with phase coherence.
    """
    try:
        from scripts.spectral_morphing_cross_synthesizer import morph_spectral_cross_synthesis
        c_file = carrier_wav or str(MUSIC_BOUNCES_DIR / "Dark_Cyber_Flamenco_Audio_Preview_16Bars.wav")
        m_file = modulator_wav or str(MUSIC_BOUNCES_DIR / "Neuroacoustics" / "Neuroacoustic_gamma_40hz_146Hz_Carrier.wav")
        res = morph_spectral_cross_synthesis(
            carrier_wav=c_file,
            modulator_wav=m_file,
            output_wav=output_wav,
            morph_factor=morph_factor,
            formant_preservation=formant_preservation
        )
        logger.info(f"Spectral morph cross-synthesis completed (alpha={res.get('morph_factor')}) → {res.get('output_file')}")
        return res
    except Exception as e:
        logger.error(f"Failed to execute spectral morph: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_decorrelate_spatial_ambisonics(
    input_wav: Optional[str] = None,
    output_wav: Optional[str] = None,
    diffuse_amount: float = 0.40,
    cascaded_stages: int = 2
) -> Dict[str, Any]:
    """
    Applies multi-channel orthogonal Schroeder all-pass delay lattice decorrelation to an Ambisonics
    or stereo audio stream for heightened spatial envelopment (LEV/ASW) with zero comb filtering.
    """
    try:
        from scripts.ambisonics_diffuse_decorrelator import decorrelate_spatial_ambisonics
        in_file = input_wav or str(MUSIC_BOUNCES_DIR / "Ambisonics" / "Dark_Cyber_Flamenco_Audio_Preview_16Bars_Ambisonics_BFormat_ACN.wav")
        res = decorrelate_spatial_ambisonics(
            input_wav=in_file,
            output_wav=output_wav,
            diffuse_amount=diffuse_amount,
            cascaded_stages=cascaded_stages
        )
        logger.info(f"Spatial Ambisonics decorrelation completed (diffuse={res.get('diffuse_amount')}) → {res.get('output_file')}")
        return res
    except Exception as e:
        logger.error(f"Failed to decorrelate spatial audio: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_humanize_groove_causal(
    input_fsc: Optional[str] = None,
    output_fsc: Optional[str] = None,
    style: str = "bulerias_flamenco",
    groove_depth: float = 0.65,
    drift_amount: float = 0.40,
    random_seed: int = 42
) -> Dict[str, Any]:
    """
    Humanizes score note events using 12-beat Bulerías compás metric micro-timing and Voss-Clarke 1/f
    fractal pink noise metabolic drift for organic groove feel.
    """
    try:
        from scripts.causal_groove_humanizer import humanize_groove_causal
        res = humanize_groove_causal(
            input_fsc=input_fsc,
            output_fsc=output_fsc,
            style=style,
            groove_depth=groove_depth,
            drift_amount=drift_amount,
            random_seed=random_seed
        )
        logger.info(f"Groove humanization applied ({res.get('style')}, {res.get('total_notes_humanized')} notes) → {res.get('output_file')}")
        return res
    except Exception as e:
        logger.error(f"Failed to humanize groove: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_calibrate_spectral_match_eq(
    input_wav: Optional[str] = None,
    reference_wav: Optional[str] = None,
    output_wav: Optional[str] = None,
    target_curve: str = "pink_noise_1overf",
    max_boost_cut_db: float = 5.0
) -> Dict[str, Any]:
    """
    Calibrates mix audio against a target spectral profile (1/f Pink Noise or reference track)
    using Long-Term Average Spectrum (LTAS) analysis and minimum-phase FIR filtering.
    """
    try:
        from scripts.spectral_match_eq_calibrator import calibrate_spectral_match_eq
        in_file = input_wav or str(MUSIC_BOUNCES_DIR / "Dark_Cyber_Flamenco_Audio_Preview_16Bars.wav")
        res = calibrate_spectral_match_eq(
            input_wav=in_file,
            reference_wav=reference_wav,
            output_wav=output_wav,
            target_curve=target_curve,
            max_boost_cut_db=max_boost_cut_db
        )
        logger.info(f"Spectral match EQ calibration completed ({res.get('target_curve')}, Error {res.get('spectral_error_before_db')}→{res.get('spectral_error_after_db')} dB) → {res.get('output_file')}")
        return res
    except Exception as e:
        logger.error(f"Failed to calibrate spectral match EQ: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_synthesize_waveguide_flute(
    pitch_midi: int = 62,
    duration_sec: float = 2.5,
    breath_pressure: float = 0.85,
    vibrato_rate_hz: float = 5.2,
    vibrato_depth_cents: float = 25.0,
    output_wav: Optional[str] = None
) -> Dict[str, Any]:
    """
    Synthesizes an acoustic instrument stem using Julius O. Smith digital waveguide physical modeling
    with Thiran all-pass fractional delay lines and non-linear cubic jet scattering.
    """
    try:
        from scripts.digital_waveguide_physical_modeler import synthesize_waveguide_flute
        res = synthesize_waveguide_flute(
            pitch_midi=pitch_midi,
            duration_sec=duration_sec,
            breath_pressure=breath_pressure,
            vibrato_rate_hz=vibrato_rate_hz,
            vibrato_depth_cents=vibrato_depth_cents,
            output_wav=output_wav
        )
        logger.info(f"Waveguide physical flute synthesized (MIDI {res.get('pitch_midi')}, {res.get('base_freq_hz')} Hz) → {res.get('output_file')}")
        return res
    except Exception as e:
        logger.error(f"Failed to synthesize waveguide flute: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_demix_multitrack_nmf_blind(
    input_wav: Optional[str] = None,
    output_dir: Optional[str] = None,
    num_components: int = 6,
    nmf_iterations: int = 25
) -> Dict[str, Any]:
    """
    Decomposes a full audio mix into 4 discrete perceptual production stems (Drums, Bass, Tonal Harmonics, Air)
    via Non-Negative Matrix Factorization (NMF) and generalized soft Wiener ratio masking.
    """
    try:
        from scripts.nmf_blind_stem_demixer import demix_multitrack_nmf_blind
        in_file = input_wav or str(MUSIC_BOUNCES_DIR / "Dark_Cyber_Flamenco_Audio_Preview_16Bars.wav")
        res = demix_multitrack_nmf_blind(
            input_wav=in_file,
            output_dir=output_dir,
            num_components=num_components,
            nmf_iterations=nmf_iterations
        )
        logger.info(f"Blind NMF stem demixing completed ({len(res.get('separated_stems', {}))} stems) → {res.get('output_directory')}")
        return res
    except Exception as e:
        logger.error(f"Failed to execute NMF blind demixing: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_optimize_tonnetz_voice_leading(
    base_progression: Optional[List[str]] = None,
    target_mode: str = "phrygian_dominant",
    transformation_cycle: str = "PLR_hexatonic",
    bars: int = 4,
    output_fsc: Optional[str] = None
) -> Dict[str, Any]:
    """
    Generates and optimizes a harmonic progression on the Neo-Riemannian Tonnetz torus (P, L, R, S, N, H operators)
    with minimum-distance parsimonious voice-leading, exporting a native binary .fsc score.
    """
    try:
        from scripts.tonnetz_neo_riemannian_optimizer import optimize_neo_riemannian_progression
        res = optimize_neo_riemannian_progression(
            base_progression=base_progression,
            target_mode=target_mode,
            transformation_cycle=transformation_cycle,
            bars=bars,
            output_fsc=output_fsc
        )
        logger.info(f"Tonnetz voice-leading optimized ({res.get('target_mode')}, {res.get('total_chords')} chords, Cost={res.get('parsimonious_voice_leading_cost')}) → {res.get('output_file')}")
        return res
    except Exception as e:
        logger.error(f"Failed to optimize Tonnetz voice leading: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_saturate_audio_wdf_analog(
    input_wav: Optional[str] = None,
    output_wav: Optional[str] = None,
    drive_db: float = 6.0,
    tube_bias: float = 0.20,
    tone_bass: float = 0.55,
    tone_mid: float = 0.45,
    tone_treble: float = 0.60,
    mix_wet: float = 0.65
) -> Dict[str, Any]:
    """
    Applies Alfred Fettweis Wave Digital Filter (WDF) analog tube/diode saturation with 4x anti-aliasing
    oversampling and passive 3-band RC tone stack modeling.
    """
    try:
        from scripts.wave_digital_filter_analog_saturator import saturate_audio_wdf_analog
        in_file = input_wav or str(MUSIC_BOUNCES_DIR / "Dark_Cyber_Flamenco_Audio_Preview_16Bars.wav")
        res = saturate_audio_wdf_analog(
            input_wav=in_file,
            output_wav=output_wav,
            drive_db=drive_db,
            tube_bias=tube_bias,
            tone_bass=tone_bass,
            tone_mid=tone_mid,
            tone_treble=tone_treble,
            mix_wet=mix_wet
        )
        logger.info(f"WDF analog saturation applied (+{res.get('drive_db')} dB, bias={res.get('tube_bias')}) → {res.get('output_file')}")
        return res
    except Exception as e:
        logger.error(f"Failed to apply WDF analog saturation: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_synthesize_spectral_freeze_drone(
    input_wav: Optional[str] = None,
    freeze_time_sec: float = 2.5,
    output_duration_sec: float = 6.0,
    output_wav: Optional[str] = None,
    shimmer_depth: float = 0.35,
    phase_diffusion: float = 0.20
) -> Dict[str, Any]:
    """
    Captures an instantaneous spectral frame from an audio mix and re-synthesizes an evolving,
    organic ambient drone pad with stochastic phase diffusion and shimmer modulation.
    """
    try:
        from scripts.spectral_freeze_drone_synthesizer import synthesize_spectral_freeze_drone
        in_file = input_wav or str(MUSIC_BOUNCES_DIR / "Dark_Cyber_Flamenco_Audio_Preview_16Bars.wav")
        res = synthesize_spectral_freeze_drone(
            input_wav=in_file,
            freeze_time_sec=freeze_time_sec,
            output_duration_sec=output_duration_sec,
            output_wav=output_wav,
            shimmer_depth=shimmer_depth,
            phase_diffusion=phase_diffusion
        )
        logger.info(f"Spectral freeze drone synthesized ({res.get('output_duration_sec')}s) → {res.get('output_file')}")
        return res
    except Exception as e:
        logger.error(f"Failed to synthesize spectral freeze drone: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_shape_multiband_transients(
    input_wav: Optional[str] = None,
    output_wav: Optional[str] = None,
    low_transient_db: float = 0.0,
    low_sustain_db: float = 2.0,
    mid_transient_db: float = 1.5,
    mid_sustain_db: float = 0.0,
    high_transient_db: float = 3.0,
    high_sustain_db: float = -1.0
) -> Dict[str, Any]:
    """
    Applies surgical 3-band Linkwitz-Riley (LR4) transient vs. sustain envelope shaping
    for independent dynamic punch, sub-bass weight, and high-frequency presence.
    """
    try:
        from scripts.multiband_transient_shaper import shape_multiband_transients
        in_file = input_wav or str(MUSIC_BOUNCES_DIR / "Dark_Cyber_Flamenco_Audio_Preview_16Bars.wav")
        res = shape_multiband_transients(
            input_wav=in_file,
            output_wav=output_wav,
            low_transient_db=low_transient_db,
            low_sustain_db=low_sustain_db,
            mid_transient_db=mid_transient_db,
            mid_sustain_db=mid_sustain_db,
            high_transient_db=high_transient_db,
            high_sustain_db=high_sustain_db
        )
        logger.info(f"Multiband transient shaping completed → {res.get('output_file')}")
        return res
    except Exception as e:
        logger.error(f"Failed to shape multiband transients: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_compile_multitrack_stems_flp(
    stems_dir: Optional[str] = None,
    project_title: str = "Dark Cyber Flamenco Multitrack Session",
    bpm: float = 112.0,
    output_flp: Optional[str] = None
) -> Dict[str, Any]:
    """
    Compiles an autopoietic native binary FL Studio Project (.flp) directly linking WAV stems
    into audio clip sampler channels with discrete mixer track routing (1..N) and timeline trigger notes.
    """
    try:
        from scripts.flp_multitrack_stem_compiler import compile_multitrack_stems_flp
        res = compile_multitrack_stems_flp(
            stems_dir=stems_dir,
            project_title=project_title,
            bpm=bpm,
            output_flp=output_flp
        )
        logger.info(f"Multitrack stems FLP compiled ({res.get('total_stem_channels')} channels) → {res.get('flp_file')}")
        return res
    except Exception as e:
        logger.error(f"Failed to compile multitrack stems FLP: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_simulate_binaural_room_acoustics(
    input_wav: Optional[str] = None,
    room_dims: Tuple[float, float, float] = (8.0, 6.0, 3.5),
    source_pos: Tuple[float, float, float] = (2.0, 2.5, 1.5),
    listener_pos: Tuple[float, float, float] = (4.5, 3.5, 1.7),
    reflection_order: int = 3,
    wall_reflectivity: float = 0.82,
    wet_mix: float = 0.35,
    output_wav: Optional[str] = None
) -> Dict[str, Any]:
    """
    Simulates physical 3D binaural room acoustics via Allen & Berkley Image-Source Method (ISM)
    and convolves dry audio with the synthesized stereo Binaural Room Impulse Response (BRIR).
    """
    try:
        from scripts.image_source_binaural_room_simulator import simulate_binaural_room_acoustics
        in_file = input_wav or str(MUSIC_BOUNCES_DIR / "Dark_Cyber_Flamenco_Audio_Preview_16Bars.wav")
        res = simulate_binaural_room_acoustics(
            input_wav=in_file,
            room_dims=room_dims,
            source_pos=source_pos,
            listener_pos=listener_pos,
            reflection_order=reflection_order,
            wall_reflectivity=wall_reflectivity,
            wet_mix=wet_mix,
            output_wav=output_wav
        )
        logger.info(f"ISM Binaural room acoustics simulated ({res.get('total_virtual_image_sources')} rays) → {res.get('output_file')}")
        return res
    except Exception as e:
        logger.error(f"Failed to simulate binaural room acoustics: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_synthesize_shepard_risset_glissando(
    duration_sec: float = 8.0,
    glissando_rate_oct_per_sec: float = 0.25,
    direction: str = "ascending",
    barberpole_spin_hz: float = 0.35,
    output_wav: Optional[str] = None
) -> Dict[str, Any]:
    """
    Synthesizes the continuous psychoacoustic auditory illusion of infinite ascending or descending pitch
    (Jean-Claude Risset glissando) coupled with 3D barberpole binaural spatial rotation.
    Exports 16-bit 44.1kHz stereo audio to ~/Music/FL Studio Bounces/Shepard_Risset/.
    """
    try:
        from scripts.shepard_risset_glissando_synthesizer import synthesize_shepard_risset_glissando
        res = synthesize_shepard_risset_glissando(
            duration_sec=duration_sec,
            glissando_rate_oct_per_sec=glissando_rate_oct_per_sec,
            direction=direction,
            barberpole_spin_hz=barberpole_spin_hz,
            output_wav=output_wav
        )
        logger.info(f"Shepard-Risset glissando synthesized ({res.get('direction')}, {res.get('duration_sec')}s) → {res.get('output_file')}")
        return res
    except Exception as e:
        logger.error(f"Failed to synthesize Shepard-Risset glissando: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_extract_harmonic_perceptual_features(
    input_wav: Optional[str] = None,
    top_candidates: int = 3,
    output_json: Optional[str] = None
) -> Dict[str, Any]:
    """
    Performs psychoacoustic Music Information Retrieval (MIR) feature extraction:
    computes 12-D CQT Chroma profile, determines tonal key center via Krumhansl-Schmuckler (K-S)
    24-key correlation, estimates pulse tempo (BPM) via spectral flux autocorrelation, and extracts
    spectral timbre descriptors (centroid, 85% rolloff, Wiener flatness).
    Exports telemetry to ~/Music/FL Studio Bounces/MIR_Analysis/.
    """
    try:
        from scripts.psychoacoustic_mir_extractor import extract_harmonic_perceptual_features
        res = extract_harmonic_perceptual_features(
            input_wav=input_wav,
            top_candidates=top_candidates,
            output_json=output_json
        )
        logger.info(f"MIR features extracted (Key={res.get('detected_key')}, BPM={res.get('estimated_bpm')}) → {res.get('report_file')}")
        return res
    except Exception as e:
        logger.error(f"Failed to extract MIR features: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_synthesize_formant_vocal_tract(
    vowel: str = "A",
    duration_sec: float = 3.0,
    pitch_midi: float = 57.0,
    vibrato_rate_hz: float = 5.5,
    vibrato_depth_semitones: float = 0.5,
    aspiration_noise_ratio: float = 0.04,
    output_wav: Optional[str] = None
) -> Dict[str, Any]:
    """
    Acoustic vocal tract physical modeler based on Chiba-Kajiyama acoustic measurements:
    generates Liljencrants-Fant (LF) glottal velocity pulse flow derivative with organic pitch jitter,
    filters through a 4-formant resonator filter bank for vowels (A, E, I, O, U), applies mouth lip
    radiation impedance differentiation, and Haas binaural stereo widening.
    Exports to ~/Music/FL Studio Bounces/Vocal_Tract/.
    """
    try:
        from scripts.vocal_tract_physical_modeler import synthesize_formant_vocal_tract
        res = synthesize_formant_vocal_tract(
            vowel=vowel,
            duration_sec=duration_sec,
            pitch_midi=pitch_midi,
            vibrato_rate_hz=vibrato_rate_hz,
            vibrato_depth_semitones=vibrato_depth_semitones,
            aspiration_noise_ratio=aspiration_noise_ratio,
            output_wav=output_wav
        )
        logger.info(f"Vocal tract formants synthesized (Vowel {res.get('vowel')}, MIDI {res.get('pitch_midi')}) → {res.get('output_file')}")
        return res
    except Exception as e:
        logger.error(f"Failed to synthesize vocal tract formants: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_compose_algorithmic_modal_counterpoint(
    cantus_firmus_mode: str = "dorian",
    bars: int = 12,
    counterpoint_position: str = "above",
    output_fsc: Optional[str] = None,
    output_midi: Optional[str] = None
) -> Dict[str, Any]:
    """
    Composes strict First-Species modal counterpoint based on Johann Joseph Fux's *Gradus ad Parnassum* (1725).
    Generates a Gregorian Cantus Firmus in church modes (Dorian, Phrygian, Lydian, Mixolydian, Aeolian, Ionian),
    solves for valid 1:1 counterpoint (no parallel 5ths/8ths, no direct 5ths/8ths, clausula vera cadence),
    and compiles dual-voice native FL Studio Piano Roll Score (.fsc v3.0.0) and standard MIDI (.mid).
    Exports to ~/Music/FL Studio Bounces/Scores/.
    """
    try:
        from scripts.fuxian_modal_counterpoint_builder import compose_algorithmic_modal_counterpoint
        res = compose_algorithmic_modal_counterpoint(
            cantus_firmus_mode=cantus_firmus_mode,
            bars=bars,
            counterpoint_position=counterpoint_position,
            output_fsc=output_fsc,
            output_midi=output_midi
        )
        logger.info(f"Fuxian modal counterpoint composed ({res.get('mode')}, {res.get('total_bars')} bars) → {res.get('fsc_score_file')}")
        return res
    except Exception as e:
        logger.error(f"Failed to compose modal counterpoint: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_apply_psychoacoustic_noise_shaping_dither(
    input_wav: Optional[str] = None,
    target_bit_depth: int = 16,
    noise_shaping: bool = True,
    stochastic_resonance_boost: float = 0.0,
    max_duration_sec: float = 4.0,
    output_wav: Optional[str] = None
) -> Dict[str, Any]:
    """
    Applies Lipshitz-Vanderkooy psychoacoustically noise-shaped TPDF dithering and stochastic resonance:
    implements a 5th-order psychoacoustic F-weighting noise shaping filter shifting quantization noise
    into high frequencies (>14 kHz), lowering perceived noise floor by ~15 dB for word-length reduction
    (16-bit Master, 12-bit Vintage, 8-bit Lo-Fi).
    Exports to ~/Music/FL Studio Bounces/Dither_NoiseShaping/.
    """
    try:
        from scripts.stochastic_resonance_dither_engine import apply_psychoacoustic_noise_shaping_dither
        res = apply_psychoacoustic_noise_shaping_dither(
            input_wav=input_wav,
            target_bit_depth=target_bit_depth,
            noise_shaping=noise_shaping,
            stochastic_resonance_boost=stochastic_resonance_boost,
            max_duration_sec=max_duration_sec,
            output_wav=output_wav
        )
        logger.info(f"Psychoacoustic dither applied ({res.get('target_bit_depth')}bit, Shaped={res.get('noise_shaping_enabled')}) → {res.get('output_file')}")
        return res
    except Exception as e:
        logger.error(f"Failed to apply psychoacoustic dither: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_synthesize_modal_plate_resonator(
    material: str = "bronze",
    length_m: float = 0.75,
    width_m: float = 0.55,
    thickness_mm: float = 1.8,
    strike_pos: Tuple[float, float] = (0.42, 0.38),
    strike_force: float = 0.85,
    duration_sec: float = 3.5,
    max_modes: int = 48,
    output_wav: Optional[str] = None
) -> Dict[str, Any]:
    """
    Physical modeler of 2D Kirchhoff-Love vibrating plates, gongs, and cajón soundboards:
    calculates Chladni modal eigenfrequencies, bending stiffness, frequency-dependent damping,
    and spatial stereo pickup points with non-linear strike impulse.
    Exports to ~/Music/FL Studio Bounces/Modal_Plates/.
    """
    try:
        from scripts.modal_plate_resonator_synthesizer import synthesize_modal_plate_resonator
        res = synthesize_modal_plate_resonator(
            material=material,
            length_m=length_m,
            width_m=width_m,
            thickness_mm=thickness_mm,
            strike_pos=strike_pos,
            strike_force=strike_force,
            duration_sec=duration_sec,
            max_modes=max_modes,
            output_wav=output_wav
        )
        logger.info(f"Modal plate synthesized ({res.get('material')}, {res.get('total_modes_synthesized')} modes) → {res.get('output_file')}")
        return res
    except Exception as e:
        logger.error(f"Failed to synthesize modal plate: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_deconvolve_homomorphic_cepstrum(
    input_wav: Optional[str] = None,
    resonance_source_wav: Optional[str] = None,
    quefrency_cutoff_ms: float = 2.8,
    formant_emphasis_db: float = 6.0,
    max_duration_sec: float = 4.0,
    output_wav: Optional[str] = None
) -> Dict[str, Any]:
    """
    Oppenheim homomorphic cepstral deconvolution and acoustic body resonance transfer:
    deconvolves source excitation from vocal/instrument spectral envelope in the quefrency domain,
    permitting acoustic body resonance transplantation (e.g. Flamenco guitar body on synthetic bass).
    Exports to ~/Music/FL Studio Bounces/Cepstral_Deconvolved/.
    """
    try:
        from scripts.homomorphic_cepstral_deconvolver import deconvolve_homomorphic_cepstrum
        res = deconvolve_homomorphic_cepstrum(
            input_wav=input_wav,
            resonance_source_wav=resonance_source_wav,
            quefrency_cutoff_ms=quefrency_cutoff_ms,
            formant_emphasis_db=formant_emphasis_db,
            max_duration_sec=max_duration_sec,
            output_wav=output_wav
        )
        logger.info(f"Cepstral deconvolution completed (Cutoff {res.get('quefrency_cutoff_ms')}ms) → {res.get('output_file')}")
        return res
    except Exception as e:
        logger.error(f"Failed to deconvolve cepstrum: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_align_multitrack_stems_phase(
    reference_wav: Optional[str] = None,
    secondary_wav: Optional[str] = None,
    max_search_ms: float = 15.0,
    allow_polarity_invert: bool = True,
    max_duration_sec: float = 4.0,
    output_wav: Optional[str] = None
) -> Dict[str, Any]:
    """
    Measures and remediates destructive acoustic comb-filtering and phase cancellation between layered stems:
    computes cross-correlation with sub-sample parabolic peak interpolation, detects polarity inversion,
    and applies fractional delay windowed sinc FIR filtering for maximum coherent summation energy.
    Exports to ~/Music/FL Studio Bounces/Phase_Aligned/.
    """
    try:
        from scripts.multitrack_phase_aligner import align_multitrack_stems_phase
        res = align_multitrack_stems_phase(
            reference_wav=reference_wav,
            secondary_wav=secondary_wav,
            max_search_ms=max_search_ms,
            allow_polarity_invert=allow_polarity_invert,
            max_duration_sec=max_duration_sec,
            output_wav=output_wav
        )
        logger.info(f"Phase alignment completed (Shift {res.get('delay_offset_ms')}ms, EnergyGain {res.get('coherent_energy_gain_db')}dB) → {res.get('output_sum_mix_file')}")
        return res
    except Exception as e:
        logger.error(f"Failed to align multitrack stems phase: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_encode_higher_order_ambisonics_hoa3(
    input_wav: Optional[str] = None,
    azimuth_deg: float = 45.0,
    elevation_deg: float = 15.0,
    binaural_decode: bool = True,
    max_duration_sec: float = 4.0,
    output_wav: Optional[str] = None
) -> Dict[str, Any]:
    """
    Encodes audio into 3rd-Order Higher-Order Ambisonics (HOA3, 16 channels, ACN-SN3D)
    and renders 3D binaural stereo via a 12-point spherical virtual loudspeaker array
    with Woodworth interaural time difference (ITD) and head-shadow ILD filters.
    Exports to ~/Music/FL Studio Bounces/Ambisonics_HOA3/.
    """
    try:
        from scripts.higher_order_ambisonics_hoa3_spatializer import encode_higher_order_ambisonics_hoa3
        res = encode_higher_order_ambisonics_hoa3(
            input_wav=input_wav,
            azimuth_deg=azimuth_deg,
            elevation_deg=elevation_deg,
            binaural_decode=binaural_decode,
            max_duration_sec=max_duration_sec,
            output_wav=output_wav
        )
        logger.info(f"HOA3 spatialization completed ({res.get('total_spherical_harmonic_channels')} channels, Az {res.get('azimuth_deg')}°) → {res.get('output_file')}")
        return res
    except Exception as e:
        logger.error(f"Failed to encode HOA3: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_synthesize_chaotic_attractor_oscillator(
    attractor_type: str = "duffing",
    base_frequency_hz: float = 110.0,
    chaos_parameter: float = 0.40,
    duration_sec: float = 3.5,
    stereo_spread: float = 0.50,
    output_wav: Optional[str] = None
) -> Dict[str, Any]:
    """
    Synthesizes non-linear deterministic chaos via Runge-Kutta 4th-order (RK4) numerical integration:
    supports Duffing double-well oscillator (period-doubling bifurcations), Van der Pol limit-cycle
    relaxation oscillator (organic tube heartbeat), and 3D Lorenz strange attractor.
    Exports to ~/Music/FL Studio Bounces/Chaotic_Attractors/.
    """
    try:
        from scripts.chaotic_attractor_synthesizer import synthesize_chaotic_attractor_oscillator
        res = synthesize_chaotic_attractor_oscillator(
            attractor_type=attractor_type,
            base_frequency_hz=base_frequency_hz,
            chaos_parameter=chaos_parameter,
            duration_sec=duration_sec,
            stereo_spread=stereo_spread,
            output_wav=output_wav
        )
        logger.info(f"Chaotic attractor synthesized ({res.get('attractor_type')}, {res.get('base_frequency_hz')}Hz) → {res.get('output_file')}")
        return res
    except Exception as e:
        logger.error(f"Failed to synthesize chaotic attractor: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_saturate_volterra_kernel_analog(
    input_wav: Optional[str] = None,
    drive_db: float = 4.5,
    transformer_iron: float = 0.60,
    triode_warmth: float = 0.40,
    tape_saturation: float = 0.50,
    mix_wet: float = 1.0,
    max_duration_sec: float = 4.0,
    output_wav: Optional[str] = None
) -> Dict[str, Any]:
    """
    Non-linear dynamic Volterra series saturator modeling analog hardware memory:
    decomposes audio through multi-order Volterra kernels capturing transformer low-end core impedance (h1),
    asymmetrical triode valve dynamic memory (h2), and magnetic tape hysteresis saturation (h3).
    Exports to ~/Music/FL Studio Bounces/Volterra_Analog/.
    """
    try:
        from scripts.volterra_kernel_analog_saturator import saturate_volterra_kernel_analog
        res = saturate_volterra_kernel_analog(
            input_wav=input_wav,
            drive_db=drive_db,
            transformer_iron=transformer_iron,
            triode_warmth=triode_warmth,
            tape_saturation=tape_saturation,
            mix_wet=mix_wet,
            max_duration_sec=max_duration_sec,
            output_wav=output_wav
        )
        logger.info(f"Volterra saturation applied (+{res.get('drive_db')}dB, KernelLen {res.get('volterra_kernel_length')}) → {res.get('output_file')}")
        return res
    except Exception as e:
        logger.error(f"Failed to apply Volterra saturation: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_denoise_wavelet_packet_transform(
    input_wav: Optional[str] = None,
    threshold_multiplier: float = 1.25,
    levels: int = 4,
    soft_threshold: bool = True,
    max_duration_sec: float = 4.0,
    output_wav: Optional[str] = None
) -> Dict[str, Any]:
    """
    Multi-scale discrete wavelet transform (DWT) audio denoiser & transient separator:
    decomposes signals through Daubechies 4 (db4) quadrature mirror filter banks and applies
    Donoho-Johnstone adaptive universal thresholding (VisuShrink / Garrote) to purge background noise
    and tape hiss while preserving pristine musical transients with zero phase distortion.
    Exports to ~/Music/FL Studio Bounces/Wavelet_Denoised/.
    """
    try:
        from scripts.wavelet_packet_denoiser import denoise_wavelet_packet_transform
        res = denoise_wavelet_packet_transform(
            input_wav=input_wav,
            threshold_multiplier=threshold_multiplier,
            levels=levels,
            soft_threshold=soft_threshold,
            max_duration_sec=max_duration_sec,
            output_wav=output_wav
        )
        logger.info(f"Wavelet denoising completed ({res.get('wavelet_family')}, Levels {res.get('decomposition_levels')}, Denoise {res.get('estimated_noise_reduction_db')}dB) → {res.get('output_file')}")
        return res
    except Exception as e:
        logger.error(f"Failed to denoise via wavelet: {e}")
        return {"status": "ERROR", "error": str(e)}


# ═══════════════════════════════════════════════════════════════
# 12. AUTOMATED SELF-TEST & ATTESTATION
# ═══════════════════════════════════════════════════════════════


def _preview_wav() -> Path:
    return MUSIC_BOUNCES_DIR / "Dark_Cyber_Flamenco_Audio_Preview_16Bars.wav"


def _probe_cockpit_server():
    res = fl_start_cockpit_server(8844)
    time.sleep(0.2)
    fl_stop_cockpit_server()
    return res


def _probe_causal_dag():
    from scripts.c5_causal_mixer_dag import CausalMixerDAG
    return CausalMixerDAG().commit_transaction([{"track": 1, "volume": 0.50}], execute_midi=False)


def _probe_shm_ring():
    from scripts.c5_shm_telemetry_ring import C5SharedMemoryRing
    ring = C5SharedMemoryRing(create_if_missing=True)
    ring.write_frame(is_playing=1, bpm=112.0, song_pos=0.0, active_window="mixer")
    frame = ring.read_frame()
    if frame.get("bpm") not in (112.0, 112):
        return {"status": "FAIL", "error": f"SHM round-trip mismatch: {frame}"}
    return frame


def _probe_kernel_watchdog():
    if sys.platform != "darwin":
        return tag(Status.UNSUPPORTED, "Mach process inspection is macOS-only")
    from scripts.c5_fl_watchdog_guard import inspect_fl_process_kernel
    return inspect_fl_process_kernel()


def _probe_daw_query():
    if sys.platform != "darwin":
        return tag(Status.UNSUPPORTED, "AppleScript window query is macOS-only")
    return fl_query_daw_window_state()


def _probe_telemetry():
    status, _data, reason = get_bridge().read_telemetry()
    return tag(status, reason)


SELF_TEST_PROBES = [
    ("binary_inspector", lambda: fl_inspect_binary_header(str(SAMPLES_DIR / "orbital_kick.wav"))),
    ("dissonance_calculator", lambda: fl_calculate_sensory_dissonance(440.0, 466.16)),
    ("bounces_catalog", lambda: fl_catalog_music_bounces()),
    ("daw_query", _probe_daw_query),
    ("headless_audio_dsp", lambda: fl_render_headless_audio_preview()),
    ("spectral_auditor", lambda: fl_analyze_audio_spectrum(str(_preview_wav()))),
    ("web_audio_hud", lambda: fl_export_web_audio_hud()),
    ("fsc_score_builder", lambda: fl_generate_fsc_score()),
    ("transient_slicer", lambda: fl_slice_audio_transients(input_wav=str(_preview_wav()))),
    ("midi_cc_automation", lambda: fl_generate_midi_cc_automation()),
    ("sytrus_harmor_presets", lambda: fl_generate_sytrus_microtonal_preset()),
    ("multitrack_stems_pack", lambda: fl_render_multitrack_stems_pack()),  # feeds transcriber + carver
    ("cockpit_server_lifecycle", _probe_cockpit_server),
    ("causal_mixer_dag", _probe_causal_dag),
    ("posix_shm_ring", _probe_shm_ring),
    ("kernel_watchdog", _probe_kernel_watchdog),
    ("audio_transcriber", lambda: fl_transcribe_audio_to_score(str(MUSIC_BOUNCES_DIR / "Stems" / "Dark_Cyber_Flamenco_Stems_16Bars" / "03_Rolling_Cyber_Bass.wav"))),
    ("breakbeat_rearranger", lambda: fl_rearrange_slices_generative(style='bulerias_cyber_drill', bars=2)),
    ("tui_dashboard", lambda: fl_render_tui_cockpit()),
    ("microtonal_retuning", lambda: fl_calculate_microtonal_retuning('just_intonation_5limit')),
    ("flp_project_compiler", lambda: fl_compile_flp_project()),
    ("psychoacoustic_carver", lambda: fl_carve_psychoacoustic_masking()),
    ("neuroacoustic_entrainment", lambda: fl_synthesize_neuroacoustic_entrainment(wave_type='gamma_40hz', duration_sec=2.0)),
    ("ambisonics_bformat_encoder", lambda: fl_encode_ambisonics_bformat(azimuth_deg=45.0, elevation_deg=15.0)),
    ("binaural_3d_spatializer", lambda: fl_spatialize_binaural_3d(azimuth_deg=30.0, elevation_deg=10.0)),
    ("hpss_demixer", lambda: fl_separate_harmonic_percussive()),
    ("playlist_song_arranger", lambda: fl_compile_playlist_arrangement()),
    ("gain_staging_verifier", lambda: fl_verify_mixer_gain_staging()),
    ("granular_cloud_synthesizer", lambda: fl_synthesize_granular_cloud(output_duration_sec=2.0)),
    ("convolution_reverb", lambda: fl_convolve_acoustic_space(room_profile='alhambra_flamenco_cave', wet_mix=0.25)),
    ("mastering_chain_ebu_r128", lambda: fl_master_audio_ebu_r128()),
    ("spectral_morph_vocoder", lambda: fl_morph_spectral_cross_synthesis(morph_factor=0.5)),
    ("spatial_ambisonics_decorrelator", lambda: fl_decorrelate_spatial_ambisonics(diffuse_amount=0.35)),
    ("causal_groove_humanizer", lambda: fl_humanize_groove_causal(style='bulerias_flamenco', groove_depth=0.5)),
    ("spectral_match_eq", lambda: fl_calibrate_spectral_match_eq(target_curve='pink_noise_1overf')),
    ("waveguide_flute", lambda: fl_synthesize_waveguide_flute(pitch_midi=62, duration_sec=1.0)),
    ("nmf_blind_demixer", lambda: fl_demix_multitrack_nmf_blind(num_components=4, nmf_iterations=10)),
    ("tonnetz_voice_leading", lambda: fl_optimize_tonnetz_voice_leading(bars=2)),
    ("wdf_analog_saturator", lambda: fl_saturate_audio_wdf_analog(drive_db=6.0, tube_bias=0.2)),
    ("spectral_freeze_drone", lambda: fl_synthesize_spectral_freeze_drone(freeze_time_sec=1.5, output_duration_sec=2.0)),
    ("multiband_transient_shaper", lambda: fl_shape_multiband_transients(high_transient_db=2.0, low_sustain_db=1.0)),
    ("flp_multitrack_stem_compiler", lambda: fl_compile_multitrack_stems_flp()),
    ("ism_brir_simulator", lambda: fl_simulate_binaural_room_acoustics(reflection_order=1)),
    ("shepard_risset_glissando", lambda: fl_synthesize_shepard_risset_glissando(duration_sec=2.0)),
    ("psychoacoustic_mir", lambda: fl_extract_harmonic_perceptual_features()),
    ("vocal_tract_modeler", lambda: fl_synthesize_formant_vocal_tract(vowel='A', duration_sec=1.0)),
    ("fuxian_modal_counterpoint", lambda: fl_compose_algorithmic_modal_counterpoint(cantus_firmus_mode='dorian', bars=12)),
    ("noise_shaped_dither", lambda: fl_apply_psychoacoustic_noise_shaping_dither(target_bit_depth=16, noise_shaping=True, max_duration_sec=2.0)),
    ("modal_plate_resonator", lambda: fl_synthesize_modal_plate_resonator(material='bronze', duration_sec=1.5, max_modes=32)),
    ("homomorphic_cepstrum", lambda: fl_deconvolve_homomorphic_cepstrum(quefrency_cutoff_ms=2.8, max_duration_sec=2.0)),
    ("multitrack_phase_aligner", lambda: fl_align_multitrack_stems_phase(max_duration_sec=2.0)),
    ("higher_order_ambisonics_hoa3", lambda: fl_encode_higher_order_ambisonics_hoa3(azimuth_deg=45.0, elevation_deg=15.0, max_duration_sec=2.0)),
    ("chaotic_attractor_oscillator", lambda: fl_synthesize_chaotic_attractor_oscillator(attractor_type='duffing', duration_sec=1.5)),
    ("volterra_analog_saturator", lambda: fl_saturate_volterra_kernel_analog(drive_db=4.0, max_duration_sec=2.0)),
    ("wavelet_packet_denoiser", lambda: fl_denoise_wavelet_packet_transform(levels=3, max_duration_sec=2.0)),
]

MANDATORY_SUBSYSTEMS = ("midi_port", "fl_bridge_handshake", "live_telemetry")


def _run_probe(fn) -> Dict[str, Any]:
    t0 = time.perf_counter()
    started = time.time() - 1.0  # 1 s slack for coarse filesystem mtimes
    try:
        res = fn()
    except Exception as e:
        return {"status": Status.FAIL.value, "detail": f"{type(e).__name__}: {e}",
                "elapsed_ms": round((time.perf_counter() - t0) * 1000, 1)}
    status, detail = classify_result(res)
    entry: Dict[str, Any] = {"status": status.value, "detail": detail}
    if status is Status.PASS_VERIFIED:
        art_status, evidence = verify_artifacts(res, since=started)
        if evidence:
            entry["artifacts"] = evidence
        if art_status is not Status.PASS_VERIFIED:
            entry["status"] = art_status.value
            entry["detail"] = "artifact evidence failed: " + "; ".join(
                f"{Path(e['file']).name}: {e.get('reason')}" for e in evidence
                if e.get("role") != "input" and e.get("status") != "PASS_VERIFIED")
    entry["elapsed_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    return entry


@mcp.tool()
def fl_run_self_test() -> Dict[str, Any]:
    """
    System self-test with canonical evidence states per subsystem
    (PASS_VERIFIED / FAIL / BLOCKED / UNSUPPORTED / SIMULATED / NOT_TESTED).
    A probe passes only with evidence: no exception AND no returned error AND
    every claimed artifact exists, is non-empty and (for audio) passes the
    clipping/true-peak audit. overall_status is ALL_SYSTEMS_GO only when every
    mandatory subsystem (MIDI port, FL handshake, live telemetry) is
    PASS_VERIFIED and nothing failed; a simulated FL host yields SIMULATED.
    """
    results: Dict[str, Any] = {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "version": VERSION,
        "tests": {},
    }
    bridge = get_bridge()
    port = bridge.port()
    results["tests"]["midi_port"] = (
        {"status": Status.PASS_VERIFIED.value, "detail": "virtual/named MIDI port open"} if port
        else {"status": Status.BLOCKED.value, "detail": f"no MIDI port: {bridge.last_error}"})
    hs = bridge.hello()
    results["tests"]["fl_bridge_handshake"] = {"status": hs.status.value, "detail": hs.detail,
                                               "handshake": bridge.handshake}
    # Mandatory subsystems are checked together, before the long offline probes.
    results["tests"]["live_telemetry"] = _run_probe(_probe_telemetry)
    for key, fn in SELF_TEST_PROBES:
        results["tests"][key] = _run_probe(fn)

    counts: Dict[str, int] = {}
    for v in results["tests"].values():
        counts[v["status"]] = counts.get(v["status"], 0) + 1
    mandatory = [results["tests"][k]["status"] for k in MANDATORY_SUBSYSTEMS]
    if counts.get(Status.FAIL.value):
        overall = "DEGRADED"
    elif all(s == Status.PASS_VERIFIED.value for s in mandatory):
        overall = "ALL_SYSTEMS_GO"
    elif all(s in (Status.PASS_VERIFIED.value, Status.SIMULATED.value) for s in mandatory):
        overall = "SIMULATED"
    else:
        overall = "BLOCKED"
    results["status_counts"] = counts
    results["mandatory_subsystems"] = dict(zip(MANDATORY_SUBSYSTEMS, mandatory))
    results["overall_status"] = overall
    return results


# ═══════════════════════════════════════════════════════════════
# SWARM-1000 SOVEREIGN AUTONOMOUS DJ AGENT SUITE (RING-0)
# ═══════════════════════════════════════════════════════════════

@mcp.tool()
def fl_swarm1000_launch_cockpit(snapshot_only: bool = True) -> Dict[str, Any]:
    """
    Renders the SWARM-1000 TUI cockpit (snapshot) or runs its 2 s simulation.
    The swarm is a simulation: results are labelled SIMULATED and contain no
    latency/consensus figures that were not measured in this call.
    """
    cockpit = None
    try:
        from swarm1000.cockpit.tui_hud import Swarm1000Cockpit
        t0 = time.perf_counter()
        cockpit = Swarm1000Cockpit()
        if snapshot_only:
            cockpit.render_snapshot()
        else:
            cockpit.run_simulation(duration_s=2.0, fps=10)
        return {
            "status": Status.SIMULATED.value,
            "mode": "snapshot" if snapshot_only else "simulation_2s",
            "wall_time_ms": round((time.perf_counter() - t0) * 1000.0, 3),
            "note": "agent counts/latencies shown in the HUD are simulation outputs, not measurements of FL Studio",
        }
    except Exception as e:
        logger.error(f"Error in fl_swarm1000_launch_cockpit: {e}")
        return {"status": "ERROR", "error": str(e)}
    finally:
        midi = getattr(cockpit, "midi", None)
        if midi is not None:
            try:
                midi.close()
            except Exception as e:
                logger.debug("cockpit midi close: %s", e)


@mcp.tool()
def fl_swarm1000_automix_plan(tracks_dir: Optional[str] = None) -> Dict[str, Any]:
    """
    Analyses the audio files in tracks_dir (must be inside an allowed read root;
    defaults to $ANTIGRAVITY_DJ_TRACKS_DIR) and plans a harmonic set order with
    transition prescriptions.
    """
    if tracks_dir is None:
        env_dir = os.environ.get("ANTIGRAVITY_DJ_TRACKS_DIR")
        if not env_dir:
            return {"status": Status.BLOCKED.value, "error": "tracks_dir not given and ANTIGRAVITY_DJ_TRACKS_DIR unset"}
        try:
            tracks_dir = str(path_guard().check_read(env_dir, want_dir=True))
        except SecurityError as e:
            return {"status": Status.BLOCKED.value, "security_boundary": True, "error": str(e)}
    try:
        from swarm1000.automix.set_composer import AutonomousSetComposer
        composer = AutonomousSetComposer(tracks_dir)
        tracks = composer.scan_and_analyze()
        ordered = composer.optimize_set_flow()
        prescriptions = composer.prescribe_transitions(ordered)
        return {
            "status": "SUCCESS",
            "total_tracks": len(tracks),
            "optimized_order": [t["filename"] for t in ordered],
            "total_transitions": len(prescriptions),
            "prescriptions": prescriptions
        }
    except Exception as e:
        logger.error(f"Error in fl_swarm1000_automix_plan: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_swarm1000_dispatch_midi_state(
    crossfader: float = 0.5,
    bass_split: float = 0.5,
    deck_a_filter: float = 1.0,
    deck_b_filter: float = 0.0,
    ms_evaporation: float = 0.25,
    satori_reverb: float = 0.0
) -> Dict[str, Any]:
    """
    Sends six [0.0-1.0] parameters as CCs on the 'SWARM-1000 Sovereign DJ'
    virtual port. Fire-and-forget: no receiver ACK, so the status is NOT_TESTED.
    The port is always closed, also on error.
    """
    state = {
        "crossfader": crossfader,
        "bass_split": bass_split,
        "deck_a_filter": deck_a_filter,
        "deck_b_filter": deck_b_filter,
        "ms_evaporation": ms_evaporation,
        "satori_reverb": satori_reverb
    }
    try:
        for k, v in state.items():
            validate_float(v, 0.0, 1.0, k)
    except SecurityError as e:
        return {"status": "ERROR", "error": str(e)}
    bridge = None
    try:
        from swarm1000.bridge.coremidi_bridge import CoreMidiBridge
        bridge = CoreMidiBridge()
        bridge.dispatch_psychoacoustic_state(state)
        return {
            "status": Status.NOT_TESTED.value,
            "dispatched": True,
            "note": "sent; no receiver acknowledgement exists for this port",
            "coremidi_virtual_port": "SWARM-1000 Sovereign DJ",
            "parameters": state
        }
    except Exception as e:
        logger.error(f"Error in fl_swarm1000_dispatch_midi_state: {e}")
        return {"status": "ERROR", "error": str(e)}
    finally:
        if bridge is not None:
            try:
                bridge.close()
            except Exception as e:
                logger.debug("swarm bridge close: %s", e)


# ═══════════════════════════════════════════════════════════════
# BALAG-OMEGA UNIFIED SOVEREIGN MUSIC ENGINE (48 kHz / 24-BIT)
# ═══════════════════════════════════════════════════════════════

@mcp.tool()
def fl_balag_omega_produce(
    title: str = "Balag_Omega_Unified",
    bpm: float = 116.0,
    key: str = "A Major",
    bars: int = 8,
    scale_scl: str = "babylon60_just_intonation_12.scl",
    studio_preset: str = "borja_moskv_motorik",
    use_analog_stems: bool = True,
    use_kish_neural_timbre: bool = True,
    use_balag_dsp: bool = True,
    compile_flp: bool = True,
    compile_midi: bool = True
) -> Dict[str, Any]:
    """
    Orquestador Musical Unificado (BALAG-OMEGA):
    1. Genera partitura microtonal (.scl/.mid con +6ms behind-the-beat) + Prompt Causal Suno/Udio.
    2. Ensambla Stems Analógicos (48kHz) + KISH Neural Timbre + BALAG-60 Anti-Machine DSP.
    3. Compila proyecto multipista .flp nativo para FL Studio 2025.
    4. Masteriza a 48 kHz / 24-bit y ejecuta el Gate Acústico Rubin Fail-Closed (WCF, SFM, LPC).
    """
    try:
        balag_dir = Path.home() / "10_PROJECTS/BALAG-60"
        if not balag_dir.exists():
            balag_dir = Path.home() / "10_PROJECTS/99_ARCHIVO_INERTE/BALAG-60"
        if balag_dir.exists() and str(balag_dir) not in sys.path:
            sys.path.insert(0, str(balag_dir))
        from c5_music_schema import TrackSpec
        from balag_omega_engine import produce_unified_track

        spec = TrackSpec(
            title=title,
            bpm=bpm,
            key=key,
            bars=bars,
            scale_scl=scale_scl,
            studio_preset=studio_preset,
            use_analog_stems=use_analog_stems,
            use_kish_neural_timbre=use_kish_neural_timbre,
            use_balag_dsp=use_balag_dsp,
            compile_flp=compile_flp,
            compile_midi=compile_midi,
        )
        receipt = produce_unified_track(spec, update_sitrep=True)
        return receipt.to_dict()
    except Exception as e:
        logger.error(f"Error in fl_balag_omega_produce: {e}")
        return {"status": "SECURITY_ABORT", "error": str(e)}


# ═══════════════════════════════════════════════════════════════
# RAE COMPLETE REVERSE ENGINEERING ENGINE (147 PLUGINS & CORE)
# ═══════════════════════════════════════════════════════════════

@mcp.tool()
def fl_rae_reverse_engineer_plugin(plugin_name: str) -> Dict[str, Any]:
    """
    Devuelve la ficha completa de Ingeniería Inversa RAE (Real Academia Española + Reverse Audio Engine)
    de cualquier plugin de FL Studio 2025 (51 Generadores, 89 Efectos, 7 VST3) o subsistema nuclear (8 Core):
    incluye término RAE, definición académica/física, ecuación matemática de transferencia H(z)/y[n],
    arquitectura interna, parámetros clave, mapeo MIDI CC y estructura binaria del chunk 0xD5 (.fst/.flp).
    """
    from scripts.fl_native_plugin_reverse_engine import inspect_plugin_rae
    return inspect_plugin_rae(plugin_name)


@mcp.tool()
def fl_rae_search_lexicon(query: str = "") -> Dict[str, Any]:
    """
    Busca en el Diccionario Léxico RAE de Ingeniería Acústica (35 términos) y en el catálogo
    de 147 plugins de FL Studio 2025 por término en español, anglicismo DAW o familia matemática DSP.
    """
    from scripts.fl_native_plugin_reverse_engine import search_rae_lexicon
    return search_rae_lexicon(query)


@mcp.tool()
def fl_rae_audit_all_plugins(
    write_artifacts: bool = True, plugins_root: Optional[str] = None, simulation: bool = False,
    real_io_evidence_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Compara nombres instalados con las 147 fichas del catálogo. No verifica DSP.
    verified=False y coverage_percent=null hasta disponer de comparación funcional.
    La ausencia de instalación produce FAIL_MISSING_EVIDENCE; simulation es explícita.
    """
    from scripts.fl_native_plugin_reverse_engine import scan_native_fl_plugins
    return scan_native_fl_plugins(write_artifacts=write_artifacts, plugins_root=plugins_root, simulation=simulation, real_io_evidence_dir=real_io_evidence_dir)


@mcp.tool()
def fl_verify_installed_io(
    evidence_dir: str, include_plugins: bool = True, include_applications: bool = True,
) -> Dict[str, Any]:
    """Run original installed AU plugins and local Grok --version in network-denied processes.

    Keeps stimuli, two outputs per case, parameters/state, binary hashes and raw
    process logs in a new evidence directory. Verifies bounded gain/bypass/version
    cases only. Missing, mismatched or nonreproducible evidence remains blocked.
    """
    from scripts.real_io_verifier import run_suite
    try:
        return run_suite(evidence_dir, plugins=include_plugins, applications=include_applications)
    except Exception as exc:
        return {"status": "BLOCKED", "requested_cases_passed": False,
                "error": f"{type(exc).__name__}: {exc}"}


@mcp.tool()
def fl_rae_sculpt_human_kick_and_sidechain(
    bpm: float = 122.0,
    key_root_hz: float = 49.0,
    bars: int = 4,
    kick_style: str = "punchy_club_human",
    sidechain_depth_sub: float = 0.92,
    sidechain_depth_high: float = 0.22,
) -> Dict[str, Any]:
    """
    Sintetiza un patrón de Kick con articulación humana (fase bloqueada a 0 rad, barrido exponencial doble,
    muesca anti-barro en 195 Hz, Soft Clipper tanh y micro-dinámica por pulso) y aplica un Sidechain
    Multibanda acoplado en fase (Frequency Splitter 140 Hz: agachamiento profundo del subgrave <140 Hz
    y preservación armónica >=140 Hz) sobre un bajo Transistor Bass y acordes rasgueados de FLEX,
    auditando el resultado con el Linter Acústico Rubin.
    """
    from scripts.rae_human_producer_engine import synthesize_human_kick_and_coupled_sidechain
    return synthesize_human_kick_and_coupled_sidechain(
        bpm=bpm,
        key_root_hz=key_root_hz,
        bars=bars,
        kick_style=kick_style,
        sidechain_depth_sub=sidechain_depth_sub,
        sidechain_depth_high=sidechain_depth_high,
    )


@mcp.tool()
def fl_rae_automate_flex_and_plugins_human(
    preset_style: str = "satin_maceo_hybrid",
    bpm: float = 120.0,
    bars: int = 8,
    send_live_midi: bool = False,
) -> Dict[str, Any]:
    """
    Genera curvas de automatización humana (arcos de tensión de frase + deriva fractal 1/f)
    para los 8 Macros de FLEX, el filtro ácido de Transistor Bass y el Auto-Ducking de LuxeVerb,
    exportando además una partitura nativa (.fsc) con micro-rasgueo de acordes (strumming) y bolsillo laid-back.
    """
    from scripts.rae_human_producer_engine import (
        export_human_production_markdown_guide,
        generate_human_flex_and_plugin_performance,
    )
    export_human_production_markdown_guide()
    return generate_human_flex_and_plugin_performance(
        preset_style=preset_style,
        bpm=bpm,
        bars=bars,
        send_live_midi=send_live_midi,
    )


@mcp.tool()
def fl_rae_render_complex_arrangement_and_buildup(
    bpm: float = 124.0,
    key_root_hz: float = 49.0,
    buildup_bars: int = 8,
    drop_bars: int = 4,
) -> Dict[str, Any]:
    """
    Construye una Macro-Estructura Compleja de Canción en 6 Actos (.flp binario nativo de 88 compases)
    y sintetiza el render acústico real (.wav 48 kHz) del Build-Up Largo -> Silencio Cálido Pre-Drop
    (The Pre-Drop Vacuum) -> Full Club Drop, aplicando lavado exponencial de subgraves (HPF Washout
    30 Hz -> 260 Hz), aceleración geométrica de redoble (1/4 -> 1/8 -> 1/16 -> 1/32), apertura de los
    8 Macros de FLEX, Shepard-Risset Riser y Sidechain Multibanda a 140 Hz.
    """
    from scripts.rae_human_producer_engine import synthesize_complex_arrangement_and_long_buildup
    return synthesize_complex_arrangement_and_long_buildup(
        bpm=bpm,
        key_root_hz=key_root_hz,
        buildup_bars=buildup_bars,
        drop_bars=drop_bars,
    )


@mcp.tool()
def fl_rae_produce_human_masterpiece(
    bpm: float = 122.0,
    key_root_hz: float = 49.0,
    bars: int = 8,
) -> Dict[str, Any]:
    """
    Orquesta en silicio las 7 Leyes RAE del Productor Humano:
      1. Pocket Rítmico Diferencial (+6.8 ms Bajo Laid-Back, Swing 58%, Ghost Snares y Clap Pre-Snap Flams -11 ms).
      2. Articulación Polifónica en FLEX (Micro-Strumming 12 ms/voz + Top-Note Voicing +28% + Detune +-3.5 cents).
      3. Respiración de los 8 Macros de FLEX + Call & Response Delay/Reverb Throws en los huecos melódicos.
      4. Escultura de Kick con Fase Anclada (0 rad), Notch en 195 Hz y Sidechain Multibanda a 140 Hz.
      5. Mutación cada 4/8 Compases (Ear Candy: Reverse Reverb Swell antes del acorde + Turnaround Tom Fill).
      6. Silencio Cálido Analógico (-44 dBFS) contra el cero digital muerto.
      7. Masterización Anti-Squash (Soft Clipper tanh + Auditoría Acústica Rubin fail-closed).
    """
    from scripts.rae_human_producer_engine import synthesize_full_human_producer_masterpiece
    return synthesize_full_human_producer_masterpiece(
        bpm=bpm,
        key_root_hz=key_root_hz,
        bars=bars,
    )


@mcp.tool()
def fl_rae_produce_deep_studio_laws_8_to_14(
    bpm: float = 122.0,
    key_root_hz: float = 49.0,
    bars: int = 8,
) -> Dict[str, Any]:
    """
    Orquesta en silicio las Leyes 8 a 14 de Ingeniería de Estudio Humano Avanzado:
      8. Foley Orgánico Fuera de Rejilla (+-14 ms off-grid en Slicex/DirectWave).
      9. Respiración de Envolvente de Batería (Hi-Hat Decay Morphing 11 ms -> 58 ms hacia el final de frase).
      10. Truco Pultec de Subgrave (Realce en fundamental 49 Hz + corte simultáneo en 98-105 Hz).
      11. Compresión Paralela Nueva York (82% Dry Transitorio + 18% NY Crush Bus Saturado).
      12. Micro-Modulación de Tempo Humana (Rubato de Conducción: -6 ms hacia el clímax de frase).
      13. Nota Pedal Aguda Sostenida con Delayed Vibrato (entra tras 180 ms a 5.4 Hz).
      14. Sidechain Espectral Dinámico en 2 kHz (el Lead excava -2.8 dB en la presencia de FLEX solo cuando canta).
    """
    from scripts.rae_human_producer_engine import synthesize_deep_studio_human_laws_8_to_14
    return synthesize_deep_studio_human_laws_8_to_14(
        bpm=bpm,
        key_root_hz=key_root_hz,
        bars=bars,
    )


@mcp.tool()
def fl_rae_produce_andras_lindstrom_balearic_opener(
    track_title: str = "Borja Moskv - Yolando Moon",
    bpm: float = 122.0,
    key_root_hz: float = 49.0,
) -> Dict[str, Any]:
    """
    Sintetiza el nuevo tema 'Borja Moskv - Yolando Moon' bajo la Matriz Híbrida Satin Jackets x Maceo Plex x AIR
    a 122 BPM (G1 = 49.0 Hz / C Minor Penrose Stair Loop):
      - Satin Jackets: Fender Rhodes 73 con acordes Penrose Stair (Abmaj9 -> Bb9 -> Cm9 -> Fm9), micro-strumming
        (+12 ms/voz), Top-Note Voicing (+28%) y modulación de Picarda (Cmaj9).
      - Maceo Plex: Kick Tecno-Industrial con barrido 3.8 kHz -> 49 Hz, Rumble Subgrave, Bajo Minimoog con saltos
        de octava en laid-back pocket (+6.8 ms) y Arpegio FM Metálico de 128 pasos con microtonalidad 24-TET.
      - AIR Moon Safari: Solina String Ensemble analógico y Dub Delay 3/16.
    Exporta Master 24-bit .wav, 5 Stems multicanal, proyecto .flp y partitura .fsc.
    """
    from scripts.rae_human_producer_engine import synthesize_andras_lindstrom_128step_balearic_opening
    return synthesize_andras_lindstrom_128step_balearic_opening(
        track_title=track_title,
        bpm=bpm,
        key_root_hz=key_root_hz,
    )


def _deploy_gate(requested: bool) -> Tuple[bool, Optional[str]]:
    """Writing into FL Studio's user folder is a privileged deploy (opt-in only)."""
    if requested and not deploy_enabled():
        return False, "FL asset deploy skipped: set ANTIGRAVITY_ALLOW_SCRIPT_DEPLOY=1 to enable it."
    return requested, None


@mcp.tool()
def fl_generate_structured_arrangement(
    template_name: str = "satin_maceo_air_hybrid_64",
    output_midi: Optional[str] = None,
    bpm_override: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Genera un arreglo MIDI multi-sección de exactitud determinista por ticks absolutos
    con bolsillo rítmico diferencial, micro-rasgueo de acordes, False Drop pre-drop vacuum,
    fills cada 8 compases y salidas RC Living Exits.
    Templates: deep_house_classic, melodic_techno_maceo, air_moon_safari_dreampop,
               satin_maceo_air_hybrid_64, dub_techno_basic_channel_64.
    Defaults to saving in ~/Music/FL Studio Bounces/Arrangements/arrangement_<template>.mid.
    """
    try:
        from scripts.arrangement_structure_engine import (
            ARRANGEMENT_TEMPLATES,
            generate_arrangement_midi,
        )

        if template_name not in ARRANGEMENT_TEMPLATES:
            return {"status": Status.UNSUPPORTED.value,
                    "error": f"Unknown template '{template_name}'",
                    "available_templates": list(ARRANGEMENT_TEMPLATES.keys())}
        if not output_midi:
            out_file = MUSIC_BOUNCES_DIR / "Arrangements" / f"arrangement_{template_name}.mid"
            out_file.parent.mkdir(parents=True, exist_ok=True)
            output_midi = str(out_file)
        midi_path = generate_arrangement_midi(
            template_name=template_name,
            output_path=output_midi,
            bpm_override=bpm_override,
        )
        template = ARRANGEMENT_TEMPLATES[template_name]
        total_bars = sum(int(sec["bars"]) for sec in template["sections"])
        mid = mido.MidiFile(midi_path)
        return {
            "status": "SUCCESS",
            "template_name": template_name,
            "bpm": bpm_override or template["bpm"],
            "key": template["key"],
            "total_bars": total_bars,
            "sections_count": len(template["sections"]),
            "tracks_count": len(mid.tracks),
            "midi_file": midi_path,
            "available_templates": list(ARRANGEMENT_TEMPLATES.keys()),
        }
    except Exception as e:
        logger.error(f"fl_generate_structured_arrangement failed: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_remix_mira_ninita_deep_house(
    source_audio: Optional[str] = None,
    vocal_stem: Optional[str] = None,
    keep_other: bool = False,
    source_bpm_override: Optional[float] = None,
    source_tuning_cents: Optional[float] = None,
    profile_name: str = "deep_house",
    total_bars: int = 64,
    output_dir: Optional[str] = None,
    deploy_fl_assets: bool = True,
) -> Dict[str, Any]:
    """
    Genera y masteriza el remix Deep House a 122 BPM de 'Mira Niñita' (Los Jaivas) a 48 kHz / 24-bit:
      - Armonía Fmaj9 -> Cmaj9 -> G6add9 -> G13sus4 en hemiola 6/8-sobre-4/4 con Rhodes/Celesta y Charango.
      - Motivos canónicos de Quena andina + Estribillo ('C5 x5 -> B4 -> A4 -> G4'), Kick 49 Hz, Subgrave +6 ms.
      - Falso Drop en Compás 60 (pulsos 3-4 con lecho analógico -57 dBFS y eco dub no-conmutativo), Living Exit en 64.
      - Modo híbrido opcional con Demucs (--source-audio / --vocal-stem) y corrección de deriva de cinta vintage.
      - Exporta Master WAV 48k/24b, MP3 320k, Stems, MIDI Tipo 1, .flp, .pyscript, .scl y audita vía Rubin Gate.
    Copying the .pyscript/.scl into FL Studio's user folder needs ANTIGRAVITY_ALLOW_SCRIPT_DEPLOY=1.
    """
    try:
        from scripts.mira_ninita_deep_house_122 import build_mira_ninita_deep_house_122

        deploy, deploy_note = _deploy_gate(deploy_fl_assets)
        res = build_mira_ninita_deep_house_122(
            source_audio=source_audio,
            vocal_stem=vocal_stem,
            keep_other=keep_other,
            source_bpm_override=source_bpm_override,
            source_tuning_cents=source_tuning_cents,
            profile_name=profile_name,
            total_bars=total_bars,
            output_dir=output_dir,
            deploy_fl_assets=deploy,
        )
        if deploy_note:
            res["deploy_note"] = deploy_note
        return res
    except Exception as e:
        logger.error(f"fl_remix_mira_ninita_deep_house failed: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_produce_cosmic_house_122(
    total_bars: int = 64,
    bpm: float = 122.0,
    profile_name: str = "deep_house",
    output_dir: Optional[str] = None,
    deploy_fl_assets: bool = True,
) -> Dict[str, Any]:
    """
    Produces the 64-bar @ 122 BPM COSMIC HOUSE track at 48 kHz / 24-bit:
      - Intro (Bars 1-16): pulsating 4-on-the-floor kicks (49 Hz G1), syncopated +6 ms bass, retro synth arps.
      - Verses (Bars 17-24, 45-52): floating airy Rhodes keys and subtle analog cosmic pads.
      - Pre-Choruses (Bars 25-32, 53-60): sweeping filtered disco guitars (+ Bar 60 beats 3-4 False Drop).
      - Drops (Bars 33-44, 61-64): swirling phase-coherent analog leads and dynamic percussion + Living Exit.
      - Exports Master WAV, 10 discrete stems, SMF Type 1 MIDI, .flp, .pyscript, .scl & Rubin/Zero-Crackle receipt.
    Copying the .pyscript/.scl into FL Studio's user folder needs ANTIGRAVITY_ALLOW_SCRIPT_DEPLOY=1.
    """
    try:
        from scripts.cosmic_house_groove_122 import build_cosmic_house_122

        deploy, deploy_note = _deploy_gate(deploy_fl_assets)
        res = build_cosmic_house_122(
            total_bars=total_bars,
            bpm=bpm,
            profile_name=profile_name,
            output_dir=output_dir,
            deploy_fl_assets=deploy,
        )
        if deploy_note:
            res["deploy_note"] = deploy_note
        return res
    except Exception as e:
        logger.error(f"fl_produce_cosmic_house_122 failed: {e}")
        return {"status": "ERROR", "error": str(e)}


# ═══════════════════════════════════════════════════════════════
# ENTRY POINT
# ═══════════════════════════════════════════════════════════════
if __name__ == "__main__":
    logger.info("Starting FL Studio MCP Server %s on stdio transport", VERSION)
    mcp.run()







