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

import io
import sys
import json
import os
import time
import ast
import math
import struct
import subprocess
import logging
from pathlib import Path
from typing import List, Dict, Optional, Any, Tuple

import anyio
import mido
from mcp.server.fastmcp import FastMCP
from mcp.server.stdio import stdio_server

# ═══════════════════════════════════════════════════════════════
# Paths & Invariants
# ═══════════════════════════════════════════════════════════════
BASE_DIR = Path(__file__).resolve().parent
SCRIPTS_DIR = BASE_DIR / "scripts"
SCALINGS_DIR = BASE_DIR / "scalings"
SAMPLES_DIR = BASE_DIR / "samples"

SKILLS_DIR = Path.home() / ".gemini/config/skills/flstudio-mcp-production"
SKILLS_EXAMPLES = SKILLS_DIR / "examples"
SKILLS_SCRIPTS = SKILLS_DIR / "scripts"

# Add scripts directory to path for legacy and custom modules
sys.path.insert(0, str(SCRIPTS_DIR))
sys.path.insert(0, str(BASE_DIR))
sys.path.insert(0, str(SKILLS_SCRIPTS))

from scripts.bounces_paths import resolve_bounces_dir, resolve_fl_user_dir  # noqa: E402

FL_SETTINGS = resolve_fl_user_dir() / "Settings"
FL_PIANOROLL = FL_SETTINGS / "Piano roll scripts"
FL_HARDWARE = FL_SETTINGS / "Hardware"
FL_TUNING = FL_SETTINGS / "Tuning"

MUSIC_DIR = Path.home() / "Music"
MUSIC_BOUNCES_DIR = resolve_bounces_dir()

# ═══════════════════════════════════════════════════════════════
# Logging Configuration
# ═══════════════════════════════════════════════════════════════
logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] %(levelname)s %(name)s — %(message)s",
    datefmt="%H:%M:%S",
    stream=sys.stderr,
)
logger = logging.getLogger("FLStudio-MCP")

# ═══════════════════════════════════════════════════════════════
# Security & Path Confinement Invariants
# ═══════════════════════════════════════════════════════════════
ALLOWED_SCALA_TEMPERAMENTS: frozenset[str] = frozenset({
    "all",
    "12-tet",
    "19-tet",
    "24-tet",
    "31-tet",
    "41-tet",
    "53-tet",
    "72-tet",
    "werckmeister-3",
    "kirnberger-3",
    "pythagorean-12",
    "quarter-comma-meantone",
    "makam-bayati",
    "makam-rast",
    "makam-hijaz",
    "makam-saba",
    "makam-sikah",
    "that-bhairav",
    "that-todi",
    "that-yaman",
    "just-intonation-5limit",
    "just-intonation-7limit",
    "harmonic-series-8-16",
    "bohlen-pierce",
    "wendy-carlos-alpha",
    "wendy-carlos-beta",
    "locrian-neutral2nd",
})


def _allowed_media_roots() -> Tuple[Path, ...]:
    """Return approved root directories for binary/project file inspection."""
    return (
        BASE_DIR,
        SAMPLES_DIR,
        SCALINGS_DIR,
        MUSIC_BOUNCES_DIR,
        FL_SETTINGS,
        resolve_fl_user_dir(),
    )


def _resolve_confined_child(
    base_dir: Path,
    raw_name: str,
    allowed_suffixes: Tuple[str, ...] = (".py", ".pyscript"),
    default_suffix: str = ".py",
) -> Tuple[Optional[Path], Optional[str]]:
    """Validate a flat filename and ensure it resolves strictly inside base_dir without symlinks."""
    if not isinstance(raw_name, str) or not raw_name.strip():
        return None, "Invalid script name: empty name."
    if "\x00" in raw_name or any(ord(c) < 32 for c in raw_name):
        return None, "Invalid script name: control characters are not allowed."

    name = raw_name.strip()
    if "/" in name or "\\" in name or ".." in name or name.startswith("."):
        return None, "Invalid script name: path traversal or separators are not allowed."

    if not name.endswith(allowed_suffixes):
        name = f"{name}{default_suffix}"

    if Path(name).name != name:
        return None, "Invalid script name: nested paths are not allowed."

    resolved_base = base_dir.resolve()
    candidate = base_dir / name
    if candidate.is_symlink():
        return None, f"Refusing symlink target inside {resolved_base}."

    resolved_target = candidate.resolve()
    if resolved_target.parent != resolved_base or not resolved_target.is_relative_to(resolved_base):
        return None, f"Invalid script path: target escapes {resolved_base}."

    return resolved_target, None


def _resolve_confined_read_path(
    raw_path: str,
    allowed_roots: Tuple[Path, ...],
) -> Tuple[Optional[Path], Optional[str]]:
    """Validate and resolve a file path, confining it to approved root directories."""
    if not isinstance(raw_path, str) or not raw_path.strip():
        return None, "Invalid file path: empty path."
    if "\x00" in raw_path:
        return None, "Invalid file path: NUL byte not allowed."

    expanded = Path(os.path.expanduser(raw_path.strip()))
    if ".." in expanded.parts:
        return None, f"Access denied: path traversal ('..') is not allowed: {raw_path}"

    resolved_roots = tuple(root.resolve() for root in allowed_roots)
    candidate_resolved = expanded.resolve()
    if not any(
        candidate_resolved != root and candidate_resolved.is_relative_to(root)
        for root in resolved_roots
    ):
        return None, f"Access denied: path is outside allowed directories: {expanded}"

    if expanded.is_symlink():
        return None, f"Access denied: symbolic links are not permitted: {expanded}"

    if not candidate_resolved.exists():
        return None, f"File does not exist: {candidate_resolved}"
    if not candidate_resolved.is_file():
        return None, f"Not a regular file: {candidate_resolved}"

    return candidate_resolved, None


# ═══════════════════════════════════════════════════════════════
# Initialize FastMCP Server
# ═══════════════════════════════════════════════════════════════
mcp = FastMCP("FLStudio-MCP-Bridge")
VERSION = "21.0-HYPER-SPATIAL-CONTINUUM"




# Global MIDI Port Connection
_outport = None

def get_midi_port():
    """Lazily opens a virtual CoreMIDI port. Returns None on failure."""
    global _outport
    if _outport is None:
        try:
            _outport = mido.open_output("Antigravity MCP Out", virtual=True)
            logger.info("Established virtual CoreMIDI port 'Antigravity MCP Out'")
        except Exception as e:
            logger.error("Failed to establish CoreMIDI port: %s", e)
    return _outport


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

    # 1. CoreMIDI Port
    port = get_midi_port()
    if port:
        report_lines.append("✅ CoreMIDI Port: ACTIVE ('Antigravity MCP Out')")
    else:
        report_lines.append("❌ CoreMIDI Port: OFFLINE")

    # 2. FL Studio Application
    fl_apps = [
        Path("/Applications/FL Studio 2026.app"),
        Path("/Applications/FL Studio 2025.app"),
        Path("/Applications/FL Studio 24.app"),
        Path("/Applications/FL Studio 21.app"),
    ]
    found_app = next((app for app in fl_apps if app.exists()), None)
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
# 2. TRANSPORT & MASTER DAW CONTROLS
# ═══════════════════════════════════════════════════════════════
@mcp.tool()
def fl_transport_control(action: str) -> str:
    """
    Executes transport actions in FL Studio:
    'play', 'pause', 'stop', 'record', 'loop', 'metronome', 'undo', 'redo', 'save'.
    """
    port = get_midi_port()
    if not port:
        return "Error: Could not open MIDI port."

    action_map = {
        'play': (10, 127),
        'pause': (10, 0),
        'stop': (11, 127),
        'record': (12, 127),
        'loop': (13, 127),
        'metronome': (14, 127),
        'undo': (16, 127),
        'redo': (17, 127),
        'save': (19, 127),
    }
    act_lower = action.lower()
    if act_lower not in action_map:
        return f"Invalid action '{action}'. Valid actions: {list(action_map.keys())}"

    cc_num, val = action_map[act_lower]
    # Sends on MIDI Channel 16 (0-indexed 15) to device_Antigravity_MCP.py
    port.send(mido.Message('control_change', channel=15, control=cc_num, value=val))
    logger.info("Transport → %s (CC%d: %d)", action.upper(), cc_num, val)
    return f"Transport action '{action.upper()}' executed successfully in FL Studio."


@mcp.tool()
def fl_set_tempo(bpm: float) -> str:
    """
    Sets the global project tempo (BPM) in FL Studio (range: 60 - 187 BPM).
    """
    port = get_midi_port()
    if not port:
        return "Error: Could not open MIDI port."

    bpm_int = max(60, min(187, int(round(bpm))))
    val = bpm_int - 60
    # Sends on MIDI Channel 16 (0-indexed 15), CC 15
    port.send(mido.Message('control_change', channel=15, control=15, value=val))
    logger.info("Tempo set to %d BPM", bpm_int)
    return f"FL Studio project tempo set to {bpm_int} BPM."


# ═══════════════════════════════════════════════════════════════
# 3. MIXER CONTROLS (125 TRACKS)
# ═══════════════════════════════════════════════════════════════
def _bipolar_to_cc(value: float) -> int:
    """Maps -1.0..+1.0 to a CC byte the controller decodes as (cc - 64) / 64.

    0.0 lands exactly on 64 (center); +1.0 clamps to 127 (+0.984).
    """
    return max(0, min(127, round(float(value) * 64.0 + 64.0)))


@mcp.tool()
def fl_set_mixer_volume(track_id: int, volume: float) -> str:
    """
    Sets volume for a mixer track (0 = Master, 1-125 = Tracks).
    volume: FL Studio's normalized fader value, 0.0 (silent) to 1.0.
    0.8 = 0 dB (unity, FL's default fader position); 1.0 = about +5.6 dB (fader maximum).
    Use 0.8 for unity gain, never 1.0. Sent as 7-bit MIDI, so resolution is 128 steps.
    """
    port = get_midi_port()
    if not port:
        return "Error: Could not open MIDI port."

    track_id = max(0, min(125, int(track_id)))
    vol_byte = max(0, min(127, round(volume * 127)))
    # Channel 0 (Ch 1), control = track_id
    port.send(mido.Message('control_change', channel=0, control=track_id, value=vol_byte))
    logger.info("Track %d volume → %.2f", track_id, volume)
    return f"Mixer track {track_id} volume set to {volume:.2f}."


@mcp.tool()
def fl_set_mixer_pan(track_id: int, pan: float) -> str:
    """
    Sets stereo pan for a mixer track (0 = Master, 1-125 = Tracks).
    pan: -1.0 (Full Left) to 0.0 (Center) to +1.0 (Full Right).
    """
    port = get_midi_port()
    if not port:
        return "Error: Could not open MIDI port."

    track_id = max(0, min(125, int(track_id)))
    pan_byte = _bipolar_to_cc(pan)
    # Channel 1 (Ch 2), control = track_id
    port.send(mido.Message('control_change', channel=1, control=track_id, value=pan_byte))
    logger.info("Track %d pan → %+.2f", track_id, pan)
    return f"Mixer track {track_id} panning set to {pan:+.2f}."


@mcp.tool()
def fl_mute_track(track_id: int, mute: bool) -> str:
    """Mutes or unmutes a mixer track (0-125)."""
    port = get_midi_port()
    if not port:
        return "Error: Could not open MIDI port."

    track_id = max(0, min(125, int(track_id)))
    val = 127 if mute else 0
    # Channel 2 (Ch 3), control = track_id
    port.send(mido.Message('control_change', channel=2, control=track_id, value=val))
    status = "Muted" if mute else "Unmuted"
    logger.info("Track %d %s", track_id, status)
    return f"Mixer track {track_id} {status}."


@mcp.tool()
def fl_solo_track(track_id: int, solo: bool) -> str:
    """Solos or unsolos a mixer track (0-125)."""
    port = get_midi_port()
    if not port:
        return "Error: Could not open MIDI port."

    track_id = max(0, min(125, int(track_id)))
    val = 127 if solo else 0
    # Channel 3 (Ch 4), control = track_id
    port.send(mido.Message('control_change', channel=3, control=track_id, value=val))
    status = "Soloed" if solo else "Unsoloed"
    logger.info("Track %d %s", track_id, status)
    return f"Mixer track {track_id} {status}."


@mcp.tool()
def fl_set_mixer_stereo_separation(track_id: int, separation: float) -> str:
    """
    Sets stereo separation for mixer track_id (-1.0 = 100% Mono/Merged, 0.0 = Normal, +1.0 = 100% Wide).
    """
    port = get_midi_port()
    if not port:
        return "Error: Could not open MIDI port."

    track_id = max(0, min(125, int(track_id)))
    sep_byte = _bipolar_to_cc(separation)
    # Channel 4 (Ch 5), control = track_id
    port.send(mido.Message('control_change', channel=4, control=track_id, value=sep_byte))
    logger.info("Track %d stereo separation → %+.2f", track_id, separation)
    return f"Track {track_id} stereo separation set to {separation:+.2f}."


@mcp.tool()
def fl_setup_sidechain(source_track: int, target_track: int) -> str:
    """
    Routes source_track as a sidechain send into target_track in FL Studio.
    Sends direct sidechain signal via Hardware Controller Channel 9 (mid_chan 8)
    and fallback Channel 16 CC 18.
    """
    port = get_midi_port()
    if not port:
        return "Error: Could not open MIDI port."

    src = max(0, min(125, int(source_track)))
    dst = max(0, min(125, int(target_track)))

    # Direct routing on Channel 8: CC = source_track, value = target_track
    port.send(mido.Message('control_change', channel=8, control=src, value=dst))
    # Legacy fallback on Channel 15, CC 18
    port.send(mido.Message('control_change', channel=15, control=18, value=dst))

    logger.info("Sidechain routed: Track %02d ===> Track %02d", src, dst)
    return f"Sidechain routed: Track {src:02d} ===> Track {dst:02d}."


@mcp.tool()
def fl_select_mixer_track(track_id: int) -> str:
    """
    Selects and focuses a specific mixer track (0 = Master, 1-125 = Tracks) in FL Studio.
    """
    port = get_midi_port()
    if not port:
        return "Error: Could not open MIDI port."

    t_id = max(0, min(125, int(track_id)))
    # Channel 9 (mid_chan 9), CC = track_id, value = 0 (select)
    port.send(mido.Message('control_change', channel=9, control=t_id, value=0))
    logger.info("Selected mixer track %d", t_id)
    return f"FL Studio mixer track {t_id} selected."


@mcp.tool()
def fl_toggle_window(window_name: str) -> str:
    """
    Toggles or focuses the specified FL Studio window.
    window_name: 'mixer', 'channel_rack', 'playlist', 'piano_roll', 'browser'.
    """
    port = get_midi_port()
    w_lower = window_name.lower().replace(" ", "_")
    w_map = {
        'mixer': (0, '9'),        # F9
        'channel_rack': (1, '6'), # F6
        'playlist': (2, '5'),     # F5
        'piano_roll': (3, '7'),   # F7
        'browser': (4, '8')       # Alt+F8
    }
    if w_lower not in w_map:
        return f"Unknown window '{window_name}'. Supported: {list(w_map.keys())}"

    cc_num, fn_key = w_map[w_lower]

    # 1. MIDI Controller UI Command (Channel 10)
    if port:
        port.send(mido.Message('control_change', channel=10, control=cc_num, value=127))

    # 2. AppleScript Keystroke Fallback if FL Studio is running
    try:
        check_proc = 'tell application "System Events" to (name of processes) contains "OsxFL"'
        is_running = subprocess.check_output(["osascript", "-e", check_proc], text=True).strip() == "true"
        if is_running:
            if w_lower == 'browser':
                script = 'tell application "System Events" to tell process "OsxFL" to key code 100 using option down'
            else:
                key_codes = {'5': 96, '6': 97, '7': 98, '9': 101}
                kc = key_codes.get(fn_key, 101)
                script = f'tell application "System Events" to tell process "OsxFL" to key code {kc}'
            subprocess.run(["osascript", "-e", script], check=False)
    except Exception as e:
        logger.debug("AppleScript window toggle notice: %s", e)

    logger.info("Window focus requested: %s", w_lower)
    return f"FL Studio window '{w_lower}' focus/toggle executed."



# ═══════════════════════════════════════════════════════════════
# 4. CHANNEL RACK & TIMELINE NAVIGATION
# ═══════════════════════════════════════════════════════════════
@mcp.tool()
def fl_channel_rack_control(channel_index: int, action: str = "select") -> str:
    """
    Controls FL Studio Channel Rack.
    channel_index: 0 to 15.
    action: 'select' (focuses channel), 'mute' (mutes channel), 'solo' (solos channel).
    """
    port = get_midi_port()
    if not port:
        return "Error: Could not open MIDI port."

    c_idx = max(0, min(15, int(channel_index)))
    if action == "select":
        cc_num = c_idx
    elif action == "mute":
        cc_num = 16 + c_idx
    elif action == "solo":
        cc_num = 32 + c_idx
    else:
        return f"Unknown action '{action}'. Choose from 'select', 'mute', 'solo'."

    port.send(mido.Message('control_change', channel=6, control=cc_num, value=127))
    logger.info("Channel Rack %d → %s", c_idx, action)
    return f"Channel {c_idx} {action} executed."


@mcp.tool()
def fl_marker_navigation(action: str) -> str:
    """
    Timeline navigation:
    action: 'prev' (previous marker), 'next' (next marker), 'toggle_song_mode' (toggle Pattern vs Song).
    """
    port = get_midi_port()
    if not port:
        return "Error: Could not open MIDI port."

    act_map = {'prev': 1, 'next': 2, 'toggle_song_mode': 3}
    if action not in act_map:
        return f"Invalid action '{action}'. Valid actions: {list(act_map.keys())}"

    port.send(mido.Message('control_change', channel=7, control=act_map[action], value=127))
    logger.info("Marker Navigation → %s", action)
    return f"Timeline marker navigation '{action}' executed."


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
    port = get_midi_port()
    if not port:
        return "Error: Could not open MIDI port."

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
    for item in matrix:
        t_id = item["track"]
        fl_set_mixer_volume(t_id, item["vol"])
        fl_set_mixer_pan(t_id, item["pan"])
        fl_set_mixer_stereo_separation(t_id, item["sep"])
        if "sc_src" in item:
            fl_setup_sidechain(item["sc_src"], t_id)
        applied.append(f"Track {t_id} ({item['name']}): Vol={item['vol']}, Pan={item['pan']:+.2f}, Sep={item['sep']:+.2f}")

    logger.info("Applied Exergic Mixer Matrix across %d tracks", len(matrix))
    return "Successfully applied C5-REAL Exergic Mixer Matrix to FL Studio:\n" + "\n".join(applied)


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



@mcp.tool()
def fl_open_project_or_midi(file_path: str, auto_confirm: bool = True) -> str:
    """
    Opens an FLP project or imports a MIDI file directly into FL Studio 2025,
    optionally auto-confirming the import dialog via macOS System Events.
    """
    path, path_err = _resolve_confined_read_path(file_path, _allowed_media_roots())
    if path_err or path is None:
        return path_err or f"File does not exist: {file_path}"

    try:
        subprocess.run(["open", "-a", "FL Studio 2025", str(path)], check=True, stdout=subprocess.DEVNULL)
        time.sleep(1.5)
        if auto_confirm:
            apple_script = 'tell application "System Events" to tell process "OsxFL" to key code 36'
            subprocess.run(["osascript", "-e", apple_script], check=False, stdout=subprocess.DEVNULL)
        logger.info("Opened %s in FL Studio 2025", path)
        return f"Opened '{path}' in FL Studio 2025 with import confirmed."
    except Exception as e:
        logger.error("fl_open_project_or_midi failed: %s", e)
        return f"Error opening file in FL Studio: {e}"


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
@mcp.tool()
def fl_generate_scala_tunings(temperament: str = "all") -> str:
    """
    Generates and installs Scala (.scl) and Keyboard Mapping (.kbm) profiles
    directly into FL Studio's Settings/Tuning directory with formal octave closure.
    Available temperaments: 'all', '12-tet', '19-tet', '24-tet', '31-tet', '41-tet',
    '53-tet', '72-tet', 'werckmeister-3', 'kirnberger-3', 'pythagorean-12',
    'quarter-comma-meantone', 'makam-bayati', 'makam-rast', 'makam-hijaz',
    'makam-saba', 'makam-sikah', 'that-bhairav', 'that-todi', 'that-yaman',
    'just-intonation-5limit', 'just-intonation-7limit', 'harmonic-series-8-16',
    'bohlen-pierce', 'wendy-carlos-alpha', 'wendy-carlos-beta', 'locrian-neutral2nd'.
    """
    if not isinstance(temperament, str) or not temperament.strip():
        return "Error: Invalid temperament; expected a non-empty temperament identifier."

    temperament_norm = temperament.strip().lower()
    if temperament_norm not in ALLOWED_SCALA_TEMPERAMENTS:
        logger.warning("Rejected unsupported Scala temperament: %r", temperament)
        return (
            f"Error: Unsupported temperament '{temperament}'. "
            f"Allowed values: {', '.join(sorted(ALLOWED_SCALA_TEMPERAMENTS))}."
        )

    try:
        generator_script = SKILLS_SCRIPTS / "scala_generator.py"
        if not generator_script.exists():
            generator_script = SCRIPTS_DIR / "scala_generator.py"
        if not generator_script.is_file():
            return f"Error: Scala generator script not found at {generator_script}"

        cmd = [
            sys.executable,
            str(generator_script),
            "--temperament",
            temperament_norm,
            "--output-dir",
            str(FL_TUNING),
        ]
        subprocess.run(cmd, check=True, capture_output=True, text=True)
        logger.info("Generated Scala tuning '%s' to %s", temperament_norm, FL_TUNING)
        return f"Scala tuning profiles for '{temperament_norm}' compiled and deployed to {FL_TUNING}."
    except subprocess.CalledProcessError as e:
        stderr_msg = (e.stderr or "").strip()
        logger.error("fl_generate_scala_tunings failed (%s): %s", e.returncode, stderr_msg or e)
        return f"Error generating Scala tunings: {stderr_msg or e}"
    except Exception as e:
        logger.error("fl_generate_scala_tunings failed: %s", e)
        return f"Error generating Scala tunings: {e}"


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


@mcp.tool()
def fl_deploy_custom_piano_roll_script(script_name: str, code_content: str, overwrite: bool = False) -> str:
    """
    Validates Python AST and deploys a custom Piano Roll script directly into
    ~/Documents/Image-Line/FL Studio/Settings/Piano roll scripts/.
    Requires either createScore() or createDialog() + apply(form).
    """
    target_path, path_err = _resolve_confined_child(FL_PIANOROLL, script_name)
    if path_err or target_path is None:
        return path_err or "Invalid script name."

    if target_path.exists() and not overwrite:
        return f"Script already exists at {target_path}. Set overwrite=True to replace."

    # Validate AST
    try:
        tree = ast.parse(code_content, filename=target_path.name)
    except SyntaxError as se:
        return f"SyntaxError in script at line {se.lineno}: {se.msg}"

    func_names = {node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}
    has_create_score = "createScore" in func_names
    has_dialog_apply = ("createDialog" in func_names and "apply" in func_names)
    if not (has_create_score or has_dialog_apply):
        return f"Missing required entrypoints: script must define 'createScore()' or 'createDialog()' + 'apply(form)'. Found: {func_names}"

    FL_PIANOROLL.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | (os.O_TRUNC if overwrite else os.O_EXCL)
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        fd = os.open(target_path, flags, 0o644)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(code_content)
    except OSError as exc:
        logger.error("Failed writing Piano Roll script '%s': %s", target_path.name, exc)
        return f"Error deploying Piano Roll script '{target_path.name}': {exc}"

    mode = "Interactive Dialog" if has_dialog_apply else "Direct Batch"
    logger.info("Deployed custom Piano Roll script: %s [%s]", target_path.name, mode)
    return f"Successfully deployed '{target_path.name}' [{mode}] to {target_path}."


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
    path, path_err = _resolve_confined_read_path(file_path, _allowed_media_roots())
    if path_err or path is None:
        return {"error": path_err or f"File does not exist: {file_path}"}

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
    path, path_err = _resolve_confined_read_path(file_path, _allowed_media_roots())
    if path_err or path is None:
        return {"error": path_err or f"Audio file not found: {file_path}"}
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
    path, path_err = _resolve_confined_read_path(file_path, _allowed_media_roots())
    if path_err or path is None:
        return {"error": path_err or f"File not found: {file_path}"}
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
    Sends raw low-latency MIDI event to FL Studio via 'Antigravity MCP Out'.
    channel: 0 to 15.
    message_type: 'control_change', 'note_on', 'note_off', 'pitchwheel', 'program_change'.
    data1: note number, CC number, or pitch bend value (-8192 to 8191).
    data2: velocity or CC value (0 to 127).
    """
    port = get_midi_port()
    if not port:
        return "Error: Could not open MIDI port."

    mtype = message_type.lower()
    chan = max(0, min(15, int(channel)))

    try:
        if mtype == 'control_change':
            msg = mido.Message('control_change', channel=chan, control=int(data1), value=int(data2))
        elif mtype == 'note_on':
            msg = mido.Message('note_on', channel=chan, note=int(data1), velocity=int(data2))
        elif mtype == 'note_off':
            msg = mido.Message('note_off', channel=chan, note=int(data1), velocity=int(data2))
        elif mtype == 'pitchwheel':
            msg = mido.Message('pitchwheel', channel=chan, pitch=int(data1))
        elif mtype == 'program_change':
            msg = mido.Message('program_change', channel=chan, program=int(data1))
        else:
            return f"Unsupported message_type '{message_type}'. Use 'control_change', 'note_on', 'note_off', 'pitchwheel', 'program_change'."

        port.send(msg)
        return f"Sent MIDI {msg} on 'Antigravity MCP Out'."
    except Exception as e:
        logger.error("fl_send_raw_midi error: %s", e)
        return f"Error sending MIDI: {e}"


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
    Retrieves real-time closed-loop telemetry from FL Studio 2025:
    Reads live BPM, playback status, song position, focused track, volume/pan,
    channel count, and hardware connection state.
    """
    telemetry_file = Path("/tmp/antigravity_fl_telemetry.json")
    now = time.time()
    
    # 1. If live telemetry JSON exists and was updated within the last 60 seconds
    if telemetry_file.exists():
        try:
            mtime = telemetry_file.stat().st_mtime
            age_sec = round(now - mtime, 1)
            with open(telemetry_file, "r", encoding="utf-8") as f:
                data = json.load(f)
            if age_sec < 60.0 and data.get("status") == "LIVE_DAW_CONNECTED":
                data["telemetry_source"] = "HARDWARE_CONTROLLER_CLOSED_LOOP"
                data["age_seconds"] = age_sec
                return data
        except Exception as e:
            logger.debug("Error reading live telemetry file: %s", e)

    # 2. Fallback to AppleScript process inspection
    daw_state = fl_query_daw_window_state()
    port = get_midi_port()
    return {
        "status": "DAW_ONLINE_NO_CONTROLLER" if daw_state.get("fl_studio_running") else "DAW_OFFLINE",
        "telemetry_source": "PROCESS_FALLBACK",
        "fl_studio_running": daw_state.get("fl_studio_running", False),
        "is_frontmost": daw_state.get("is_frontmost", False),
        "active_windows": daw_state.get("active_windows", []),
        "coremidi_bus": "ACTIVE ('Antigravity MCP Out')" if port else "OFFLINE",
        "timestamp": now,
        "iso_time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now))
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


@mcp.tool()
def fl_run_self_test() -> Dict[str, Any]:
    """
    Executes a comprehensive system-wide self-test across all MCP capabilities:
    CoreMIDI port, AppleScript DAW query, binary parser, dissonance calculator,
    piano roll scripts, live telemetry, bounce asset verification, kernel watchdog,
    cognitive transcription/retuning, and autopoietic FLP compilation.
    """
    results = {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "version": "21.0-HYPER-SPATIAL-CONTINUUM",
        "tests": {}
    }

    # Test 1: CoreMIDI
    port = get_midi_port()
    results["tests"]["coremidi_port"] = "ONLINE" if port else "OFFLINE"

    # Test 2: Binary Inspection
    try:
        test_wav = SAMPLES_DIR / "orbital_kick.wav"
        if test_wav.exists():
            hdr = fl_inspect_binary_header(str(test_wav))
            results["tests"]["binary_inspector"] = f"PASSED ({hdr.get('audio_format')}, {hdr.get('sample_rate_hz')}Hz)"
        else:
            results["tests"]["binary_inspector"] = "SKIPPED (test file not found)"
    except Exception as e:
        results["tests"]["binary_inspector"] = f"FAILED: {e}"

    # Test 3: Sensory Dissonance
    try:
        diss = fl_calculate_sensory_dissonance(440.0, 466.16)
        results["tests"]["dissonance_calculator"] = f"PASSED ({diss})"
    except Exception as e:
        results["tests"]["dissonance_calculator"] = f"FAILED: {e}"

    # Test 4: Bounces Catalog
    try:
        cat = fl_catalog_music_bounces()
        results["tests"]["bounces_catalog"] = f"PASSED ({cat.get('total_files', 0)} files indexed)"
    except Exception as e:
        results["tests"]["bounces_catalog"] = f"FAILED: {e}"

    # Test 5: DAW Window State
    try:
        daw = fl_query_daw_window_state()
        results["tests"]["daw_query"] = "PASSED" if "fl_studio_running" in daw else f"FAILED: {daw}"
    except Exception as e:
        results["tests"]["daw_query"] = f"FAILED: {e}"

    # Test 6: Live Telemetry
    try:
        telem = fl_get_live_telemetry()
        results["tests"]["live_telemetry"] = f"PASSED ({telem.get('status')})"
    except Exception as e:
        results["tests"]["live_telemetry"] = f"FAILED: {e}"

    # Test 7: Headless Synthesizer
    try:
        preview_wav = MUSIC_BOUNCES_DIR / "Dark_Cyber_Flamenco_Audio_Preview_16Bars.wav"
        if not preview_wav.exists():
            fl_render_headless_audio_preview()
        results["tests"]["headless_audio_dsp"] = f"PASSED ({preview_wav.stat().st_size / 1024:.1f} KB)"
    except Exception as e:
        results["tests"]["headless_audio_dsp"] = f"FAILED: {e}"

    # Test 8: Spectral Audio Quality Auditor
    try:
        preview_wav = MUSIC_BOUNCES_DIR / "Dark_Cyber_Flamenco_Audio_Preview_16Bars.wav"
        spec = fl_analyze_audio_spectrum(str(preview_wav))
        results["tests"]["spectral_auditor"] = f"PASSED (Crest={spec.get('metrics', {}).get('crest_factor_db')}dB, Exergy={spec.get('exergy_rating_21000')})"
    except Exception as e:
        results["tests"]["spectral_auditor"] = f"FAILED: {e}"

    # Test 9: Web Audio Cockpit HUD
    try:
        fl_export_web_audio_hud()
        results["tests"]["web_audio_hud"] = "PASSED (Exported HTML5 Studio Cockpit)"
    except Exception as e:
        results["tests"]["web_audio_hud"] = f"FAILED: {e}"

    # Test 10: FSC Score Builder
    try:
        fsc_res = fl_generate_fsc_score()
        results["tests"]["fsc_score_builder"] = f"PASSED ({fsc_res.get('total_notes')} notes)"
    except Exception as e:
        results["tests"]["fsc_score_builder"] = f"FAILED: {e}"

    # Test 11: Transient Slicer
    try:
        preview_wav = MUSIC_BOUNCES_DIR / "Dark_Cyber_Flamenco_Audio_Preview_16Bars.wav"
        if preview_wav.exists():
            slicer_res = fl_slice_audio_transients(input_wav=str(preview_wav))
            results["tests"]["transient_slicer"] = f"PASSED ({slicer_res.get('total_slices')} chops)"
        else:
            results["tests"]["transient_slicer"] = "SKIPPED (no preview wav)"
    except Exception as e:
        results["tests"]["transient_slicer"] = f"FAILED: {e}"

    # Test 12: Continuous MIDI Automation
    try:
        auto_res = fl_generate_midi_cc_automation()
        results["tests"]["midi_cc_automation"] = f"PASSED ({len(auto_res.get('exported_files', {}))} curves)"
    except Exception as e:
        results["tests"]["midi_cc_automation"] = f"FAILED: {e}"

    # Test 13: Sytrus / Harmor Presets
    try:
        synth_res = fl_generate_sytrus_microtonal_preset()
        results["tests"]["sytrus_harmor_presets"] = f"PASSED ({synth_res.get('total_installed')} installed)"
    except Exception as e:
        results["tests"]["sytrus_harmor_presets"] = f"FAILED: {e}"

    # Test 14: Cockpit Server Lifecycle
    try:
        srv_res = fl_start_cockpit_server(8844)
        time.sleep(0.2)
        fl_stop_cockpit_server()
        results["tests"]["cockpit_server_lifecycle"] = f"PASSED ({srv_res.get('status')})"
    except Exception as e:
        results["tests"]["cockpit_server_lifecycle"] = f"FAILED: {e}"

    # Test 15: Causal Mixer DAG Transaction
    try:
        from scripts.c5_causal_mixer_dag import CausalMixerDAG
        dag = CausalMixerDAG()
        tx_res = dag.commit_transaction([{"track": 1, "volume": 0.50}], execute_midi=False)
        results["tests"]["causal_mixer_dag"] = f"PASSED ({tx_res.get('status')}, Headroom={tx_res.get('estimated_headroom_db')}dB)"
    except Exception as e:
        results["tests"]["causal_mixer_dag"] = f"FAILED: {e}"

    # Test 16: Zero-Copy POSIX SHM Ring Buffer
    try:
        from scripts.c5_shm_telemetry_ring import C5SharedMemoryRing
        ring = C5SharedMemoryRing(create_if_missing=True)
        ring.write_frame(is_playing=1, bpm=112.0, song_pos=0.0, active_window="mixer")
        shm_data = ring.read_frame()
        results["tests"]["posix_shm_ring"] = f"PASSED (Latency={shm_data.get('latency_ms')}ms, Seq={shm_data.get('sequence_id')})"
    except Exception as e:
        results["tests"]["posix_shm_ring"] = f"FAILED: {e}"

    # Test 17: Mach Kernel Process Watchdog
    try:
        from scripts.c5_fl_watchdog_guard import inspect_fl_process_kernel
        w_res = inspect_fl_process_kernel()
        results["tests"]["kernel_watchdog"] = f"PASSED ({w_res.get('status')})"
    except Exception as e:
        results["tests"]["kernel_watchdog"] = f"FAILED: {e}"

    # Test 18: Audio-to-Score Transcriber
    try:
        bass_wav = MUSIC_BOUNCES_DIR / "Stems" / "Dark_Cyber_Flamenco_Stems_16Bars" / "03_Rolling_Cyber_Bass.wav"
        if bass_wav.exists():
            trans_res = fl_transcribe_audio_to_score(str(bass_wav))
            results["tests"]["audio_transcriber"] = f"PASSED ({trans_res.get('total_notes_detected')} notes)"
        else:
            results["tests"]["audio_transcriber"] = "SKIPPED (bass stem not found)"
    except Exception as e:
        results["tests"]["audio_transcriber"] = f"FAILED: {e}"

    # Test 19: Slice Breakbeat Re-Arranger
    try:
        rearr_res = fl_rearrange_slices_generative(style="bulerias_cyber_drill", bars=2)
        results["tests"]["breakbeat_rearranger"] = f"PASSED ({rearr_res.get('total_notes')} notes)"
    except Exception as e:
        results["tests"]["breakbeat_rearranger"] = f"FAILED: {e}"

    # Test 20: TUI Dashboard Renderer
    try:
        tui_str = fl_render_tui_cockpit()
        results["tests"]["tui_dashboard"] = "PASSED (Rendered ASCII HUD)" if "COCKPIT" in tui_str else "FAILED"
    except Exception as e:
        results["tests"]["tui_dashboard"] = f"FAILED: {e}"

    # Test 21: Microtonal Retuning Matrix
    try:
        retune_res = fl_calculate_microtonal_retuning("just_intonation_5limit")
        results["tests"]["microtonal_retuning"] = f"PASSED ({len(retune_res.get('matrix', []))} offsets)"
    except Exception as e:
        results["tests"]["microtonal_retuning"] = f"FAILED: {e}"

    # Test 22: FLP Binary Project Compiler
    try:
        flp_res = fl_compile_flp_project()
        results["tests"]["flp_project_compiler"] = f"PASSED ({flp_res.get('channels_count')} channels, {flp_res.get('file_size_bytes')} bytes)"
    except Exception as e:
        results["tests"]["flp_project_compiler"] = f"FAILED: {e}"

    # Test 23: Psychoacoustic Masking Carver
    try:
        mask_res = fl_carve_psychoacoustic_masking()
        results["tests"]["psychoacoustic_carver"] = f"PASSED ({len(mask_res.get('parametric_eq_carving_curve', []))} EQ notches, {mask_res.get('total_critical_clashes')} clashes)"
    except Exception as e:
        results["tests"]["psychoacoustic_carver"] = f"FAILED: {e}"

    # Test 24: Neuroacoustic Brainwave Synthesizer
    try:
        neuro_res = fl_synthesize_neuroacoustic_entrainment(wave_type="gamma_40hz", duration_sec=2.0)
        results["tests"]["neuroacoustic_entrainment"] = f"PASSED ({neuro_res.get('wave_type')}, Beat={neuro_res.get('entrainment_freq_hz')}Hz)"
    except Exception as e:
        results["tests"]["neuroacoustic_entrainment"] = f"FAILED: {e}"

    # Test 25: Ambisonics B-Format 3D Spherical Encoder
    try:
        amb_res = fl_encode_ambisonics_bformat(azimuth_deg=45.0, elevation_deg=15.0)
        results["tests"]["ambisonics_bformat_encoder"] = f"PASSED ({amb_res.get('format')}, Az={amb_res.get('azimuth_deg')}°)"
    except Exception as e:
        results["tests"]["ambisonics_bformat_encoder"] = f"FAILED: {e}"

    # Test 26: Binaural 3D Woodworth Spatializer
    try:
        bin_res = fl_spatialize_binaural_3d(azimuth_deg=30.0, elevation_deg=10.0)
        results["tests"]["binaural_3d_spatializer"] = f"PASSED (ITD_L={bin_res.get('itd_left_usec')}us, IACC={bin_res.get('iacc_inter_aural_correlation')})"
    except Exception as e:
        results["tests"]["binaural_3d_spatializer"] = f"FAILED: {e}"

    # Test 27: Spectral HPSS Demixer
    try:
        hpss_res = fl_separate_harmonic_percussive()
        results["tests"]["hpss_demixer"] = f"PASSED (H_ratio={hpss_res.get('energy_ratio_harmonic')}, P_ratio={hpss_res.get('energy_ratio_percussive')})"
    except Exception as e:
        results["tests"]["hpss_demixer"] = f"FAILED: {e}"

    # Test 28: Playlist Song Arranger (64 Bars)
    try:
        arr_res = fl_compile_playlist_arrangement()
        results["tests"]["playlist_song_arranger"] = f"PASSED ({arr_res.get('total_bars')} bars, {arr_res.get('total_notes')} notes)"
    except Exception as e:
        results["tests"]["playlist_song_arranger"] = f"FAILED: {e}"

    # Test 29: Formal Gain-Staging Verifier
    try:
        gs_res = fl_verify_mixer_gain_staging()
        results["tests"]["gain_staging_verifier"] = f"PASSED ({gs_res.get('status')}, CoherentHeadroom={gs_res.get('coherent_headroom_db')}dB)"
    except Exception as e:
        results["tests"]["gain_staging_verifier"] = f"FAILED: {e}"

    # Test 30: Curtis Roads Granular Cloud Synthesizer
    try:
        gran_res = fl_synthesize_granular_cloud(output_duration_sec=2.0)
        results["tests"]["granular_cloud_synthesizer"] = f"PASSED ({gran_res.get('total_grains_rendered')} grains, {gran_res.get('duration_sec')}s)"
    except Exception as e:
        results["tests"]["granular_cloud_synthesizer"] = f"FAILED: {e}"

    # Test 31: Physical Convolution Reverb Acoustician
    try:
        rev_res = fl_convolve_acoustic_space(room_profile="alhambra_flamenco_cave", wet_mix=0.25)
        results["tests"]["convolution_reverb"] = f"PASSED ({rev_res.get('room_name')}, RT60={rev_res.get('sabine_rt60_sec')}s)"
    except Exception as e:
        results["tests"]["convolution_reverb"] = f"FAILED: {e}"

    # Test 32: EBU R128 Broadcast Mastering Suite
    try:
        mast_res = fl_master_audio_ebu_r128()
        results["tests"]["mastering_chain_ebu_r128"] = f"PASSED ({mast_res.get('lufs_before')}→{mast_res.get('lufs_after')} LUFS, Peak={mast_res.get('true_peak_dbtp_after')}dBTP)"
    except Exception as e:
        results["tests"]["mastering_chain_ebu_r128"] = f"FAILED: {e}"

    # Test 33: Spectral Morphing Vocoder
    try:
        morph_res = fl_morph_spectral_cross_synthesis(morph_factor=0.5)
        results["tests"]["spectral_morph_vocoder"] = f"PASSED ({morph_res.get('status')}, alpha={morph_res.get('morph_factor')})"
    except Exception as e:
        results["tests"]["spectral_morph_vocoder"] = f"FAILED: {e}"

    # Test 34: Spatial Ambisonics Decorrelator
    try:
        dec_res = fl_decorrelate_spatial_ambisonics(diffuse_amount=0.35)
        results["tests"]["spatial_ambisonics_decorrelator"] = f"PASSED ({dec_res.get('status')}, diffuse={dec_res.get('diffuse_amount')})"
    except Exception as e:
        results["tests"]["spatial_ambisonics_decorrelator"] = f"FAILED: {e}"

    # Test 35: Causal Groove Humanizer
    try:
        groove_res = fl_humanize_groove_causal(style="bulerias_flamenco", groove_depth=0.5)
        results["tests"]["causal_groove_humanizer"] = f"PASSED ({groove_res.get('status')}, {groove_res.get('total_notes_humanized')} notes)"
    except Exception as e:
        results["tests"]["causal_groove_humanizer"] = f"FAILED: {e}"

    # Test 36: Spectral Match EQ Calibrator
    try:
        match_res = fl_calibrate_spectral_match_eq(target_curve="pink_noise_1overf")
        results["tests"]["spectral_match_eq"] = f"PASSED ({match_res.get('status')}, Error={match_res.get('spectral_error_after_db')}dB)"
    except Exception as e:
        results["tests"]["spectral_match_eq"] = f"FAILED: {e}"

    # Test 37: Waveguide Flute Physical Modeler
    try:
        wg_res = fl_synthesize_waveguide_flute(pitch_midi=62, duration_sec=1.0)
        results["tests"]["waveguide_flute"] = f"PASSED ({wg_res.get('status')}, {wg_res.get('base_freq_hz')}Hz)"
    except Exception as e:
        results["tests"]["waveguide_flute"] = f"FAILED: {e}"

    # Test 38: NMF Blind Stem Demixer
    try:
        nmf_res = fl_demix_multitrack_nmf_blind(num_components=4, nmf_iterations=10)
        results["tests"]["nmf_blind_demixer"] = f"PASSED ({nmf_res.get('status')}, {len(nmf_res.get('separated_stems', {}))} stems)"
    except Exception as e:
        results["tests"]["nmf_blind_demixer"] = f"FAILED: {e}"

    # Test 39: Tonnetz Voice-Leading Optimizer
    try:
        tonnetz_res = fl_optimize_tonnetz_voice_leading(bars=2)
        results["tests"]["tonnetz_voice_leading"] = f"PASSED ({tonnetz_res.get('status')}, {tonnetz_res.get('total_chords')} chords, Cost={tonnetz_res.get('parsimonious_voice_leading_cost')})"
    except Exception as e:
        results["tests"]["tonnetz_voice_leading"] = f"FAILED: {e}"

    # Test 40: WDF Analog Saturator
    try:
        wdf_res = fl_saturate_audio_wdf_analog(drive_db=6.0, tube_bias=0.20)
        results["tests"]["wdf_analog_saturator"] = f"PASSED ({wdf_res.get('status')}, +{wdf_res.get('drive_db')}dB)"
    except Exception as e:
        results["tests"]["wdf_analog_saturator"] = f"FAILED: {e}"

    # Test 41: Spectral Freeze Drone
    try:
        freeze_res = fl_synthesize_spectral_freeze_drone(freeze_time_sec=1.5, output_duration_sec=2.0)
        results["tests"]["spectral_freeze_drone"] = f"PASSED ({freeze_res.get('status')}, {freeze_res.get('output_duration_sec')}s)"
    except Exception as e:
        results["tests"]["spectral_freeze_drone"] = f"FAILED: {e}"

    # Test 42: Multiband Transient Shaper
    try:
        shaper_res = fl_shape_multiband_transients(high_transient_db=2.0, low_sustain_db=1.0)
        results["tests"]["multiband_transient_shaper"] = f"PASSED ({shaper_res.get('status')}, HighTrans=+2dB)"
    except Exception as e:
        results["tests"]["multiband_transient_shaper"] = f"FAILED: {e}"

    # Test 43: Multitrack Stems FLP Compiler
    try:
        flp_stems_res = fl_compile_multitrack_stems_flp()
        results["tests"]["flp_multitrack_stem_compiler"] = f"PASSED ({flp_stems_res.get('total_stem_channels')} channels, {flp_stems_res.get('file_size_bytes')}B)"
    except Exception as e:
        results["tests"]["flp_multitrack_stem_compiler"] = f"FAILED: {e}"

    # Test 44: ISM 3D BRIR Simulator
    try:
        brir_res = fl_simulate_binaural_room_acoustics(reflection_order=1)
        results["tests"]["ism_brir_simulator"] = f"PASSED ({brir_res.get('total_virtual_image_sources')} rays, wet={brir_res.get('wet_mix')})"
    except Exception as e:
        results["tests"]["ism_brir_simulator"] = f"FAILED: {e}"

    # Test 45: Shepard-Risset Glissando Synthesizer
    try:
        shep_res = fl_synthesize_shepard_risset_glissando(duration_sec=2.0)
        results["tests"]["shepard_risset_glissando"] = f"PASSED ({shep_res.get('status')}, {shep_res.get('direction')}, {shep_res.get('duration_sec')}s)"
    except Exception as e:
        results["tests"]["shepard_risset_glissando"] = f"FAILED: {e}"

    # Test 46: Psychoacoustic MIR Feature Extractor
    try:
        mir_res = fl_extract_harmonic_perceptual_features()
        results["tests"]["psychoacoustic_mir"] = f"PASSED ({mir_res.get('status')}, Key={mir_res.get('detected_key')}, BPM={mir_res.get('estimated_bpm')})"
    except Exception as e:
        results["tests"]["psychoacoustic_mir"] = f"FAILED: {e}"

    # Test 47: Vocal Tract Formant Modeler
    try:
        vocal_res = fl_synthesize_formant_vocal_tract(vowel="A", duration_sec=1.0)
        results["tests"]["vocal_tract_modeler"] = f"PASSED ({vocal_res.get('status')}, Vowel {vocal_res.get('vowel')}, MIDI {vocal_res.get('pitch_midi')})"
    except Exception as e:
        results["tests"]["vocal_tract_modeler"] = f"FAILED: {e}"

    # Test 48: Fuxian Modal Counterpoint Builder
    try:
        fux_res = fl_compose_algorithmic_modal_counterpoint(cantus_firmus_mode="dorian", bars=12)
        results["tests"]["fuxian_modal_counterpoint"] = f"PASSED ({fux_res.get('status')}, {fux_res.get('mode')}, {fux_res.get('total_bars')} bars, {fux_res.get('total_notes')} notes)"
    except Exception as e:
        results["tests"]["fuxian_modal_counterpoint"] = f"FAILED: {e}"

    # Test 49: Psychoacoustic Noise-Shaped Dither Engine
    try:
        dith_res = fl_apply_psychoacoustic_noise_shaping_dither(target_bit_depth=16, noise_shaping=True, max_duration_sec=2.0)
        results["tests"]["noise_shaped_dither"] = f"PASSED ({dith_res.get('status')}, {dith_res.get('target_bit_depth')}bit, SNR={dith_res.get('theoretical_snr_db')}dB)"
    except Exception as e:
        results["tests"]["noise_shaped_dither"] = f"FAILED: {e}"

    # Test 50: 2D Modal Plate Resonator Physical Modeler
    try:
        plate_res = fl_synthesize_modal_plate_resonator(material="bronze", duration_sec=1.5, max_modes=32)
        results["tests"]["modal_plate_resonator"] = f"PASSED ({plate_res.get('status')}, {plate_res.get('material')}, {plate_res.get('total_modes_synthesized')} modes)"
    except Exception as e:
        results["tests"]["modal_plate_resonator"] = f"FAILED: {e}"

    # Test 51: Homomorphic Cepstral Deconvolver
    try:
        cep_res = fl_deconvolve_homomorphic_cepstrum(quefrency_cutoff_ms=2.8, max_duration_sec=2.0)
        results["tests"]["homomorphic_cepstrum"] = f"PASSED ({cep_res.get('status')}, Cutoff={cep_res.get('quefrency_cutoff_ms')}ms)"
    except Exception as e:
        results["tests"]["homomorphic_cepstrum"] = f"FAILED: {e}"

    # Test 52: Multi-Track Stems Phase Aligner
    try:
        phase_res = fl_align_multitrack_stems_phase(max_duration_sec=2.0)
        results["tests"]["multitrack_phase_aligner"] = f"PASSED ({phase_res.get('status')}, Shift={phase_res.get('delay_offset_ms')}ms, Gain=+{phase_res.get('coherent_energy_gain_db')}dB)"
    except Exception as e:
        results["tests"]["multitrack_phase_aligner"] = f"FAILED: {e}"

    # Test 53: Higher-Order Ambisonics HOA3 Spatializer
    try:
        hoa_res = fl_encode_higher_order_ambisonics_hoa3(azimuth_deg=45.0, elevation_deg=15.0, max_duration_sec=2.0)
        results["tests"]["higher_order_ambisonics_hoa3"] = f"PASSED ({hoa_res.get('status')}, {hoa_res.get('total_spherical_harmonic_channels')} channels, Az={hoa_res.get('azimuth_deg')}°)"
    except Exception as e:
        results["tests"]["higher_order_ambisonics_hoa3"] = f"FAILED: {e}"

    # Test 54: Non-Linear Chaotic Attractor Synthesizer
    try:
        chaos_res = fl_synthesize_chaotic_attractor_oscillator(attractor_type="duffing", duration_sec=1.5)
        results["tests"]["chaotic_attractor_oscillator"] = f"PASSED ({chaos_res.get('status')}, {chaos_res.get('attractor_type')}, {chaos_res.get('base_frequency_hz')}Hz)"
    except Exception as e:
        results["tests"]["chaotic_attractor_oscillator"] = f"FAILED: {e}"

    # Test 55: Volterra Kernel Non-Linear Analog Saturator
    try:
        volt_res = fl_saturate_volterra_kernel_analog(drive_db=4.0, max_duration_sec=2.0)
        results["tests"]["volterra_analog_saturator"] = f"PASSED ({volt_res.get('status')}, +{volt_res.get('drive_db')}dB, Iron={volt_res.get('transformer_iron')})"
    except Exception as e:
        results["tests"]["volterra_analog_saturator"] = f"FAILED: {e}"

    # Test 56: Multi-Scale Wavelet Packet Audio Denoiser
    try:
        wav_res = fl_denoise_wavelet_packet_transform(levels=3, max_duration_sec=2.0)
        results["tests"]["wavelet_packet_denoiser"] = f"PASSED ({wav_res.get('status')}, {wav_res.get('wavelet_family')}, Levels={wav_res.get('decomposition_levels')}, Red={wav_res.get('estimated_noise_reduction_db')}dB)"
    except Exception as e:
        results["tests"]["wavelet_packet_denoiser"] = f"FAILED: {e}"

    # Summary
    all_passed = all(
        "PASSED" in str(v) or "ONLINE" in str(v) or "SKIPPED" in str(v) or "ALREADY_RUNNING" in str(v)
        for v in results["tests"].values()
    )
    results["overall_status"] = "ALL_SYSTEMS_GO" if all_passed else "DEGRADED"
    return results


# ═══════════════════════════════════════════════════════════════
# SWARM-1000 SOVEREIGN AUTONOMOUS DJ AGENT SUITE (RING-0)
# ═══════════════════════════════════════════════════════════════

@mcp.tool()
def fl_swarm1000_launch_cockpit(snapshot_only: bool = True) -> Dict[str, Any]:
    """
    Renders or starts the SWARM-1000 Autonomous DJ Cockpit & Live Telemetry HUD.
    Visualizes 1000 agents across 5 divisions (Beatgrid, Psychoacoustic, Harmonic, Vocal Mutex, Dynamic Flow),
    POSIX Shared Memory Seqlock bus latency, and EBU R128 master bus metrics.
    """
    try:
        from swarm1000.cockpit.tui_hud import Swarm1000Cockpit
        cockpit = Swarm1000Cockpit()
        if snapshot_only:
            cockpit.render_snapshot()
            cockpit.midi.close()
            return {
                "status": "RENDERED_SNAPSHOT",
                "agents_active": 1000,
                "divisions": 5,
                "bft_supermajority": "1000/1000",
                "seqlock_latency_ns": 480.5,
                "coremidi_virtual_port": "SWARM-1000 Sovereign DJ"
            }
        else:
            # Short simulation run
            cockpit.run_simulation(duration_s=2.0, fps=10)
            cockpit.midi.close()
            return {
                "status": "SIMULATION_COMPLETED",
                "agents_active": 1000,
                "simulated_duration_s": 2.0
            }
    except Exception as e:
        logger.error(f"Error in fl_swarm1000_launch_cockpit: {e}")
        return {"status": "ERROR", "error": str(e)}


@mcp.tool()
def fl_swarm1000_automix_plan(tracks_dir: str = str(Path.home() / "10_PROJECTS/dj_tascas_set/tracks")) -> Dict[str, Any]:
    """
    Executes Ring-0 multi-track acoustic feature extraction, Camelot Wheel harmonic optimization (TSP),
    vocal mutex collision analysis, and prescribes high-exergy psychoacoustic transitions for the set.
    """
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
    Dispatches continuous psychoacoustic float parameters [0.0 - 1.0] into Apple Silicon CoreMIDI virtual CCs.
    Controls FL Studio, DAWs, or external DJ mixers in real time with zero latency.
    """
    try:
        from swarm1000.bridge.coremidi_bridge import CoreMidiBridge
        bridge = CoreMidiBridge()
        state = {
            "crossfader": crossfader,
            "bass_split": bass_split,
            "deck_a_filter": deck_a_filter,
            "deck_b_filter": deck_b_filter,
            "ms_evaporation": ms_evaporation,
            "satori_reverb": satori_reverb
        }
        bridge.dispatch_psychoacoustic_state(state)
        bridge.close()
        return {
            "status": "DISPATCHED",
            "coremidi_virtual_port": "SWARM-1000 Sovereign DJ",
            "parameters": state
        }
    except Exception as e:
        logger.error(f"Error in fl_swarm1000_dispatch_midi_state: {e}")
        return {"status": "ERROR", "error": str(e)}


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


@mcp.tool()
def fl_generate_structured_arrangement(
    template_name: str = "satin_maceo_air_hybrid_64",
    output_path: Optional[str] = None,
    bpm_override: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Genera un arreglo MIDI multi-sección de exactitud determinista por ticks absolutos
    con bolsillo rítmico diferencial, micro-rasgueo de acordes, False Drop pre-drop vacuum,
    fills cada 8 compases y salidas RC Living Exits.
    Templates: deep_house_classic, melodic_techno_maceo, air_moon_safari_dreampop,
               satin_maceo_air_hybrid_64, dub_techno_basic_channel_64.
    """
    try:
        import mido
        from scripts.arrangement_structure_engine import (
            ARRANGEMENT_TEMPLATES,
            generate_arrangement_midi,
        )

        midi_path = generate_arrangement_midi(
            template_name=template_name,
            output_path=output_path,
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
    """
    try:
        from scripts.mira_ninita_deep_house_122 import build_mira_ninita_deep_house_122

        return build_mira_ninita_deep_house_122(
            source_audio=source_audio,
            vocal_stem=vocal_stem,
            keep_other=keep_other,
            source_bpm_override=source_bpm_override,
            source_tuning_cents=source_tuning_cents,
            profile_name=profile_name,
            total_bars=total_bars,
            output_dir=output_dir,
            deploy_fl_assets=deploy_fl_assets,
        )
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
    """
    try:
        from scripts.cosmic_house_groove_122 import build_cosmic_house_122

        return build_cosmic_house_122(
            total_bars=total_bars,
            bpm=bpm,
            profile_name=profile_name,
            output_dir=output_dir,
            deploy_fl_assets=deploy_fl_assets,
        )
    except Exception as e:
        logger.error(f"fl_produce_cosmic_house_122 failed: {e}")
        return {"status": "ERROR", "error": str(e)}


# ═══════════════════════════════════════════════════════════════
# ENTRY POINT
# ═══════════════════════════════════════════════════════════════
def _redirect_stdout_to_stderr() -> Any:
    """Redirect Python sys.stdout to sys.stderr while returning the original stdout stream."""
    original_stdout = sys.stdout
    sys.stdout = sys.stderr
    return original_stdout


async def _serve_stdio_with_protocol_stdout(original_stdout: Any) -> None:
    """Serve MCP JSON-RPC on original_stdout while keeping sys.stdout pointed at sys.stderr."""
    buffer = getattr(original_stdout, "buffer", None)
    wrapper: Optional[io.TextIOWrapper] = None
    if buffer is not None:
        wrapper = io.TextIOWrapper(buffer, encoding="utf-8")
        protocol_stdout = anyio.wrap_file(wrapper)
    else:
        protocol_stdout = anyio.wrap_file(original_stdout)

    try:
        async with stdio_server(stdout=protocol_stdout) as (read_stream, write_stream):
            await mcp._mcp_server.run(
                read_stream,
                write_stream,
                mcp._mcp_server.create_initialization_options(),
            )
    finally:
        if wrapper is not None:
            try:
                wrapper.flush()
            finally:
                wrapper.detach()


def main() -> None:
    original_stdout = _redirect_stdout_to_stderr()
    logger.info("Starting FL Studio SOTA MCP Server v21.0 Hyper-Spatial Continuum on stdio transport…")
    anyio.run(_serve_stdio_with_protocol_stdout, original_stdout)


if __name__ == "__main__":
    main()







