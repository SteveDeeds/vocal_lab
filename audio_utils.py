"""Loudness normalization and resampling helpers shared by benchmark.py and synth_backing.py."""
from __future__ import annotations

import numpy as np

TARGET_SR = 44100
TARGET_LUFS = -16.0
PEAK_CEILING_DBFS = -1.0


def resample(y: np.ndarray, sr: int, target_sr: int = TARGET_SR) -> np.ndarray:
    if sr == target_sr:
        return y.astype(np.float32)
    from math import gcd

    from scipy.signal import resample_poly

    g = gcd(sr, target_sr)
    return resample_poly(y, target_sr // g, sr // g).astype(np.float32)


def normalize_lufs(y: np.ndarray, sr: int, target_lufs: float = TARGET_LUFS) -> tuple[np.ndarray, dict]:
    """Normalize integrated loudness (ITU-R BS.1770 via pyloudnorm), then guard peaks at -1 dBFS."""
    import pyloudnorm as pyln

    y = np.nan_to_num(y.astype(np.float64))
    meter = pyln.Meter(sr)
    measured = meter.integrated_loudness(y) if len(y) >= int(0.4 * sr) else float("-inf")
    info = {"input_lufs": None if not np.isfinite(measured) else round(float(measured), 2)}
    if np.isfinite(measured):
        y = y * 10 ** ((target_lufs - measured) / 20.0)
    ceiling = 10 ** (PEAK_CEILING_DBFS / 20.0)
    peak = float(np.max(np.abs(y))) if y.size else 0.0
    if peak > ceiling:
        y = y * (ceiling / peak)
        info["peak_limited_db"] = round(20 * np.log10(ceiling / peak), 2)
    out_lufs = meter.integrated_loudness(y) if len(y) >= int(0.4 * sr) else float("-inf")
    info["output_lufs"] = None if not np.isfinite(out_lufs) else round(float(out_lufs), 2)
    return y.astype(np.float32), info
