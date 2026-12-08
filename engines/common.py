"""Shared helpers for vocal engines."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
MODELS_DIR = ROOT / "models"
OUTPUT_DIR = ROOT / "output"
MELODY_PATH = ROOT / "melody_data.json"


def load_melody(path: Path = MELODY_PATH) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def midi_to_hz(midi: float) -> float:
    return 440.0 * 2.0 ** ((midi - 69.0) / 12.0)


def syllable_onsets(melody: dict) -> list[float]:
    e = melody["eighth_note_s"]
    return [s["start_eighth"] * e for s in melody["syllables"]]


def words_from_syllables(melody: dict) -> list[tuple[str, int]]:
    """[(word, n_syllables), ...] in order, using each syllable's is_word_end flag."""
    words, count = [], 0
    for syl in melody["syllables"]:
        count += 1
        if syl["is_word_end"]:
            words.append((syl["word"], count))
            count = 0
    return words


def total_vocal_duration(melody: dict) -> float:
    last = melody["syllables"][-1]
    return (last["start_eighth"] + last["eighths"]) * melody["eighth_note_s"]


@dataclass
class RenderResult:
    audio: np.ndarray
    sample_rate: int
    notes: list[str] = field(default_factory=list)
    status: str = "ok"  # "ok" | "fallback"
    error: str | None = None
    extra_files: dict[str, str] = field(default_factory=dict)
    # Seconds of audio before the first note onset (e.g. pre-roll for leading consonants).
    onset_offset_s: float = 0.0


class VocalEngine:
    """Engine interface: load() is timed as model load, render() as inference."""

    key = "base"
    name = "Base"
    description = ""

    def load(self) -> None:  # pragma: no cover - interface
        raise NotImplementedError

    def render(self, melody: dict) -> RenderResult:  # pragma: no cover - interface
        raise NotImplementedError


def trim_silence(y: np.ndarray, top_db: float = 35.0) -> np.ndarray:
    import librosa

    if y.size == 0:
        return y
    yt, _ = librosa.effects.trim(y, top_db=top_db, frame_length=512, hop_length=128)
    return yt if yt.size > 0 else y


def fade(y: np.ndarray, sr: int, fade_in_s: float = 0.005, fade_out_s: float = 0.015) -> np.ndarray:
    y = y.copy()
    n_in = min(len(y), int(sr * fade_in_s))
    n_out = min(len(y), int(sr * fade_out_s))
    if n_in > 0:
        y[:n_in] *= np.linspace(0.0, 1.0, n_in)
    if n_out > 0:
        y[-n_out:] *= np.linspace(1.0, 0.0, n_out)
    return y


def place_segments(segments: list[np.ndarray], onsets_s: list[float], sr: int, total_s: float,
                   tail_s: float = 0.25) -> np.ndarray:
    """Overlap-add segments onto a timeline starting at t=0 (first syllable onset)."""
    n_total = int((total_s + tail_s) * sr)
    out = np.zeros(n_total, dtype=np.float64)
    for seg, onset in zip(segments, onsets_s):
        start = int(round(onset * sr))
        end = min(n_total, start + len(seg))
        if end > start:
            out[start:end] += seg[: end - start]
    return out.astype(np.float32)


def _vibrato(n_frames: int, frame_period_ms: float, rate_hz: float = 5.5, depth_cents: float = 18.0,
             delay_s: float = 0.18) -> np.ndarray:
    t = np.arange(n_frames) * frame_period_ms / 1000.0
    ramp = np.clip((t - delay_s) / 0.15, 0.0, 1.0)
    return 2.0 ** (depth_cents * ramp * np.sin(2 * np.pi * rate_hz * t) / 1200.0)


def singify(y: np.ndarray, sr: int, midi: float, target_s: float, frame_period_ms: float = 5.0,
            vibrato: bool = True, max_onset_s: float = 0.09, max_coda_s: float = 0.08) -> np.ndarray:
    """Re-pitch a spoken syllable to a flat MIDI note and fit it to target_s.

    Uses the WORLD vocoder (pyworld): consonant onset/coda frames keep their natural length and only
    the voiced nucleus is stretched, so the syllable stays intelligible while sustaining the note.
    Falls back to librosa time-stretch + pitch-shift if pyworld is not installed.
    """
    y = np.asarray(y, dtype=np.float64)
    target_hz = midi_to_hz(midi)
    try:
        import pyworld as pw
    except ImportError:
        return _singify_librosa(y, sr, midi, target_s)

    f0, t = pw.harvest(y, sr, f0_floor=60.0, f0_ceil=500.0, frame_period=frame_period_ms)
    sp = pw.cheaptrick(y, f0, t, sr)
    ap = pw.d4c(y, f0, t, sr)
    n_src = len(f0)
    n_tgt = max(2, int(round(target_s * 1000.0 / frame_period_ms)))

    voiced = np.where(f0 > 0)[0]
    if voiced.size == 0:
        # Unvoiced syllable: plain linear stretch, no pitch.
        idx = np.linspace(0, n_src - 1, n_tgt)
        src_idx = np.round(idx).astype(int)
        out_f0 = np.zeros(n_tgt)
    else:
        v0, v1 = voiced[0], voiced[-1]
        max_on = int(max_onset_s * 1000 / frame_period_ms)
        max_co = int(max_coda_s * 1000 / frame_period_ms)
        onset = min(v0, max_on, n_tgt // 3)
        coda = min(n_src - 1 - v1, max_co, n_tgt // 4)
        on_src = np.arange(v0 - onset, v0) if onset > 0 else np.array([], dtype=int)
        co_src = np.arange(v1 + 1, v1 + 1 + coda) if coda > 0 else np.array([], dtype=int)
        n_mid = max(1, n_tgt - len(on_src) - len(co_src))
        mid_src = np.round(np.linspace(v0, v1, n_mid)).astype(int)
        src_idx = np.concatenate([on_src, mid_src, co_src]).astype(int)
        src_idx = np.clip(src_idx, 0, n_src - 1)
        n_tgt = len(src_idx)
        out_f0 = np.where(f0[src_idx] > 0, target_hz, 0.0)
        # Fill small unvoiced gaps inside the nucleus so the note sustains.
        mid_slice = slice(len(on_src), len(on_src) + n_mid)
        out_f0[mid_slice] = target_hz
        if vibrato:
            out_f0 = out_f0 * _vibrato(n_tgt, frame_period_ms)

    out_sp = np.ascontiguousarray(sp[src_idx])
    out_ap = np.ascontiguousarray(ap[src_idx])
    out = pw.synthesize(np.ascontiguousarray(out_f0), out_sp, out_ap, sr, frame_period_ms)
    n_samples = int(round(target_s * sr))
    out = out[:n_samples] if len(out) >= n_samples else np.pad(out, (0, n_samples - len(out)))
    return fade(out.astype(np.float32), sr)


def _singify_librosa(y: np.ndarray, sr: int, midi: float, target_s: float) -> np.ndarray:
    import librosa

    f0, voiced, _ = librosa.pyin(y, fmin=60, fmax=500, sr=sr, frame_length=1024)
    src_hz = np.nanmedian(f0[voiced]) if np.any(voiced) else midi_to_hz(midi)
    steps = 12.0 * np.log2(midi_to_hz(midi) / src_hz)
    rate = max(1e-3, len(y) / (target_s * sr))
    y2 = librosa.effects.time_stretch(y.astype(np.float32), rate=rate)
    y2 = librosa.effects.pitch_shift(y2, sr=sr, n_steps=float(steps))
    n = int(round(target_s * sr))
    y2 = y2[:n] if len(y2) >= n else np.pad(y2, (0, n - len(y2)))
    return fade(y2.astype(np.float32), sr)


def split_by_energy(y: np.ndarray, sr: int, n_parts: int) -> list[np.ndarray]:
    """Split a spoken word into n_parts syllables at RMS-energy valleys."""
    if n_parts <= 1:
        return [y]
    import librosa

    hop = 128
    rms = librosa.feature.rms(y=y, frame_length=512, hop_length=hop)[0]
    rms = np.convolve(rms, np.ones(5) / 5, mode="same")
    n = len(rms)
    cuts = []
    for k in range(1, n_parts):
        center = int(n * k / n_parts)
        lo = max(1, center - n // (2 * n_parts))
        hi = min(n - 1, center + n // (2 * n_parts))
        if hi <= lo:
            cuts.append(center)
            continue
        cuts.append(lo + int(np.argmin(rms[lo:hi])))
    bounds = [0] + [c * hop for c in sorted(cuts)] + [len(y)]
    return [y[bounds[i]:bounds[i + 1]] for i in range(n_parts)]
