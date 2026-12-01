"""Hermes: tool contracts are typed and the published schema does not drift."""

from __future__ import annotations

import inspect

import mcp_server
from scripts import export_tool_schemas


def test_every_tool_parameter_is_typed():
    for name, tool in mcp_server.mcp._tool_manager._tools.items():
        sig = inspect.signature(tool.fn)
        for p in sig.parameters.values():
            assert p.annotation is not inspect.Parameter.empty, f"{name}.{p.name}"
        assert sig.return_annotation is not inspect.Signature.empty, name


def test_published_schema_matches_code():
    committed = export_tool_schemas.OUT.read_text(encoding="utf-8")
    assert committed == export_tool_schemas.render(), (
        "docs/mcp_tools.schema.json is stale: run python scripts/export_tool_schemas.py")
