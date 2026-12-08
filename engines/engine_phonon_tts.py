"""Piper TTS (whole line, with phoneme alignments) -> syllable slices -> WORLD pitch contour."""
from __future__ import annotations

import logging

import numpy as np

from .common import (MODELS_DIR, RenderResult, VocalEngine, place_segments, singify, split_by_energy,
                     syllable_onsets, total_vocal_duration, trim_silence, words_from_syllables)

MODEL = MODELS_DIR / "piper" / "en_US-ryan-medium.onnx"
IPA_VOWELS = set("aeiouyæɐɑɒɔəɘɚɛɜɝɞɤɨɪʉʊʌʏøœɵ")
IGNORED = {"^", "$", "ˈ", "ˌ", "ː", "ʲ", "_"}
STRESS = {"ˈ", "ˌ"}
LENGTH = {"ː", "ʲ"}
ARPABET_VOWELS = {"AA", "AE", "AH", "AO", "AW", "AX", "AY", "EH", "ER", "EY", "IH", "IY", "OW", "OY", "UH", "UW"}


def _is_vowel(ph: str) -> bool:
    return any(ch in IPA_VOWELS for ch in ph)


class PiperEngine(VocalEngine):
    key = "piper_tts"
    name = "Piper TTS (alignment-sliced) + WORLD pitch contour"
    description = ("piper-tts 'en_US-ryan-medium' speaks the whole line once; per-phoneme alignments slice it "
                   "into syllables, which pyworld re-pitches and fits to the melody.")

    def __init__(self) -> None:
        self.voice = None
        self.alignments = True
        self.alignment_error: str | None = None
        self._slice_cache: dict[tuple, tuple[list[np.ndarray], int, str]] = {}

    def load(self) -> None:
        if not MODEL.exists():
            raise FileNotFoundError(f"Piper voice missing ({MODEL.name}). Run: python setup_voicebanks.py")
        from piper import PiperVoice

        try:
            self.voice = PiperVoice.load(str(MODEL), include_alignments=True)
        except Exception as exc:
            self.alignments = False
            self.alignment_error = f"{type(exc).__name__}: {exc}"
            logging.getLogger(__name__).warning("Piper alignments unavailable: %s", self.alignment_error)
            self.voice = PiperVoice.load(str(MODEL))

    def _syllable_slices(self, melody: dict, text: str) -> tuple[list[np.ndarray], int, str]:
        chunks = list(self.voice.synthesize(text, include_alignments=self.alignments))
        if not chunks:
            raise RuntimeError(f"Piper returned no audio for {text!r}.")
        sr = chunks[0].sample_rate
        audio = np.concatenate([c.audio_float_array for c in chunks]).astype(np.float32)
        aligns = [a for c in chunks for a in (c.phoneme_alignments or [])]
        words_meta = words_from_syllables(melody)
        if aligns:
            total = sum(int(a.num_samples) for a in aligns)
            scale = len(audio) / total if total else 1.0
            # phones: (ipa, start_sample, end_sample, word_index)
            pos, word_i, phones, pending = 0, 0, [], None
            for a in aligns:
                n = int(a.num_samples)
                s, e = int(pos * scale), int((pos + n) * scale)
                if a.phoneme == " ":
                    word_i += 1
                elif a.phoneme in STRESS:
                    pending = s if pending is None else pending  # stress mark: belongs to the next phone
                elif a.phoneme in IGNORED:
                    if phones and a.phoneme in LENGTH:  # length/palatal marks extend the previous phone
                        p = phones[-1]
                        phones[-1] = (p[0], p[1], e, p[3])
                else:
                    phones.append((a.phoneme, s if pending is None else pending, e, word_i))
                    pending = None
                pos += n
            vowel_pos = [i for i, p in enumerate(phones) if _is_vowel(p[0])]
            expected = [sum(1 for ph in s["arpabet"] if ph in ARPABET_VOWELS) for s in melody["syllables"]]
            if len(vowel_pos) == sum(expected) and all(expected):
                # First/last vowel index of each syllable.
                firsts, lasts, k = [], [], 0
                for cnt in expected:
                    firsts.append(vowel_pos[k])
                    lasts.append(vowel_pos[k + cnt - 1])
                    k += cnt
                starts = [0]
                for i in range(1, len(expected)):
                    lo, hi = lasts[i - 1] + 1, firsts[i]  # consonant cluster phones[lo:hi]
                    cut = hi - 1 if hi > lo else hi  # maximal-onset: one consonant to the next syllable
                    for j in range(lo, hi):
                        if phones[j][3] != phones[lo - 1][3]:
                            cut = j  # an explicit word boundary wins
                            break
                    starts.append(cut)
                ends = starts[1:] + [len(phones)]
                segs = [audio[phones[s][1]:phones[e - 1][2]] for s, e in zip(starts, ends)]
                return segs, sr, "phoneme alignments (vowel-nucleus syllabification)"
        # Fallback: synthesize each word and split multi-syllable words at energy valleys.
        segs = []
        for word, n_syl in words_meta:
            wav = np.concatenate([c.audio_float_array for c in self.voice.synthesize(word)]).astype(np.float32)
            segs.extend(split_by_energy(trim_silence(wav), sr, n_syl))
        reason = self.alignment_error or "phoneme vowel count did not match the requested syllabification"
        return segs, sr, f"per-word synthesis + energy-valley split ({reason})"

    def render(self, melody: dict) -> RenderResult:
        text = " ".join(w for w, _ in words_from_syllables(melody))
        key = (text, tuple(tuple(s["arpabet"]) for s in melody["syllables"]))
        if key not in self._slice_cache:
            self._slice_cache[key] = self._syllable_slices(melody, text)
        slices, sr, method = self._slice_cache[key]
        if len(slices) != len(melody["syllables"]):
            raise RuntimeError(f"Piper produced {len(slices)} slices for {len(melody['syllables'])} syllables.")
        segments = [singify(seg, sr, syl["midi"], syl["duration_s"])
                    for seg, syl in zip(slices, melody["syllables"])]
        out = place_segments(segments, syllable_onsets(melody), sr, total_vocal_duration(melody))
        return RenderResult(audio=out, sample_rate=sr, notes=[f"Spoken text: '{text}'", f"Slicing: {method}"])


def create() -> VocalEngine:
    return PiperEngine()
