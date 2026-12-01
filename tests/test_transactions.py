"""Hermes: journal, idempotency keys, dry run and matrix rollback (simulated FL)."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import antigravity_journal as journal
import mcp_server


def _journal():
    return journal.entries()


def test_transactional_tools_expose_contract_params():
    tools = mcp_server.mcp._tool_manager._tools
    for name in mcp_server.TRANSACTIONAL_TOOLS:
        props = tools[name].parameters["properties"]
        assert props["dry_run"]["type"] == "boolean", name
        assert "idempotency_key" in props, name
    assert "dry_run" not in tools["fl_calculate_sensory_dissonance"].parameters["properties"]


def test_dry_run_sends_nothing_and_reports_the_frame(sim_fl):
    sim, port, _ = sim_fl
    res = mcp_server.fl_set_tempo(122, dry_run=True)
    assert res.startswith("[NOT_TESTED] FL Studio project tempo set to 122 BPM NOT verified: dry run")
    assert "F0 7D 41 47 01 20" in res  # header, version, OP_TEMPO
    assert port.sent == [] and sim.state.tempo == 140.0
    last = _journal()[-1]
    assert last["dry_run"] is True and last["phase"] == "completed" and last["status"] == "NOT_TESTED"


def test_journal_is_private_and_records_started_and_completed(sim_fl):
    mcp_server.fl_mute_track(3, True)
    p = journal.journal_path()
    assert stat.S_IMODE(os.stat(p).st_mode) == 0o600
    tx = [e for e in _journal() if e["tool"] == "fl_mute_track"][-2:]
    assert [e["phase"] for e in tx] == ["started", "completed"]
    assert tx[0]["transaction_id"] == tx[1]["transaction_id"] and tx[1]["status"] == "SIMULATED"


def test_idempotency_key_replays_without_resending(sim_fl):
    sim, port, _ = sim_fl
    first = mcp_server.fl_set_mixer_pan(4, -0.3, idempotency_key="pan-track4-0001")
    assert first.startswith("[SIMULATED]")
    sent = len(port.sent)
    sim.state.pan[4] = 0.9  # someone moved it since; a replay must NOT re-apply
    again = mcp_server.fl_set_mixer_pan(4, -0.3, idempotency_key="pan-track4-0001")
    assert "idempotent replay" in again and len(port.sent) == sent and sim.state.pan[4] == 0.9


def test_idempotency_key_reuse_with_other_args_is_blocked(sim_fl):
    mcp_server.fl_set_tempo(120, idempotency_key="tempo-change-0001")
    res = mcp_server.fl_set_tempo(130, idempotency_key="tempo-change-0001")
    assert res.startswith("[BLOCKED]") and "different arguments" in res


def test_unverified_attempt_is_retried(sim_fl):
    sim, port, _ = sim_fl
    sim.alive = False
    assert mcp_server.fl_set_tempo(121, idempotency_key="tempo-retry-0001").startswith("[BLOCKED]")
    sim.alive = True
    res = mcp_server.fl_set_tempo(121, idempotency_key="tempo-retry-0001")
    assert res.startswith("[SIMULATED]") and sim.state.tempo == 121.0


def test_invalid_key_is_rejected(sim_fl):
    assert mcp_server.fl_set_tempo(120, idempotency_key="x").startswith("[BLOCKED] invalid argument")
    assert mcp_server.fl_set_tempo(120, idempotency_key="../../etc/passwd").startswith("[BLOCKED]")


def test_insecure_journal_blocks_mutations(sim_fl):
    sim, port, _ = sim_fl
    mcp_server.fl_set_tempo(119)
    os.chmod(journal.journal_path(), 0o644)
    try:
        res = mcp_server.fl_set_tempo(118)
        assert res.startswith("[BLOCKED]") and "journal" in res and sim.state.tempo == 119.0
    finally:
        os.chmod(journal.journal_path(), 0o600)


def test_matrix_dry_run_plans_every_mutation(sim_fl):
    sim, port, _ = sim_fl
    res = mcp_server.fl_apply_exergic_mixer_matrix(dry_run=True)
    assert res.startswith("[NOT_TESTED]") and "24 mutations planned" in res
    assert port.sent == [] and sim.state.vol[1] == 0.8


def test_matrix_failure_rolls_back_to_prior_values(sim_fl):
    sim, port, _ = sim_fl
    before = (list(sim.state.vol[:8]), list(sim.state.pan[:8]), list(sim.state.sep[:8]), set(sim.state.routes))
    sim.state.fault_extra_route = (5, 9)  # the first route call will change a second route -> FAIL
    res = mcp_server.fl_apply_exergic_mixer_matrix()
    assert res.startswith("[FAIL]") and "Rolled back" in res and "spurious" in res
    assert (sim.state.vol[:8], sim.state.pan[:8], sim.state.sep[:8]) == before[:3]
    assert sim.state.routes - before[3] == {(5, 9)}  # only the injected fault remains (reported, not ours)


def test_journal_survives_torn_last_line(sim_fl):
    mcp_server.fl_set_tempo(117, idempotency_key="after-crash-0001")
    with open(journal.journal_path(), "a") as f:
        f.write('{"transaction_id": "torn')  # crash mid-write
    assert mcp_server.fl_set_tempo(116, idempotency_key="after-crash-0002").startswith("[SIMULATED]")
    assert journal.find("after-crash-0002") is not None  # the entry after the torn line is not lost
    assert journal.find("after-crash-0001") is not None


def test_journal_lines_are_json(sim_fl):
    mcp_server.fl_set_tempo(115)
    for line in Path(journal.journal_path()).read_text().splitlines():
        if line.endswith("}"):
            json.loads(line)
