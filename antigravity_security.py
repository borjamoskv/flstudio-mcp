"""
Antigravity security boundary.

Centralises every decision about which filesystem locations an MCP tool may
read, write or execute, plus strict argument validation.

Design rules
------------
* Three separate capabilities: READ, WRITE, EXEC. Each has its own root set.
  A path allowed for reading is NOT implicitly writable.
* Every path is canonicalised (``realpath``) and must sit under one of the
  roots for the requested capability. ``..`` components in the raw input are
  rejected outright, NUL bytes too.
* Writes never overwrite: outputs are reserved with
  ``O_CREAT | O_EXCL | O_NOFOLLOW`` through a directory file descriptor that
  was itself opened component-by-component with ``O_NOFOLLOW``. This closes
  the classic check-then-write (TOCTOU) window against symlink swaps in the
  parent chain and against pre-existing files at the target.
* EXEC (deploying Python into FL Studio) is a privileged capability that is
  disabled unless ``ANTIGRAVITY_ALLOW_SCRIPT_DEPLOY=1`` is set. AST checks are
  only a sanity filter, never a sandbox.
* The runtime directory used for the FL bridge (ACKs, telemetry) is private to
  the current user (mode 0700, owner verified).
"""

from __future__ import annotations

import math
import os
import re
import stat
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Iterable, Sequence

MAX_PATH_LEN = 4096
ENV_READ_ROOTS = "ANTIGRAVITY_READ_ROOTS"
ENV_WRITE_ROOTS = "ANTIGRAVITY_WRITE_ROOTS"
ENV_ALLOW_DEPLOY = "ANTIGRAVITY_ALLOW_SCRIPT_DEPLOY"
ENV_RUNTIME_DIR = "ANTIGRAVITY_RUNTIME_DIR"


class SecurityError(ValueError):
    """Raised when an argument violates the security boundary."""


class Capability(str, Enum):
    READ = "read"
    WRITE = "write"
    EXEC = "exec"


# ─────────────────────────────────────────────────────────────────────
# Scalar validators (strict: no silent clamping, no bool-as-int, no NaN)
# ─────────────────────────────────────────────────────────────────────
def validate_int(value, lo: int, hi: int, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        else:
            raise SecurityError(f"{name} must be an integer, got {type(value).__name__}")
    if not lo <= value <= hi:
        raise SecurityError(f"{name}={value} out of range [{lo}, {hi}]")
    return value


def validate_float(value, lo: float, hi: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SecurityError(f"{name} must be a number, got {type(value).__name__}")
    value = float(value)
    if not math.isfinite(value):
        raise SecurityError(f"{name} must be finite")
    if not lo <= value <= hi:
        raise SecurityError(f"{name}={value} out of range [{lo}, {hi}]")
    return value


def validate_choice(value, allowed: Iterable[str], name: str) -> str:
    allowed = list(allowed)
    if not isinstance(value, str) or value not in allowed:
        raise SecurityError(f"{name}={value!r} not in allowlist {allowed}")
    return value


_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.\-]{0,95}$")


def validate_filename(name: str, suffixes: Sequence[str], what: str = "filename") -> str:
    """A bare file name (no directory part) from a strict character set."""
    if not isinstance(name, str) or not _SAFE_NAME.match(name):
        raise SecurityError(f"{what} {name!r} must match {_SAFE_NAME.pattern}")
    if name in (".", "..") or ".." in name or Path(name).name != name:
        raise SecurityError(f"{what} {name!r} must not contain path components")
    if suffixes and not name.lower().endswith(tuple(s.lower() for s in suffixes)):
        raise SecurityError(f"{what} {name!r} must end with one of {list(suffixes)}")
    return name


# ─────────────────────────────────────────────────────────────────────
# Path guard
# ─────────────────────────────────────────────────────────────────────
def _env_roots(var: str) -> list[Path]:
    raw = os.environ.get(var, "")
    return [Path(p).expanduser() for p in raw.split(os.pathsep) if p.strip()]


def _canon_root(p: Path) -> Path | None:
    try:
        return Path(os.path.realpath(p))
    except OSError:
        return None


@dataclass
class PathGuard:
    read_roots: list[Path] = field(default_factory=list)
    write_roots: list[Path] = field(default_factory=list)
    exec_roots: list[Path] = field(default_factory=list)

    @classmethod
    def from_environment(
        cls,
        *,
        bounces_dir: Path,
        repo_dir: Path,
        fl_user_dir: Path,
        fl_pianoroll_dir: Path,
        fl_tuning_dir: Path,
    ) -> PathGuard:
        """Default policy.

        READ : bounces, repo samples/scalings, FL user data, plug-in folders,
               plus ``ANTIGRAVITY_READ_ROOTS``.
        WRITE: bounces, FL tuning folder, plus ``ANTIGRAVITY_WRITE_ROOTS``.
        EXEC : FL piano-roll script folder (and only when deploy is enabled).
        Every WRITE root is implicitly readable (outputs get re-read for audits).
        """
        home = Path.home()
        write = [bounces_dir, fl_tuning_dir, *_env_roots(ENV_WRITE_ROOTS)]
        read = [
            *write,
            repo_dir / "samples",
            repo_dir / "scalings",
            fl_user_dir,
            Path("/Library/Audio/Plug-Ins"),
            home / "Library/Audio/Plug-Ins",
            *_env_roots(ENV_READ_ROOTS),
        ]
        return cls(read_roots=read, write_roots=write, exec_roots=[fl_pianoroll_dir], base_dir=bounces_dir)

    # -- internals ------------------------------------------------------
    def _roots(self, cap: Capability) -> list[Path]:
        src = {
            Capability.READ: self.read_roots,
            Capability.WRITE: self.write_roots,
            Capability.EXEC: self.exec_roots,
        }[cap]
        out = []
        for r in src:
            c = _canon_root(r)
            if c is not None:
                out.append(c)
        return out

    base_dir: Path | None = None  # relative paths are interpreted against this

    def _raw_checks(self, raw) -> Path:
        if isinstance(raw, Path):
            raw = str(raw)
        if not isinstance(raw, str) or not raw.strip():
            raise SecurityError("path must be a non-empty string")
        if "\x00" in raw:
            raise SecurityError("path contains NUL byte")
        if len(raw) > MAX_PATH_LEN:
            raise SecurityError("path too long")
        p = Path(raw).expanduser()
        if any(part == ".." for part in p.parts):
            raise SecurityError(f"path traversal component '..' rejected: {raw!r}")
        if not p.is_absolute() and self.base_dir is not None:
            p = Path(self.base_dir) / p
        if not p.is_absolute():
            raise SecurityError(f"path must be absolute (or start with ~): {raw!r}")
        return p

    def _containing_root(self, real: Path, cap: Capability) -> Path:
        for root in self._roots(cap):
            if real == root or real.is_relative_to(root):
                return root
        raise SecurityError(
            f"{cap.value} access denied: {real} is outside the allowed roots "
            f"{[str(r) for r in self._roots(cap)]}"
        )

    # -- public API -----------------------------------------------------
    def check_read(self, raw, *, suffixes: Sequence[str] = (), want_dir: bool = False) -> Path:
        p = self._raw_checks(raw)
        if not p.exists():
            raise SecurityError(f"input does not exist: {p}")
        real = Path(os.path.realpath(p))
        self._containing_root(real, Capability.READ)
        if want_dir and not real.is_dir():
            raise SecurityError(f"expected a directory: {real}")
        if not want_dir and not real.is_file():
            raise SecurityError(f"expected a regular file: {real}")
        if suffixes and not real.name.lower().endswith(tuple(s.lower() for s in suffixes)):
            raise SecurityError(f"input {real.name!r} must end with one of {list(suffixes)}")
        return real

    def _open_parent_nofollow(self, root: Path, rel_parts: Sequence[str], create: bool) -> int:
        """Open ``root/rel_parts...`` as a dir fd, refusing symlinks at every hop."""
        flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(str(root), flags)
        try:
            for part in rel_parts:
                if create:
                    try:
                        os.mkdir(part, 0o755, dir_fd=fd)
                    except FileExistsError:
                        pass
                try:
                    nfd = os.open(part, flags, dir_fd=fd)
                except OSError as e:
                    raise SecurityError(f"refusing non-directory or symlink in path: {part!r} ({e})") from e
                os.close(fd)
                fd = nfd
            return fd
        except BaseException:
            os.close(fd)
            raise

    def _split_for_write(self, raw, cap: Capability) -> tuple[Path, list[str], str]:
        p = self._raw_checks(raw)
        # Canonicalise the deepest existing ancestor; everything below must be new.
        existing = p.parent
        missing: list[str] = []
        while not existing.exists():
            missing.insert(0, existing.name)
            existing = existing.parent
        real_anchor = Path(os.path.realpath(existing))
        candidate = real_anchor.joinpath(*missing)
        try:
            root = self._containing_root(real_anchor, cap)
        except SecurityError:
            # A configured root that does not exist yet (e.g. first run): create
            # the root itself, then re-check that it canonicalises to itself.
            root = next((r for r in self._roots(cap) if candidate.is_relative_to(r)), None)
            if root is None:
                raise
            os.makedirs(root, 0o755, exist_ok=True)
            if Path(os.path.realpath(root)) != root:
                raise SecurityError(f"write root {root} resolves elsewhere") from None
            return root, list(candidate.relative_to(root).parts), p.name
        rel = list(real_anchor.relative_to(root).parts) + missing
        return root, rel, p.name

    def reserve_output_file(
        self, raw, *, suffixes: Sequence[str] = (), cap: Capability = Capability.WRITE, mode: int = 0o644
    ) -> Path:
        """Atomically create an empty output file that did not exist before.

        Raises SecurityError if the target exists (no overwrite), is a symlink,
        sits outside the write roots, or has a disallowed suffix.
        """
        root, rel, name = self._split_for_write(raw, cap)
        if not name or name in (".", ".."):
            raise SecurityError("output must name a file")
        if suffixes and not name.lower().endswith(tuple(s.lower() for s in suffixes)):
            raise SecurityError(f"output {name!r} must end with one of {list(suffixes)}")
        dfd = self._open_parent_nofollow(root, rel, create=True)
        try:
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
            try:
                ffd = os.open(name, flags, mode, dir_fd=dfd)
            except FileExistsError as e:
                raise SecurityError(f"refusing to overwrite existing file: {root.joinpath(*rel, name)}") from e
            os.close(ffd)
        finally:
            os.close(dfd)
        return root.joinpath(*rel, name)

    def reserve_output_dir(self, raw, cap: Capability = Capability.WRITE) -> Path:
        """Create a fresh output directory, or accept an existing EMPTY real directory."""
        root, rel, name = self._split_for_write(raw, cap)
        dfd = self._open_parent_nofollow(root, rel, create=True)
        try:
            try:
                os.mkdir(name, 0o755, dir_fd=dfd)
            except FileExistsError:
                st = os.stat(name, dir_fd=dfd, follow_symlinks=False)
                if not stat.S_ISDIR(st.st_mode):
                    raise SecurityError(f"output dir exists and is not a real directory: {name}") from None
                target = root.joinpath(*rel, name)
                if any(target.iterdir()):
                    raise SecurityError(f"refusing to write into non-empty directory: {target}") from None
        finally:
            os.close(dfd)
        return root.joinpath(*rel, name)

    @staticmethod
    def release_if_empty(path: Path) -> None:
        """Remove a reserved placeholder if the tool never wrote to it."""
        try:
            st = os.lstat(path)
            if stat.S_ISREG(st.st_mode) and st.st_size == 0:
                os.unlink(path)
            elif stat.S_ISDIR(st.st_mode) and not any(Path(path).iterdir()):
                os.rmdir(path)
        except OSError:
            pass


# ─────────────────────────────────────────────────────────────────────
# Private runtime directory (FL bridge ACKs + telemetry)
# ─────────────────────────────────────────────────────────────────────
def runtime_dir(create: bool = True) -> Path:
    raw = os.environ.get(ENV_RUNTIME_DIR)
    p = Path(raw).expanduser() if raw else Path.home() / ".antigravity_mcp"
    if create:
        p.mkdir(mode=0o700, parents=True, exist_ok=True)
    verify_private(p, want_dir=True)
    return p


def verify_private(p: Path, *, want_dir: bool) -> os.stat_result:
    """Owner must be the current user, no group/other permissions, no symlink."""
    st = os.lstat(p)
    if stat.S_ISLNK(st.st_mode):
        raise SecurityError(f"{p} is a symlink")
    if want_dir and not stat.S_ISDIR(st.st_mode):
        raise SecurityError(f"{p} is not a directory")
    if not want_dir and not stat.S_ISREG(st.st_mode):
        raise SecurityError(f"{p} is not a regular file")
    if hasattr(os, "getuid") and st.st_uid != os.getuid():
        raise SecurityError(f"{p} is owned by uid {st.st_uid}, not the current user")
    if os.name == "posix" and st.st_mode & 0o077:
        raise SecurityError(f"{p} has group/other permissions {oct(st.st_mode & 0o777)}")
    return st


def deploy_enabled() -> bool:
    return os.environ.get(ENV_ALLOW_DEPLOY, "") == "1"
