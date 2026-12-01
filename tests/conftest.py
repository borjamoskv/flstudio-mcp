"""
Hermetic test environment.

Runs before any test module imports mcp_server:
* HOME, bounces dir and the private runtime dir point into a throw-away temp
  tree, so tests never touch ~/Music, ~/Documents/Image-Line or the repo.
* The ACK timeout is short so BLOCKED paths are fast.
After the session the tree is removed and the repo is checked for stray files.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
_SANDBOX = Path(tempfile.mkdtemp(prefix="antigravity-test-"))
_HOME = _SANDBOX / "home"
_RUNTIME = _SANDBOX / "runtime"
_HOME.mkdir()
_RUNTIME.mkdir(mode=0o700)

os.environ["HOME"] = str(_HOME)
os.environ["ANTIGRAVITY_BOUNCES_DIR"] = str(_HOME / "Music" / "FL Studio Bounces")
os.environ["ANTIGRAVITY_RUNTIME_DIR"] = str(_RUNTIME)
os.environ.setdefault("ANTIGRAVITY_ACK_TIMEOUT", "0.3")
for var in ("ANTIGRAVITY_READ_ROOTS", "ANTIGRAVITY_WRITE_ROOTS", "ANTIGRAVITY_ALLOW_SCRIPT_DEPLOY",
            "ANTIGRAVITY_MIDI_PORT", "ANTIGRAVITY_DJ_TRACKS_DIR"):
    os.environ.pop(var, None)

sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tests"))


def _repo_status() -> str:
    try:
        return subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"],
                              cwd=REPO, capture_output=True, text=True, timeout=30).stdout
    except Exception:
        return ""


_STATUS_BEFORE = _repo_status()


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(_SANDBOX, ignore_errors=True)
    after = _repo_status()
    if after != _STATUS_BEFORE:
        new = sorted(set(after.splitlines()) - set(_STATUS_BEFORE.splitlines()))
        print(f"\n[hermetic] tests modified the repository: {new}", file=sys.stderr)
        session.exitstatus = 1


@pytest.fixture
def sandbox_home() -> Path:
    return _HOME


@pytest.fixture
def sim_fl():
    """A simulated FL host wired to a fresh bridge. Yields (sim, port, bridge)."""
    import antigravity_bridge
    from fl_sim import FakePort, SimulatedFL

    sim = SimulatedFL()
    port = FakePort(sim)
    bridge = antigravity_bridge.FLBridge(opener=lambda name: port)
    antigravity_bridge.set_bridge(bridge)
    yield sim, port, bridge
    antigravity_bridge.set_bridge(None)


@pytest.fixture(autouse=True)
def _no_real_midi(request):
    """Unless a test asks for sim_fl, the bridge has no MIDI port at all."""
    import antigravity_bridge

    if "sim_fl" in request.fixturenames:
        yield
        return

    def opener(name):
        raise OSError("no MIDI backend in hermetic tests")

    antigravity_bridge.set_bridge(antigravity_bridge.FLBridge(opener=opener))
    yield
    antigravity_bridge.set_bridge(None)
