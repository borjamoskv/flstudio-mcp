"""Every FL API call in the controller script must exist in the published
FL Studio API stubs (fl-studio-api-stubs). Catches invented names such as
general.setBPM / transport.markerJump / mixer.setStereoSep.

Runs in a subprocess so the stub packages (which use the same module names
as the simulated host) never mix with tests/fl_sim.py.
"""

from __future__ import annotations

import ast
import json
import subprocess
import sys

import pytest

from fl_sim import DEVICE_SCRIPT, FL_MODULES


def fl_calls() -> set[tuple[str, str]]:
    calls = set()
    for node in ast.walk(ast.parse(DEVICE_SCRIPT.read_text())):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in FL_MODULES:
            calls.add((node.value.id, node.attr))
    return calls


def test_device_script_uses_only_documented_fl_api():
    pytest.importorskip("importlib.metadata")
    try:
        from importlib.metadata import version
        version("fl-studio-api-stubs")
    except Exception:
        pytest.skip("fl-studio-api-stubs not installed (dev dependency)")
    calls = sorted(fl_calls())
    probe = (
        "import importlib, json, sys\n"
        "missing = []\n"
        "for mod, attr in json.loads(sys.argv[1]):\n"
        "    if not hasattr(importlib.import_module(mod), attr): missing.append(f'{mod}.{attr}')\n"
        "print(json.dumps(missing))\n"
    )
    allowed_extensions = {("general", "ANTIGRAVITY_SIMULATED_HOST")}  # read with getattr default; sim marker only
    out = subprocess.run([sys.executable, "-I", "-c", probe, json.dumps(calls)],
                         capture_output=True, text=True, check=True, timeout=120)
    missing = [m for m in json.loads(out.stdout) if tuple(m.split(".")) not in allowed_extensions]
    assert missing == [], f"FL API names not in the official stubs: {missing}"


def test_known_bad_names_are_gone():
    calls = {f"{m}.{a}" for m, a in fl_calls()}
    for bad in ("general.setBPM", "general.getBPM", "transport.markerJump", "mixer.setStereoSep"):
        assert bad not in calls
