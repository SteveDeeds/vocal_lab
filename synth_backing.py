"""Soft reference chord pad + click (Em -> Cmaj7 -> D -> Em) and vocal/backing mixing.

Run directly to write output/backing.wav:  python synth_backing.py
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from audio_utils import TARGET_SR, normalize_lufs
from engines.common import OUTPUT_DIR, load_melody, midi_to_hz

BACKING_LUFS = -24.0   # pad sits well under the -16 LUFS vocal
VOCAL_GAIN_DB = 0.0


def lead_in_s(melody: dict) -> float:
    return melody["accompaniment"]["lead_in_eighths"] * melody["eighth_note_s"]


def backing_length_s(melody: dict) -> float:
    e = melody["eighth_note_s"]
    end_eighth = max(c["start_eighth"] + c["eighths"] for c in melody["chords"])
    return lead_in_s(melody) + end_eighth * e + melody["accompaniment"]["tail_s"]


def _pad_voice(hz: float, n: int, sr: int, rng: np.random.Generator) -> np.ndarray:
    t = np.arange(n) / sr
    out = np.zeros(n)
    for detune in (-6.0, 0.0, 6.0):  # cents
        f = hz * 2 ** (detune / 1200)
        ph = rng.uniform(0, 2 * np.pi)
        # Band-limited-ish soft saw: a few decaying harmonics.
        out += sum(np.sin(k * (2 * np.pi * f * t) + ph * k) / k ** 1.5 for k in range(1, 9) if k * f < sr / 2.5)
    return out / 3.0


def render_backing(melody: dict, sr: int = TARGET_SR) -> np.ndarray:
    from scipy.signal import butter, sosfilt

    rng = np.random.default_rng(3)
    e = melody["eighth_note_s"]
    lead = lead_in_s(melody)
    n_total = int(backing_length_s(melody) * sr)
    pad = np.zeros(n_total)
    release = 0.35
    for c in melody["chords"]:
        start = int((lead + c["start_eighth"] * e) * sr)
        length = int((c["eighths"] * e + release) * sr)
        length = min(length, n_total - start)
        t = np.arange(length) / sr
        hold = c["eighths"] * e
        env = np.clip(t / 0.08, 0, 1) * np.clip(1 - (t - hold) / release, 0, 1)
        chord = sum(_pad_voice(midi_to_hz(m), length, sr, rng) * (1.3 if m < 45 else 1.0) for m in c["voicing_midi"])
        pad[start:start + length] += chord * env
    pad = sosfilt(butter(2, 1800, fs=sr, output="sos"), pad)

    click = np.zeros(n_total)
    every = melody["accompaniment"]["click_every_eighths"]
    end_eighth = max(c["start_eighth"] + c["eighths"] for c in melody["chords"])
    lead_eighths = melody["accompaniment"]["lead_in_eighths"]
    tick_len = int(0.03 * sr)
    tt = np.arange(tick_len) / sr
    pickup = melody.get("pickup_eighths", 1)
    first_beat = (lead_eighths + pickup) % every
    for k in np.arange(first_beat, lead_eighths + end_eighth, every):
        start = int(k * e * sr)
        if start + tick_len > n_total:
            break
        downbeat = ((k - lead_eighths - pickup) % 8) == 0
        freq, amp = (1500.0, 0.5) if downbeat else (1000.0, 0.3)
        click[start:start + tick_len] += amp * np.sin(2 * np.pi * freq * tt) * np.exp(-tt / 0.006)

    pad /= np.max(np.abs(pad)) + 1e-9
    mix = 0.85 * pad + 0.25 * click
    out, _ = normalize_lufs(mix.astype(np.float32), sr, BACKING_LUFS)
    return out


def mix_with_backing(vocal: np.ndarray, onset_offset_s: float, backing: np.ndarray, melody: dict,
                     sr: int = TARGET_SR) -> tuple[np.ndarray, dict]:
    """Place the vocal so its first note onset lands on the pickup after the lead-in; normalize the mix."""
    start = int(round((lead_in_s(melody) - onset_offset_s) * sr))
    if start < 0:
        vocal, start = vocal[-start:], 0
    n = max(len(backing), start + len(vocal))
    out = np.zeros(n, dtype=np.float64)
    out[: len(backing)] += backing
    out[start:start + len(vocal)] += vocal * 10 ** (VOCAL_GAIN_DB / 20)
    return normalize_lufs(out.astype(np.float32), sr)


def write_backing(path: Path | None = None) -> Path:
    import soundfile as sf

    melody = load_melody()
    path = path or OUTPUT_DIR / "backing.wav"
    path.parent.mkdir(exist_ok=True)
    sf.write(str(path), render_backing(melody), TARGET_SR, subtype="PCM_16")
    return path


if __name__ == "__main__":
    print(f"Wrote {write_backing()}")
