"""
Truth gate: canonical evidence states and the acoustic pre-human audit.

Canonical states
----------------
PASS_VERIFIED  An effect was observed and checked (read-back, file audit, value).
FAIL           The operation ran and the evidence contradicts success.
BLOCKED        Could not be verified because a dependency is missing
               (no FL ACK, no MIDI port, missing input). Never a success.
UNSUPPORTED    The platform / FL API cannot do what was asked.
SIMULATED      Verified only against a simulated host (test harness). Not
               evidence of real integration.
NOT_TESTED     Nothing was executed.
"""

from __future__ import annotations

import math
from enum import Enum
from pathlib import Path
from typing import Any


class Status(str, Enum):
    PASS_VERIFIED = "PASS_VERIFIED"
    FAIL = "FAIL"
    BLOCKED = "BLOCKED"
    UNSUPPORTED = "UNSUPPORTED"
    SIMULATED = "SIMULATED"
    NOT_TESTED = "NOT_TESTED"


def tag(status: Status, message: str) -> str:
    return f"[{status.value}] {message}"


# Audio gate thresholds (AGENTS.md INV_C5_ACOUSTIC_PRE_HUMAN_AUDIT)
CLIP_SAMPLE_THRESHOLD = 0.999969  # 32767/32768: full scale for 16-bit
MAX_TRUE_PEAK_DBTP = 0.0
AUDIO_SUFFIXES = (".wav", ".flac", ".aif", ".aiff")


def audit_audio(path: str | Path, oversample: int = 4) -> dict[str, Any]:
    """Silicon-side audit of a rendered file. Never loads into LLM context.

    Checks: readable, non-empty, finite samples, sample-peak clipping,
    true peak (``oversample``x polyphase), RMS, duration, and integrated
    LUFS when pyloudnorm is installed.
    """
    import numpy as np
    import soundfile as sf

    p = Path(path)
    out: dict[str, Any] = {"file": str(p)}
    try:
        data, sr = sf.read(str(p), dtype="float64", always_2d=True)
    except Exception as e:  # unreadable == fail-closed
        out.update(status=Status.FAIL.value, reason=f"unreadable audio: {e}")
        return out
    frames = data.shape[0]
    out.update(sample_rate_hz=int(sr), channels=int(data.shape[1]), frames=int(frames),
               duration_sec=round(frames / sr, 4) if sr else 0.0)
    if frames == 0:
        out.update(status=Status.FAIL.value, reason="empty audio")
        return out
    if not np.all(np.isfinite(data)):
        out.update(status=Status.FAIL.value, reason="NaN/Inf samples")
        return out
    peak = float(np.max(np.abs(data)))
    rms = float(np.sqrt(np.mean(data ** 2)))
    clipped = int(np.sum(np.abs(data) >= CLIP_SAMPLE_THRESHOLD))
    tp = peak
    try:
        from scipy.signal import resample_poly
        up = resample_poly(data, oversample, 1, axis=0)
        tp = max(peak, float(np.max(np.abs(up))))
    except Exception:  # scipy missing -> sample peak only, reported as such
        out["true_peak_method"] = "sample_peak_only"

    def db(x: float) -> float:
        return round(20 * math.log10(x), 2) if x > 0 else float("-inf")

    out.update(sample_peak_dbfs=db(peak), true_peak_dbtp=db(tp), rms_dbfs=db(rms),
               clipped_samples=clipped)
    try:
        import pyloudnorm as pyln
        if frames >= int(0.4 * sr):
            out["integrated_lufs"] = round(float(pyln.Meter(sr).integrated_loudness(data)), 2)
    except Exception:
        out["integrated_lufs"] = None
    if peak == 0.0:
        out.update(status=Status.FAIL.value, reason="digital silence")
    elif clipped > 0:
        out.update(status=Status.FAIL.value, reason=f"{clipped} clipped samples")
    elif tp > 10 ** (MAX_TRUE_PEAK_DBTP / 20):
        out.update(status=Status.FAIL.value, reason=f"true peak {db(tp)} dBTP > {MAX_TRUE_PEAK_DBTP}")
    else:
        out.update(status=Status.PASS_VERIFIED.value)
    return out


_FAIL_STATUSES = {"ERROR", "FAIL", "FAILED", "SECURITY_ABORT"}


def classify_result(result: Any) -> tuple[Status, str]:
    """Generic classification of a tool's return value (no exception raised).

    A returned error is a failure even if no exception escaped.
    """
    if result is None:
        return Status.FAIL, "tool returned None"
    if isinstance(result, str):
        head = result.lstrip()
        for st in Status:
            if head.startswith(f"[{st.value}]"):
                return st, head[:200]
        low = head.lower()
        if low.startswith(("error", "invalid", "unknown", "unsupported", "missing")):
            return Status.FAIL, head[:200]
        return (Status.PASS_VERIFIED, head[:120]) if head else (Status.FAIL, "empty string")
    if isinstance(result, dict):
        st = str(result.get("status", "")).upper()
        if st in _FAIL_STATUSES or ("error" in result and result.get("error")):
            return Status.FAIL, str(result.get("error") or st)[:200]
        for s in Status:
            if st == s.value:
                return s, st
        if not result:
            return Status.FAIL, "empty result"
        return Status.PASS_VERIFIED, st or "ok"
    return Status.PASS_VERIFIED, type(result).__name__


def artifact_paths(result: Any) -> list[Path]:
    """Collect file paths a tool claims to have produced."""
    found: list[Path] = []

    def walk(v):
        if isinstance(v, dict):
            for x in v.values():
                walk(x)
        elif isinstance(v, (list, tuple)):
            for x in v:
                walk(x)
        elif isinstance(v, str) and len(v) < 4096 and v.startswith("/") and "\n" not in v:
            p = Path(v)
            if p.suffix:
                found.append(p)

    walk(result)
    return found


def verify_artifacts(result: Any, since: float | None = None) -> tuple[Status, list[dict[str, Any]]]:
    """Every claimed artifact must exist and be non-empty; audio must pass the audit.

    With ``since`` (epoch seconds), files last modified before it are inputs the
    tool only read, not assets it generated: they are still audited and reported
    (``role: "input"``) but do not decide the status. AGENTS.md gates generated
    audio; a pre-existing source sample is not generated by the tool.
    """
    evidence: list[dict[str, Any]] = []
    status = Status.PASS_VERIFIED
    for p in artifact_paths(result):
        if since is not None and p.is_file() and p.stat().st_mtime < since:
            info = audit_audio(p) if p.suffix.lower() in AUDIO_SUFFIXES else {"file": str(p)}
            info["role"] = "input"
            evidence.append(info)
            continue
        if not p.exists():
            evidence.append({"file": str(p), "status": Status.FAIL.value, "reason": "claimed artifact missing"})
            status = Status.FAIL
            continue
        if p.is_file() and p.stat().st_size == 0:
            evidence.append({"file": str(p), "status": Status.FAIL.value, "reason": "empty file"})
            status = Status.FAIL
            continue
        if p.suffix.lower() in AUDIO_SUFFIXES and p.is_file():
            a = audit_audio(p)
            evidence.append(a)
            if a["status"] != Status.PASS_VERIFIED.value:
                status = Status.FAIL
        else:
            evidence.append({"file": str(p), "status": Status.PASS_VERIFIED.value, "bytes": p.stat().st_size})
    return status, evidence
