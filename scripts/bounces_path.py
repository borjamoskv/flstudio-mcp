"""Single source of truth for the output (bounces) directory.

Honours ANTIGRAVITY_BOUNCES_DIR, exactly like mcp_server.MUSIC_BOUNCES_DIR, so
a tool that consumes another tool's output finds it wherever outputs live.
"""

import os
from pathlib import Path


def bounces_root() -> Path:
    raw = os.environ.get("ANTIGRAVITY_BOUNCES_DIR")
    return Path(raw).expanduser() if raw else Path.home() / "Music" / "FL Studio Bounces"
