"""Single source of truth for the output (bounces) directory.

Honours ANTIGRAVITY_BOUNCES_DIR, exactly like mcp_server.MUSIC_BOUNCES_DIR, so
a tool that consumes another tool's output finds it wherever outputs live.
"""

import os
from pathlib import Path


def bounces_root() -> Path:
    raw = os.environ.get("ANTIGRAVITY_BOUNCES_DIR")
    return Path(raw).expanduser() if raw else Path.home() / "Music" / "FL Studio Bounces"


def fl_user_dir() -> Path:
    """FL Studio's per-user data folder (Settings/Tuning, Piano roll scripts...).

    Pure path computation: it never creates directories. Writing into it is a
    privileged deploy; MCP tools only do so when ANTIGRAVITY_ALLOW_SCRIPT_DEPLOY=1.
    """
    return Path.home() / "Documents" / "Image-Line" / "FL Studio"
