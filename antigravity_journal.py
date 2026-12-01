"""
Transaction journal for state-changing MCP tools.

Every call to a tool that mutates FL Studio is appended to a JSON Lines file
in the private runtime dir (``journal.jsonl``, mode 0600). Each entry has a
``transaction_id``; callers may also pass an ``idempotency_key`` so a retry
after a dropped connection does not apply the change twice:

* same key, same tool and same arguments, previous attempt verified
  (PASS_VERIFIED / SIMULATED)  -> the stored result is replayed, nothing is sent;
* same key, previous attempt not verified -> executed again (a new attempt);
* same key with a different tool or different arguments -> BLOCKED.

The journal is an audit/idempotency log, not a database: it is append-only
and read back linearly. It lives with the ACK files, so it is private to the
user that runs the server.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from antigravity_security import SecurityError, runtime_dir, verify_private

KEY_RE = re.compile(r"^[A-Za-z0-9_.:\-]{8,128}$")
VERIFIED = {"PASS_VERIFIED", "SIMULATED"}
_LOCK = threading.Lock()


def validate_key(key: str | None) -> str | None:
    if key is None:
        return None
    if not isinstance(key, str) or not KEY_RE.match(key):
        raise SecurityError(f"idempotency_key must match {KEY_RE.pattern}")
    return key


def args_digest(tool: str, args: dict[str, Any]) -> str:
    canon = json.dumps({"tool": tool, "args": args}, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(canon.encode()).hexdigest()


def journal_path() -> Path:
    return runtime_dir() / "journal.jsonl"


def _append(entry: dict[str, Any]) -> None:
    path = journal_path()
    flags = os.O_RDWR | os.O_CREAT | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags, 0o600)
    try:
        verify_private(path, want_dir=False)
        line = (json.dumps(entry, default=str, separators=(",", ":")) + "\n").encode()
        size = os.fstat(fd).st_size
        if size and os.pread(fd, 1, size - 1) != b"\n":
            line = b"\n" + line  # terminate a torn line left by a crash; never merge into it
        os.write(fd, line)
    finally:
        os.close(fd)


def entries() -> list[dict[str, Any]]:
    path = journal_path()
    if not path.exists():
        return []
    verify_private(path, want_dir=False)
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue  # a torn last line after a crash is ignored, never trusted
    return out


def find(key: str) -> dict[str, Any] | None:
    """Latest completed entry for an idempotency key."""
    hit = None
    for e in entries():
        if e.get("idempotency_key") == key and e.get("phase") == "completed" and not e.get("dry_run"):
            hit = e
    return hit


class Transaction:
    """Context for one tool call: writes 'started' then 'completed' entries."""

    def __init__(self, tool: str, args: dict[str, Any], *, key: str | None, dry_run: bool, session: str):
        self.id = uuid.uuid4().hex
        self.tool, self.args, self.key, self.dry_run, self.session = tool, args, key, dry_run, session
        self.digest = args_digest(tool, args)
        self.started = time.time()

    def _base(self) -> dict[str, Any]:
        return {"transaction_id": self.id, "idempotency_key": self.key, "tool": self.tool,
                "args": self.args, "args_sha256": self.digest, "dry_run": self.dry_run,
                "server_session": self.session}

    def start(self) -> None:
        with _LOCK:
            _append({**self._base(), "phase": "started", "ts": self.started})

    def complete(self, status: str, result: Any) -> None:
        stored = result if isinstance(result, (dict, list)) else str(result)
        with _LOCK:
            _append({**self._base(), "phase": "completed", "status": status, "result": stored,
                     "ts": time.time(), "elapsed_ms": round((time.time() - self.started) * 1000, 2)})
