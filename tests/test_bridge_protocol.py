"""Bridge protocol, ACK semantics, hardware failures and telemetry (P1/P2).

All FL behaviour here is SIMULATED (tests/fl_sim.py). These tests prove the
server-side logic and the device script's control flow, not real FL Studio.
"""

from __future__ import annotations

import ast
import json
import os
import time
from pathlib import Path

import mido
import pytest

import antigravity_bridge
import antigravity_protocol as proto
import mcp_server
from antigravity_bridge import FLBridge
from antigravity_truth import Status
from fl_sim import DEVICE_SCRIPT, FakePort, SimulatedFL


# ── protocol ────────────────────────────────────────────────────────────
def test_frame_roundtrip_and_7bit():
    frame = proto.build_frame(proto.OP_MIXER_PAN, 0x0ABCDEF, 0x1FFFFF, [1, 2, 3])
    assert all(0 <= b <= 0x7F for b in frame)
    assert proto.parse_frame([0xF0, *frame, 0xF7]) == (proto.OP_MIXER_PAN, 0x0ABCDEF, 0x1FFFFF, [1, 2, 3])
    with pytest.raises(ValueError):
        proto.build_frame(1, 0, 0, [0x80])
    with pytest.raises(ValueError):
        proto.enc_u(1 << 21, 3)


def test_signed_unit_centre_is_exact():
    v = proto.dec_u(proto.enc_signed_unit(0.0), 0, 3)
    assert v / proto.SCALE - 1.0 == 0.0


def _module_constants(path: Path) -> dict:
    out = {}
    for node in ast.parse(path.read_text()).body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            try:
                out[node.targets[0].id] = ast.literal_eval(node.value)
            except ValueError:
                pass
    return out


def test_device_script_constants_match_protocol():
    dev = _module_constants(DEVICE_SCRIPT)
    for name in [n for n in dir(proto) if n.startswith("OP_")] + ["HEADER", "PROTOCOL_VERSION", "SCALE"]:
        assert dev[name] == getattr(proto, name), name


# ── ACK semantics ───────────────────────────────────────────────────────
def test_sent_without_ack_is_blocked_not_success(sim_fl):
    sim, port, bridge = sim_fl
    sim.alive = False  # FL never answers
    res = mcp_server.fl_set_tempo(122)
    assert res.startswith("[BLOCKED]") and "NOT verified" in res
    assert len(port.sent) == 1  # it WAS sent; sending is not success


def test_fl_side_failure_is_fail(sim_fl):
    sim, _, _ = sim_fl
    sim.state.chan_count = 2
    res = mcp_server.fl_channel_rack_control(5, "mute")
    assert res.startswith("[FAIL]") and "out of range" in res


def test_ack_from_other_session_is_rejected(sim_fl, monkeypatch):
    sim, port, bridge = sim_fl
    real_deliver = sim.deliver

    def forge(msg):
        data = list(msg.data)
        data[5:9] = proto.enc_u((bridge.session_id + 1) & proto.MAX_U28, 4)
        real_deliver(mido.Message("sysex", data=data))
    sim.deliver = forge
    assert mcp_server.fl_set_tempo(122).startswith("[BLOCKED]")


def test_ack_with_insecure_permissions_is_rejected(sim_fl):
    sim, port, bridge = sim_fl
    acks = Path(os.environ["ANTIGRAVITY_RUNTIME_DIR"]) / "acks"
    real = sim.script._write_private_json

    def loose(path, data):
        real(path, data)
        os.chmod(path, 0o666)
    sim.script._write_private_json = loose
    try:
        assert mcp_server.fl_set_tempo(122).startswith("[BLOCKED]")
    finally:
        sim.script._write_private_json = real
    assert not any(acks.glob(f"{bridge.session_id:07x}-*.json"))  # rejected ACK was consumed


def test_tempo_122_write_and_read_back(sim_fl):
    sim, _, _ = sim_fl
    res = mcp_server.fl_set_tempo(122)
    assert res.startswith("[SIMULATED]") and '"bpm": 122.0' in res
    assert sim.state.tempo == 122.0
    assert ("general.processRECEvent", (0x10005, 122000, 0x3F | 0x10)) in sim.state.calls


def test_volume_db_uses_fl_curve(sim_fl):
    sim, _, _ = sim_fl
    res = mcp_server.fl_set_mixer_volume(3, volume_db=0.0)
    assert res.startswith("[SIMULATED]"), res
    assert abs(sim.state.vol[3] - 0.8) < 1e-3
    assert mcp_server.fl_set_mixer_volume(3, volume=1.2).startswith("[FAIL] invalid")
    assert mcp_server.fl_set_mixer_volume(3).startswith("[FAIL] invalid")


def test_sidechain_creates_exactly_one_route_and_flags_spurious(sim_fl):
    sim, port, _ = sim_fl
    sim.state.focused = 7
    before = set(sim.state.routes)
    assert mcp_server.fl_setup_sidechain(3, 10).startswith("[SIMULATED]")
    assert sim.state.routes - before == {(3, 10)}  # no 7 -> 10 (old CC18 bug)
    assert all(m.type == "sysex" for m in port.sent)  # no legacy CC18 sent

    sim.state.fault_extra_route = (5, 9)
    res = mcp_server.fl_setup_sidechain(4, 11)
    assert res.startswith("[FAIL]") and "spurious" in res


def test_mute_solo_beyond_16_channels(sim_fl):
    sim, _, _ = sim_fl
    sim.state.chan_count = 40
    sim.state.chan_muted = [False] * 40
    sim.state.chan_solo = [False] * 40
    assert mcp_server.fl_channel_rack_control(20, "mute").startswith("[SIMULATED]")
    assert sim.state.chan_muted[20] and sim.state.selected_chan == 0
    assert mcp_server.fl_channel_rack_control(20, "solo").startswith("[SIMULATED]")
    assert mcp_server.fl_channel_rack_control(20, "solo").startswith("[SIMULATED]")  # idempotent
    assert sim.state.chan_solo[20]


def test_markers_and_undo_redo(sim_fl):
    sim, _, _ = sim_fl
    assert mcp_server.fl_marker_navigation("next").startswith("[SIMULATED]")
    assert sim.state.song_pos == 0.25
    sim.state.song_pos = 0.0
    assert mcp_server.fl_marker_navigation("prev").startswith("[FAIL]")  # nothing before 0
    pos = sim.state.undo_pos
    mcp_server.fl_transport_control("undo")
    assert sim.state.undo_pos == pos - 1
    mcp_server.fl_transport_control("redo")
    assert sim.state.undo_pos == pos


def test_handshake_reports_versions(sim_fl):
    res = mcp_server.fl_handshake()
    assert res["status"] == "SIMULATED"
    assert res["handshake"]["api_version"] == 37
    assert res["handshake"]["fl_major"] == 2026


# ── hardware errors / port lifecycle ────────────────────────────────────
def test_no_port_is_blocked():
    res = mcp_server.fl_set_mixer_volume(1, 0.5)
    assert res.startswith("[BLOCKED]") and "MIDI port unavailable" in res


def test_send_failure_reconnects_once():
    sim = SimulatedFL()
    ports = [FakePort(sim, fail_sends=1), FakePort(sim)]
    opened = []

    def opener(name):
        opened.append(ports[len(opened)])
        return opened[-1]
    b = FLBridge(opener=opener)
    antigravity_bridge.set_bridge(b)
    assert mcp_server.fl_set_tempo(100).startswith("[SIMULATED]")
    assert len(opened) == 2 and ports[0].closed


def test_close_is_deterministic():
    port = FakePort(None)
    b = FLBridge(opener=lambda name: port)
    assert b.port() is port
    b.close()
    assert port.closed and b._port is None


# ── telemetry ───────────────────────────────────────────────────────────
def _telemetry_path() -> Path:
    return Path(os.environ["ANTIGRAVITY_RUNTIME_DIR"]) / "telemetry.json"


def test_telemetry_fresh_same_session(sim_fl):
    mcp_server.fl_handshake()
    t = mcp_server.fl_get_live_telemetry()
    assert t["evidence_status"] == "SIMULATED" and t["telemetry_source"] == "HARDWARE_CONTROLLER_CLOSED_LOOP"


def test_telemetry_forged_or_stale_is_not_accepted(sim_fl):
    _, _, bridge = sim_fl
    p = _telemetry_path()
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"session": 12345, "status": "LIVE_DAW_CONNECTED"}, f)
    assert bridge.read_telemetry()[0] is Status.BLOCKED  # foreign session

    mcp_server.fl_handshake()
    old = time.time() - 60
    os.utime(p, (old, old))
    st, _, reason = bridge.read_telemetry()
    assert st is Status.BLOCKED and "stale" in reason

    mcp_server.fl_handshake()
    os.chmod(p, 0o644)
    assert bridge.read_telemetry()[0] is Status.FAIL  # group/other readable -> rejected
    t = mcp_server.fl_get_live_telemetry()
    assert t["telemetry_source"] == "PROCESS_FALLBACK"


def test_legacy_cc_path_uses_real_api_names(sim_fl):
    sim, _, _ = sim_fl

    class Ev:
        def __init__(self, status, d1, d2):
            self.status, self.data1, self.data2, self.handled = status, d1, d2, False
    sim.state.chan_count = 20
    sim.state.chan_muted = [False] * 20
    sim.state.chan_solo = [False] * 20
    sim.script.OnMidiMsg(Ev(0xB6, 16 + 3, 127))  # mute channel 3, even with 20 channels
    assert sim.state.chan_muted[3] and sim.state.selected_chan == 0
    sim.script.OnMidiMsg(Ev(0xBF, 15, 62))       # tempo 122
    assert sim.state.tempo == 122.0
    sim.state.focused = 7
    ev = Ev(0xBF, 18, 10)                          # removed legacy CC18: unhandled
    sim.script.OnMidiMsg(ev)
    assert not ev.handled and (7, 10) not in sim.state.routes
    ev = Ev(0xB0, 127, 100)                       # out-of-range track (trackCount=127) ignored
    sim.script.OnMidiMsg(ev)
    assert not ev.handled


def test_not_safe_to_edit_blocks_mutations_but_not_reads(sim_fl):
    sim, _, _ = sim_fl
    sim.state.safe_to_edit = False
    res = mcp_server.fl_set_tempo(122)
    assert res.startswith("[BLOCKED]") and "safeToEdit" in res
    assert sim.state.tempo == 140.0  # nothing was executed
    assert mcp_server.fl_read_daw_state()["status"] == "SIMULATED"
