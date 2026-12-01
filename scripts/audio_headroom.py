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
