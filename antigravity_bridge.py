"""
Server side of the Antigravity <-> FL Studio bridge.

Every command is a SysEx frame carrying (session, request_id). The FL script
executes it, reads the state back through the FL API and writes an ACK file
into the private runtime directory. A command only counts as done when that
ACK arrives in time, belongs to this session/request and reports a read-back
that matches what was asked. Sending a MIDI message proves nothing on its own.
"""

from __future__ import annotations

import atexit
import contextlib
import contextvars
import json
import logging
import os
import secrets
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import antigravity_protocol as proto
from antigravity_security import SecurityError, runtime_dir, verify_private
from antigravity_truth import Status

logger = logging.getLogger("FLStudio-MCP.bridge")

DEFAULT_PORT_NAME = "Antigravity MCP Out"
ENV_PORT = "ANTIGRAVITY_MIDI_PORT"          # use an existing (non-virtual) port, e.g. loopMIDI
ENV_ACK_TIMEOUT = "ANTIGRAVITY_ACK_TIMEOUT"  # seconds
TELEMETRY_MAX_AGE_S = 3.0

# When set, commands are built and validated but never sent (dry run).
_DRY_RUN: contextvars.ContextVar[list | None] = contextvars.ContextVar("antigravity_dry_run", default=None)


@contextlib.contextmanager
def dry_run():
    """Collect the SysEx frames that would be sent instead of sending them."""
    planned: list[str] = []
    token = _DRY_RUN.set(planned)
    try:
        yield planned
    finally:
        _DRY_RUN.reset(token)


class BridgeError(RuntimeError):
    pass


@dataclass
class CommandResult:
    status: Status
    request_id: int | None
    detail: str
    ack: dict[str, Any] | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status in (Status.PASS_VERIFIED, Status.SIMULATED)


def _default_opener(name: str | None):
    import mido

    if name:
        return mido.open_output(name)
    return mido.open_output(DEFAULT_PORT_NAME, virtual=True)


class FLBridge:
    def __init__(self, opener: Callable[[str | None], Any] | None = None):
        self._opener = opener or _default_opener
        self._port = None
        self._lock = threading.RLock()
        self.session_id = secrets.randbits(28)
        self._next_req = secrets.randbits(16)
        self.last_error: str | None = None
        self.handshake: dict[str, Any] | None = None

    # ── port lifecycle ───────────────────────────────────────────────
    def _open(self):
        name = os.environ.get(ENV_PORT) or None
        try:
            self._port = self._opener(name)
            self.last_error = None
            logger.info("MIDI port open: %s", name or f"{DEFAULT_PORT_NAME} (virtual)")
        except Exception as e:  # rtmidi missing, Windows virtual ports, etc.
            self._port = None
            self.last_error = f"{type(e).__name__}: {e}"
            logger.error("Cannot open MIDI port: %s", self.last_error)
        return self._port

    def port(self):
        with self._lock:
            if self._port is None or getattr(self._port, "closed", False):
                self._port = None
                self._open()
            return self._port

    def close(self) -> None:
        with self._lock:
            p, self._port = self._port, None
            if p is not None:
                try:
                    p.close()
                except Exception as e:
                    logger.debug("port close: %s", e)

    def send(self, msg) -> None:
        """Send with one reconnect attempt; raises BridgeError if both fail."""
        planned = _DRY_RUN.get()
        if planned is not None:
            planned.append(f"{msg.hex() if hasattr(msg, 'hex') else msg}")
            return
        with self._lock:
            for attempt in (1, 2):
                p = self.port()
                if p is None:
                    raise BridgeError(f"MIDI port unavailable: {self.last_error}")
                try:
                    p.send(msg)
                    return
                except Exception as e:
                    self.last_error = f"{type(e).__name__}: {e}"
                    logger.warning("send failed (attempt %d): %s; reconnecting", attempt, e)
                    self.close()
            raise BridgeError(f"MIDI send failed after reconnect: {self.last_error}")

    # ── command / ACK ────────────────────────────────────────────────
    def _new_request(self) -> int:
        with self._lock:
            self._next_req = (self._next_req + 1) & proto.MAX_U21
            return self._next_req

    def _ack_path(self, request_id: int) -> Path:
        return runtime_dir() / "acks" / f"{self.session_id:07x}-{request_id:06x}.json"

    def timeout(self) -> float:
        try:
            return max(0.05, float(os.environ.get(ENV_ACK_TIMEOUT, "2.0")))
        except ValueError:
            return 2.0

    def command(self, op: int, payload: list[int], timeout: float | None = None) -> CommandResult:
        import mido

        req = self._new_request()
        planned = _DRY_RUN.get()
        if planned is not None:
            frame = proto.build_frame(op, self.session_id, req, payload)
            hexframe = " ".join(f"{b:02X}" for b in (0xF0, *frame, 0xF7))
            planned.append(hexframe)
            return CommandResult(Status.NOT_TESTED, req, f"dry run: would send SysEx {hexframe}; nothing sent",
                                 extra={"frame": hexframe})
        try:
            ack_dir = runtime_dir() / "acks"
            ack_dir.mkdir(mode=0o700, exist_ok=True)
            verify_private(ack_dir, want_dir=True)
        except (OSError, SecurityError) as e:
            return CommandResult(Status.BLOCKED, req, f"private runtime dir unusable: {e}")
        frame = proto.build_frame(op, self.session_id, req, payload)
        try:
            self.send(mido.Message("sysex", data=frame))
        except BridgeError as e:
            return CommandResult(Status.BLOCKED, req, str(e))
        ack = self._wait_ack(req, self.timeout() if timeout is None else timeout)
        if ack is None:
            return CommandResult(
                Status.BLOCKED, req,
                f"command sent (request {req}) but FL Studio did not ACK within "
                f"{self.timeout() if timeout is None else timeout:.1f}s; effect NOT verified "
                "(is the Antigravity controller script enabled in MIDI Settings?)",
            )
        if not ack.get("ok"):
            st = Status.BLOCKED if ack.get("blocked") else Status.FAIL
            return CommandResult(st, req, f"FL reported {'block' if ack.get('blocked') else 'failure'}: {ack.get('error')}", ack)
        status = Status.SIMULATED if ack.get("simulated") else Status.PASS_VERIFIED
        return CommandResult(status, req, "verified by FL read-back", ack)

    def _wait_ack(self, req: int, timeout: float) -> dict[str, Any] | None:
        path = self._ack_path(req)
        deadline = time.monotonic() + timeout
        while True:
            if path.exists():
                try:
                    verify_private(path, want_dir=False)
                    with open(path, encoding="utf-8") as f:
                        data = json.load(f)
                except (OSError, ValueError, SecurityError) as e:
                    logger.error("rejecting ACK %s: %s", path, e)
                    data = None
                finally:
                    try:
                        path.unlink()
                    except OSError:
                        pass
                if data and data.get("session") == self.session_id and data.get("request") == req:
                    return data
                logger.error("ACK identity mismatch for request %d: %r", req, data)
                return None
            if time.monotonic() >= deadline:
                return None
            time.sleep(0.005)

    def hello(self, timeout: float | None = None) -> CommandResult:
        res = self.command(proto.OP_HELLO, [], timeout)
        if res.ok and res.ack:
            rb = res.ack.get("readback") or {}
            self.handshake = {k: rb.get(k) for k in
                              ("fl_version", "fl_major", "api_version", "script_version", "simulated")}
        return res

    # ── telemetry ────────────────────────────────────────────────────
    def read_telemetry(self) -> tuple[Status, dict[str, Any], str]:
        path = runtime_dir() / "telemetry.json"
        if not path.exists():
            return Status.BLOCKED, {}, "no telemetry file (FL script not running or never handshaken)"
        try:
            st = verify_private(path, want_dir=False)
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError, SecurityError) as e:
            return Status.FAIL, {}, f"telemetry rejected: {e}"
        age = time.time() - st.st_mtime
        data["age_seconds"] = round(age, 3)
        if data.get("session") != self.session_id:
            return Status.BLOCKED, data, "telemetry belongs to another server session (send any command or fl_handshake first)"
        if age > TELEMETRY_MAX_AGE_S:
            return Status.BLOCKED, data, f"telemetry stale ({age:.1f}s > {TELEMETRY_MAX_AGE_S}s)"
        if data.get("simulated"):
            return Status.SIMULATED, data, "fresh telemetry from a simulated FL host"
        return Status.PASS_VERIFIED, data, "fresh telemetry from this session"


_BRIDGE: FLBridge | None = None


def get_bridge() -> FLBridge:
    global _BRIDGE
    if _BRIDGE is None:
        _BRIDGE = FLBridge()
        atexit.register(_BRIDGE.close)
    return _BRIDGE


def set_bridge(bridge: FLBridge | None) -> None:
    """Test hook: replace the process-wide bridge."""
    global _BRIDGE
    if _BRIDGE is not None and _BRIDGE is not bridge:
        _BRIDGE.close()
    _BRIDGE = bridge
