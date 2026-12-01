# FL Studio Native MCP Server & Telemetry Bridge

> **Model Context Protocol (FastMCP) server that controls FL Studio through a verified SysEx request/ACK bridge, plus offline MIDI/audio generators.**

[![CI](https://github.com/borjamoskv/flstudio-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/borjamoskv/flstudio-mcp/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue?style=flat-square)](./LICENSE)
[![Python](https://img.shields.io/badge/Python-3.10%2B-orange?style=flat-square)](./pyproject.toml)

The principle: a command only counts as done when FL Studio confirms it. Sending
a MIDI message is not evidence. Every result carries one canonical state:
`PASS_VERIFIED`, `FAIL`, `BLOCKED`, `UNSUPPORTED`, `SIMULATED` or `NOT_TESTED`.

---

## ⚡ Quickstart & Installation

```bash
git clone https://github.com/borjamoskv/flstudio-mcp.git
cd flstudio-mcp
python3 -m pip install -e ".[midi,audio]"   # midi = python-rtmidi (real virtual port)
# optional: ".[analysis]" adds librosa for the organic-stem (vocal/Demucs) mode
python3 mcp_server.py                        # stdio transport
```

Then copy `hardware/device_Antigravity_MCP.py` into
`Documents/Image-Line/FL Studio/Settings/Hardware/AntigravityMCP/` and enable it
for the **Antigravity MCP Out** input in *Options → MIDI Settings*.

### MCP client configuration (`mcp.json`)

```json
{
  "mcpServers": {
    "flstudio": {
      "command": "python3",
      "args": ["/path/to/flstudio-mcp/mcp_server.py"]
    }
  }
}
```

---

## 🧬 Architecture & Signal Flow

```mermaid
flowchart TD
    A["MCP client<br/>stdio JSON-RPC"] --> B["mcp_server.py<br/>PathGuard + truth gate"]
    B -- "SysEx F0 7D 'AG' op session request payload F7" --> C["Virtual MIDI port<br/>Antigravity MCP Out"]
    C --> D["FL Studio: device_Antigravity_MCP.py<br/>FL API call + read-back"]
    D -- "ACK JSON (0600) in ~/.antigravity_mcp/acks" --> B
    D -- "telemetry.json (session-bound, fresh < 3 s)" --> B
```

* `antigravity_protocol.py` — wire format (shared constants, checked against the FL script in CI).
* `antigravity_bridge.py` — port lifecycle (reconnect, deterministic close), request ids, ACK wait + timeout, telemetry validation.
* `antigravity_security.py` — PathGuard (separate read/write/exec roots, traversal/symlink/TOCTOU-safe, never overwrites), strict validators, private runtime dir.
* `antigravity_truth.py` — canonical states, artifact verification, acoustic audit (clipping, true peak, LUFS, duration).

---

## 🛠️ FL Studio control tools (verified by read-back)

| Tool | What FL confirms |
| :--- | :--- |
| `fl_handshake` | FL version (`ui.getVersion`), API version (`general.getVersion`), script version |
| `fl_read_daw_state` | tempo, transport, project title, changed flag, track/channel counts |
| `fl_set_tempo` | `REC_Tempo` write, `mixer.getCurrentTempo` read-back (10–522 BPM, out of range is rejected) |
| `fl_set_mixer_volume` | fader (`volume`, FL scale: 0.8 = 0 dB) or `volume_db` via FL's own curve |
| `fl_set_mixer_pan` / `fl_set_mixer_stereo_separation` | value read back from the mixer |
| `fl_mute_track` / `fl_solo_track` | `isTrackMuted` / `isTrackSolo` |
| `fl_setup_sidechain` | full routing-matrix diff: exactly one route changed, no spurious routes |
| `fl_select_mixer_track`, `fl_toggle_window`, `fl_marker_navigation`, `fl_channel_rack_control`, `fl_transport_control` | state read back after each action (undo = `undoUp`, redo = `undoDown`) |
| `fl_get_live_telemetry` | accepted only if private, from this session and fresh |
| `fl_run_self_test` | per-subsystem canonical states; `ALL_SYSTEMS_GO` only with verified evidence |

The server exposes 100 tools in total; the rest are offline MIDI/audio
generators. Their audio outputs are audited (clipping / true peak) by the
self-test, which reports any failure instead of hiding it.

---

## 🔐 Security boundary

| Variable | Effect |
| :--- | :--- |
| `ANTIGRAVITY_BOUNCES_DIR` | output root (default `~/Music/FL Studio Bounces`) |
| `ANTIGRAVITY_READ_ROOTS` / `ANTIGRAVITY_WRITE_ROOTS` | extra allowed roots (`os.pathsep`-separated) |
| `ANTIGRAVITY_ALLOW_SCRIPT_DEPLOY=1` | enables Piano Roll script deployment (privileged: runs inside FL; AST checks are not a sandbox) |
| `ANTIGRAVITY_RUNTIME_DIR` | private ACK/telemetry dir (default `~/.antigravity_mcp`, must be 0700) |
| `ANTIGRAVITY_MIDI_PORT` | open an existing port (e.g. loopMIDI on Windows) instead of a virtual one |
| `ANTIGRAVITY_ACK_TIMEOUT` | seconds to wait for FL's ACK (default 2.0) |

Tool outputs are never overwritten; relative paths resolve inside the bounces dir.

---

## ✅ Validation

```bash
ruff check . -q
python3 -m pytest -q          # hermetic: simulated FL host, temp HOME, no repo writes
python3 scripts/acceptance_gate_fl2026.py --scratch-track 100   # real FL Studio 2026 session
```

Unit tests use a simulated FL host (`tests/fl_sim.py`); they prove the logic,
not the integration. Only the acceptance gate, run against a live FL Studio,
produces `PASS_VERIFIED` evidence for the bridge.

---

## 🛡️ License & Security

Released under the **MIT License** (see [`LICENSE`](./LICENSE)). Generated audio
must pass the pre-human acoustic audit defined in [`AGENTS.md`](./AGENTS.md).
