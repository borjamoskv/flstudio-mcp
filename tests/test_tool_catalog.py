"""Offline regression checks. Never import mcp_server."""

import unittest

from scripts.tool_catalog import CATALOG, SERVER, discover, render


class ToolCatalogTests(unittest.TestCase):
    def test_committed_index_is_current(self):
        expected = render(SERVER.read_text(encoding="utf-8"))
        self.assertEqual(CATALOG.read_bytes(), expected.encode("utf-8"))

    def test_no_execution_or_default_values_in_index(self):
        source = """
raise AssertionError("This must never run")
@mcp.tool(name="registered")
async def example(first, second="omit-this", *, third, fourth=None):
    pass
"""
        self.assertEqual(discover(source), {"registered": (4, "`first`, `third`", "`second`, `fourth`")})
        self.assertNotIn("omit-this", render(source))

    def test_duplicate_name_fails(self):
        source = "@mcp.tool()\ndef repeated(): pass\n"
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            discover(source + source)

    def test_unsupported_registration_fails(self):
        source = "@mcp.tool()\ndef ok(): pass\n"
        for extra in (
            "mcp.add_tool(other)",
            "@mcp.tool(name=alias)\ndef other(): pass",
            "if enabled:\n    @mcp.tool()\n    def other(): pass",
            "@mcp.tool\ndef other(): pass",
        ):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                discover(source + extra)


if __name__ == "__main__":
    unittest.main()
