"""Adversarial tests for the PathGuard / argument boundary (P0)."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

import mcp_server
from antigravity_security import PathGuard, SecurityError, runtime_dir


@pytest.fixture
def guard(tmp_path):
    r, w, x = tmp_path / "read", tmp_path / "write", tmp_path / "exec"
    for d in (r, w, x):
        d.mkdir()
    (r / "in.wav").write_bytes(b"RIFF")
    return PathGuard(read_roots=[r, w], write_roots=[w], exec_roots=[x], base_dir=w), tmp_path


# ── traversal / containment ─────────────────────────────────────────────
@pytest.mark.parametrize("raw", [
    "{t}/write/../read/in.wav",
    "{t}/write/sub/../../outside.wav",
    "/etc/passwd",
    "{t}/read/in.wav\x00.txt",
    "",
    "relative/../../escape.wav",
])
def test_read_rejects_traversal_and_outside(guard, raw):
    g, t = guard
    with pytest.raises(SecurityError):
        g.check_read(raw.format(t=t))


def test_read_inside_root_ok_and_capabilities_are_separate(guard):
    g, t = guard
    assert g.check_read(str(t / "read" / "in.wav")) == (t / "read" / "in.wav").resolve()
    with pytest.raises(SecurityError):  # readable is not writable
        g.reserve_output_file(str(t / "read" / "new.wav"))
    with pytest.raises(SecurityError):  # writable is not executable
        from antigravity_security import Capability
        g.reserve_output_file(str(t / "write" / "x.py"), cap=Capability.EXEC)


def test_read_symlink_escaping_root_is_rejected(guard):
    g, t = guard
    secret = t / "secret.txt"
    secret.write_text("s")
    (t / "read" / "link.wav").symlink_to(secret)
    with pytest.raises(SecurityError):
        g.check_read(str(t / "read" / "link.wav"))


# ── writes: no overwrite, no symlinks, TOCTOU-safe creation ─────────────
def test_write_never_overwrites(guard):
    g, t = guard
    target = t / "write" / "out.wav"
    target.write_bytes(b"keep")
    with pytest.raises(SecurityError, match="overwrite"):
        g.reserve_output_file(str(target), suffixes=(".wav",))
    assert target.read_bytes() == b"keep"


def test_write_refuses_symlink_target(guard):
    g, t = guard
    victim = t / "victim.txt"
    victim.write_text("v")
    (t / "write" / "evil.wav").symlink_to(victim)
    with pytest.raises(SecurityError):
        g.reserve_output_file(str(t / "write" / "evil.wav"))
    assert victim.read_text() == "v"


def test_write_refuses_symlinked_parent_dir(guard):
    g, t = guard
    outside = t / "outside"
    outside.mkdir()
    (t / "write" / "sub").symlink_to(outside, target_is_directory=True)
    with pytest.raises(SecurityError):
        g.reserve_output_file(str(t / "write" / "sub" / "x.wav"))
    assert list(outside.iterdir()) == []


def test_write_suffix_allowlist_and_relative_base(guard):
    g, t = guard
    with pytest.raises(SecurityError):
        g.reserve_output_file(str(t / "write" / "x.sh"), suffixes=(".wav",))
    p = g.reserve_output_file("nested/ok.wav", suffixes=(".wav",))  # relative -> base_dir
    assert p == (t / "write" / "nested" / "ok.wav").resolve() and p.stat().st_size == 0


def test_write_dir_must_be_new_or_empty(guard):
    g, t = guard
    d = t / "write" / "slices"
    d.mkdir()
    (d / "a.wav").write_bytes(b"x")
    with pytest.raises(SecurityError, match="non-empty"):
        g.reserve_output_dir(str(d))
    assert g.reserve_output_dir(str(t / "write" / "fresh")).is_dir()


def test_runtime_dir_rejects_shared_permissions(tmp_path, monkeypatch):
    d = tmp_path / "rt"
    d.mkdir(mode=0o700)
    monkeypatch.setenv("ANTIGRAVITY_RUNTIME_DIR", str(d))
    assert runtime_dir() == d
    os.chmod(d, 0o777)
    with pytest.raises(SecurityError):
        runtime_dir()


# ── tool level ──────────────────────────────────────────────────────────
def test_tools_block_paths_outside_roots(tmp_path):
    outside = tmp_path / "x.wav"
    outside.write_bytes(b"RIFF0000WAVE")
    res = mcp_server.fl_analyze_audio_spectrum(str(outside))
    assert res["status"] == "BLOCKED" and res["security_boundary"] is True
    res = mcp_server.fl_generate_fsc_score(output_path=str(Path.home() / ".zshrc"))
    assert res["status"] == "BLOCKED"
    assert not (Path.home() / ".zshrc").exists()
    res = mcp_server.fl_inspect_binary_header("/nonexistent/../etc/passwd")
    assert res["status"] == "BLOCKED"


def test_tool_output_is_not_overwritten(sandbox_home):
    out = mcp_server.MUSIC_BOUNCES_DIR / "Scores" / "fixed.fsc"
    first = mcp_server.fl_generate_fsc_score(output_path=str(out))
    assert Path(first["file"]).exists()
    before = out.read_bytes()
    second = mcp_server.fl_generate_fsc_score(output_path=str(out))
    assert second["status"] == "BLOCKED" and "overwrite" in second["error"]
    assert out.read_bytes() == before


def test_every_path_like_parameter_has_a_policy():
    import inspect

    for name, tool in mcp_server.mcp._tool_manager._tools.items():
        for pname in inspect.signature(tool.fn).parameters:
            if any(h in pname for h in mcp_server._PATHLIKE_HINTS) and pname not in mcp_server._NOT_PATHS:
                assert pname in mcp_server.PATH_PARAMS, f"{name}.{pname}"


def test_unclassified_path_param_fails_closed():
    def fl_new_tool(some_input_path: str) -> str:
        return "x"

    with pytest.raises(RuntimeError, match="no PathGuard policy"):
        mcp_server._guarded(fl_new_tool)


# ── injection ───────────────────────────────────────────────────────────
@pytest.mark.parametrize("payload", ["all; touch /tmp/pwned", "$(id)", "19tet' --x '", "../../etc"])
def test_scala_injection_never_reaches_a_shell(payload, monkeypatch):
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: calls.append(a))
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: calls.append(a))
    res = mcp_server.fl_generate_scala_tunings(payload)
    assert res.startswith("[UNSUPPORTED]")
    assert calls == []


def test_scala_writes_without_overwrite():
    first = mcp_server.fl_generate_scala_tunings("19-tet")
    assert first.startswith("[PASS_VERIFIED]"), first
    assert (mcp_server.FL_TUNING / "19tet.scl").stat().st_size > 0
    second = mcp_server.fl_generate_scala_tunings("19tet")
    assert "0 written" in second and "skipped" in second


def test_server_source_has_no_shell_true():
    src = Path(mcp_server.__file__).read_text()
    assert "shell=True" not in src and "os.system(" not in src


# ── privileged script deployment ────────────────────────────────────────
GOOD = "def createScore():\n    pass\n"


def test_deploy_disabled_by_default():
    res = mcp_server.fl_deploy_custom_piano_roll_script("ok_script", GOOD)
    assert res.startswith("[BLOCKED]") and "privileged" in res
    assert not (mcp_server.FL_PIANOROLL / "ok_script.py").exists()


@pytest.mark.parametrize("name", ["../../Library/LaunchAgents/x", "/abs/evil", "a/b", "..", ".hidden"])
def test_deploy_rejects_path_names(name, monkeypatch):
    monkeypatch.setenv("ANTIGRAVITY_ALLOW_SCRIPT_DEPLOY", "1")
    res = mcp_server.fl_deploy_custom_piano_roll_script(name, GOOD)
    assert res.startswith("[BLOCKED]"), res


def test_deploy_enabled_no_foreign_overwrite(monkeypatch):
    monkeypatch.setenv("ANTIGRAVITY_ALLOW_SCRIPT_DEPLOY", "1")
    mcp_server.FL_PIANOROLL.mkdir(parents=True, exist_ok=True)
    foreign = mcp_server.FL_PIANOROLL / "users_own.py"
    foreign.write_text("# hand written\n")
    res = mcp_server.fl_deploy_custom_piano_roll_script("users_own", GOOD, overwrite=True)
    assert res.startswith("[BLOCKED]") and foreign.read_text() == "# hand written\n"

    ok = mcp_server.fl_deploy_custom_piano_roll_script("antigravity_t1", GOOD)
    assert ok.startswith("[PASS_VERIFIED]"), ok
    again = mcp_server.fl_deploy_custom_piano_roll_script("antigravity_t1", GOOD + "# v2\n", overwrite=True)
    assert again.startswith("[PASS_VERIFIED]"), again
    assert "# v2" in (mcp_server.FL_PIANOROLL / "antigravity_t1.py").read_text()


def test_raw_midi_validates_ranges():
    assert "invalid" in mcp_server.fl_send_raw_midi(0, "control_change", 200, 0).lower()
    assert "invalid" in mcp_server.fl_send_raw_midi(16, "note_on", 60, 100).lower()
    assert "invalid" in mcp_server.fl_send_raw_midi(0, "sysex", 1, 1).lower()
    assert mcp_server.fl_send_raw_midi(0, "note_on", 60, 100).startswith("[BLOCKED]")  # no port in tests
