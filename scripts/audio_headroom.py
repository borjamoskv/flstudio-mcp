"""True-peak headroom for exported audio (AGENTS.md acoustic gate).

Sample-peak normalisation is not enough: inter-sample peaks of band-limited
audio can exceed 0 dBTP even when every sample is below full scale. This
measures the true peak with polyphase oversampling (the same method as
antigravity_truth.audit_audio) and only ever attenuates.
"""

import numpy as np
from scipy.signal import resample_poly

DEFAULT_TARGET_DBTP = -1.0


def true_peak(x: np.ndarray, oversample: int = 4) -> float:
    x = np.asarray(x, dtype=np.float64)
    up = resample_poly(x, oversample, 1, axis=0)
    return float(max(np.max(np.abs(x)), np.max(np.abs(up))))


def limit_true_peak(x: np.ndarray, target_dbtp: float = DEFAULT_TARGET_DBTP, oversample: int = 4) -> np.ndarray:
    """Return x scaled so its true peak is <= target_dbtp (never amplifies)."""
    x = np.asarray(x, dtype=np.float64)
    tp = true_peak(x, oversample)
    limit = 10 ** (target_dbtp / 20.0)
    return x * (limit / tp) if tp > limit else x


def limit_audio(data, target_dbtp: float = DEFAULT_TARGET_DBTP):
    """dtype-preserving limiter for ``sf.write`` data.

    Float input is limited directly. Integer PCM is mapped to [-1, 1) by its
    full scale, limited, and converted back to the same dtype. Lists and other
    array-likes become float64 arrays.
    """
    arr = np.asarray(data)
    if np.issubdtype(arr.dtype, np.integer):
        info = np.iinfo(arr.dtype)
        full = float(-int(info.min)) if info.min < 0 else (info.max + 1) / 2.0
        offset = 0.0 if info.min < 0 else full
        y = limit_true_peak((arr.astype(np.float64) - offset) / full, target_dbtp)
        return np.clip(np.round(y * full + offset), info.min, info.max).astype(arr.dtype)
    if arr.dtype == object or arr.size == 0:
        return data
    out = limit_true_peak(arr, target_dbtp)
    return out.astype(arr.dtype) if np.issubdtype(arr.dtype, np.floating) else out


def _decode_pcm(raw: bytes, width: int, channels: int) -> np.ndarray:
    if width == 1:  # 8-bit WAV is unsigned
        return (np.frombuffer(raw, np.uint8).astype(np.float64) - 128.0).reshape(-1, channels) / 128.0
    if width == 2:
        return np.frombuffer(raw, "<i2").astype(np.float64).reshape(-1, channels) / 32768.0
    if width == 3:
        b = np.frombuffer(raw, np.uint8).reshape(-1, 3).astype(np.int32)
        v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        v = np.where(v & 0x800000, v - (1 << 24), v)
        return v.astype(np.float64).reshape(-1, channels) / 8388608.0
    if width == 4:
        return np.frombuffer(raw, "<i4").astype(np.float64).reshape(-1, channels) / 2147483648.0
    raise ValueError(f"unsupported sample width {width}")


def _encode_pcm(x: np.ndarray, width: int) -> bytes:
    flat = x.reshape(-1)
    if width == 1:
        return np.clip(np.round(flat * 128.0 + 128.0), 0, 255).astype(np.uint8).tobytes()
    if width == 2:
        return np.clip(np.round(flat * 32768.0), -32768, 32767).astype("<i2").tobytes()
    if width == 3:
        v = np.clip(np.round(flat * 8388608.0), -8388608, 8388607).astype("<i4")
        return v.view(np.uint8).reshape(-1, 4)[:, :3].tobytes()
    return np.clip(np.round(flat * 2147483648.0), -2147483648, 2147483647).astype("<i4").tobytes()


def limit_pcm_bytes(raw, writer, target_dbtp: float = DEFAULT_TARGET_DBTP) -> bytes:
    """Limiter for ``wave`` writers: ``wf.writeframes(limit_pcm_bytes(data, wf))``.

    Decodes the PCM with the writer's sample width and channel count, and only
    re-encodes when attenuation is needed, so material already within the
    ceiling (including dithered audio) is written bit-exact.
    """
    raw = bytes(raw)
    width, channels = writer.getsampwidth(), writer.getnchannels()
    if not raw or len(raw) % (width * channels):
        return raw
    x = _decode_pcm(raw, width, channels)
    tp = true_peak(x)
    if tp <= 10 ** (target_dbtp / 20.0):
        return raw
    return _encode_pcm(limit_true_peak(x, target_dbtp), width)


def shared_headroom_gain(signals, target_dbtp: float = DEFAULT_TARGET_DBTP) -> float:
    """One gain for a set of stems that must keep summing to the mix.

    Returns the largest gain <= 1 that brings every stem's true peak to
    <= target_dbtp, so stems are attenuated together and their balance holds.
    """
    limit = 10 ** (target_dbtp / 20.0)
    worst = max((true_peak(np.asarray(s, dtype=np.float64)) for s in signals), default=0.0)
    return min(1.0, limit / worst) if worst > 0 else 1.0
