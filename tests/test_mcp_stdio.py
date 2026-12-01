"""Real MCP stdio round-trip against mcp_server.py (no FL, no MIDI backend),
plus a direct check that tools never write to stdout (the JSON-RPC channel).
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def test_mcp_stdio_handshake_and_printing_tool():
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    env = dict(os.environ, ANTIGRAVITY_MIDI_PORT="nonexistent-port-for-tests")

    async def go():
        params = StdioServerParameters(command=sys.executable, args=[str(REPO / "mcp_server.py")], env=env)
        async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
            init = await s.initialize()
            tools = {t.name for t in (await s.list_tools()).tools}
            res = await s.call_tool("fl_generate_scala_tunings", {"temperament": "31tet"})  # prints to stdout
            text = "".join(getattr(c, "text", "") for c in res.content)
            hs = await s.call_tool("fl_handshake", {})
            return init, tools, text, "".join(getattr(c, "text", "") for c in hs.content)

    init, tools, text, hs = asyncio.run(asyncio.wait_for(go(), 120))
    assert init.serverInfo.name == "FLStudio-MCP-Bridge"
    assert {"fl_handshake", "fl_set_tempo", "fl_read_daw_state"} <= tools
    assert text.startswith("[PASS_VERIFIED]") or "skipped" in text, text
    assert '"status": "BLOCKED"' in hs  # no FL / no port: never a success


def test_tools_never_write_to_stdout(capsys):
    import mcp_server

    capsys.readouterr()
    mcp_server.fl_generate_scala_tunings("pelog")  # the exporter print()s progress
    out = capsys.readouterr()
    assert out.out == "", out.out
    assert "Scala Exporter" in out.err
