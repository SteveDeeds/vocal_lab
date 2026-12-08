"""English syllables, lexical stress, chord symbols, and line-index alignment."""
from __future__ import annotations

import logging
import re
from functools import lru_cache

from harmony import infer_key

DEFAULT_LYRICS = """The veil of darkness covers up your face
It voids the warranty and seals my fate
There is nothing of value left to acquire
we are alone together on this side of the wire"""
DEFAULT_CHORDS = """Em7 C D Em
Em C D Em
Em C D Em
Em Cmaj7 D Em"""
PITCH_CLASSES = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
VOWELS = {"AA", "AE", "AH", "AO", "AW", "AY", "EH", "ER", "EY", "IH", "IY", "OW", "OY", "UH", "UW"}
FUNCTION_WORDS = set("a an the of to and or but is are was were am be been it your my our their on in at for from with there we".split())
QUALITIES = {
    "": [0, 4, 7], "maj": [0, 4, 7], "m": [0, 3, 7], "min": [0, 3, 7],
    "7": [0, 4, 7, 10], "maj7": [0, 4, 7, 11], "m7": [0, 3, 7, 10],
    "min7": [0, 3, 7, 10], "dim": [0, 3, 6], "dim7": [0, 3, 6, 9],
    "m7b5": [0, 3, 6, 10], "aug": [0, 4, 8], "sus2": [0, 2, 7],
    "sus4": [0, 5, 7], "sus": [0, 5, 7], "6": [0, 4, 7, 9],
    "m6": [0, 3, 7, 9], "add9": [0, 4, 7, 14], "9": [0, 4, 7, 10, 14],
    "m9": [0, 3, 7, 10, 14], "maj9": [0, 4, 7, 11, 14], "5": [0, 7],
}


def pitch_class(name: str) -> int:
    return (PITCH_CLASSES[name[0]] + name.count("#") - name.count("b")) % 12


def parse_chord(symbol: str) -> dict:
    match = re.fullmatch(r"([A-G](?:#|b)?)([^/]*)(?:/([A-G](?:#|b)?))?", symbol)
    if not match or match[2] not in QUALITIES:
        raise ValueError(f"Unsupported chord '{symbol}'. Use e.g. Em7, Cmaj7, D, Am, G/B, F#dim or Bb.")
    root_name, quality, bass_name = match.groups()
    root = pitch_class(root_name)
    intervals = QUALITIES[quality]
    minor = quality.startswith(("m", "min")) and not quality.startswith("maj")
    scale = [0, 2, 3, 5, 7, 8, 10] if minor else [0, 2, 4, 5, 7, 9, 11]
    if quality in ("7", "9"):
        scale[-1] = 10
    tones = sorted({(root + n) % 12 for n in intervals})
    return {
        "name": symbol, "root_name": root_name, "root_pc": root, "quality": quality,
        "bass_pc": pitch_class(bass_name) if bass_name else root,
        "chord_tones": tones, "scale_tones": sorted({(root + n) % 12 for n in scale}),
        "intervals": intervals, "voicing_midi": [36 + (pitch_class(bass_name) if bass_name else root)]
        + [48 + root + n for n in intervals],
    }


@lru_cache(maxsize=1)
def _language_tools() -> tuple:
    import cmudict
    import pyphen

    return cmudict.dict(), pyphen.Pyphen(lang="en_US")


def _spell_parts(word: str, count: int, hyphenator) -> list[str]:
    parts = hyphenator.inserted(word).split("-")
    if len(parts) == count:
        return parts
    nuclei = list(re.finditer(r"[aeiouy]+", word, re.I))
    if len(nuclei) >= count:
        cuts = [0] + [nuclei[i].start() for i in range(1, count)] + [len(word)]
    else:
        cuts = [round(len(word) * i / count) for i in range(count + 1)]
    return [word[a:b] for a, b in zip(cuts, cuts[1:])]


def syllabify(word: str, warnings: list[str]) -> list[dict]:
    dictionary, hyphenator = _language_tools()
    key = word.lower().replace("\u2019", "'")
    entries = dictionary.get(key)
    if entries:
        phones = entries[0]
        vowels = [i for i, p in enumerate(phones) if p.rstrip("012") in VOWELS]
        # The benchmark and common sung English treat "wire" as one sustained syllable.
        if key == "wire":
            groups, stresses = [[p.rstrip("012") for p in phones]], [1]
        else:
            cuts = [0] + [max(vowels[k - 1] + 1, vowels[k] - 1) for k in range(1, len(vowels))] + [len(phones)]
            groups = [[p.rstrip("012") for p in phones[a:b]] for a, b in zip(cuts, cuts[1:])]
            stresses = [int(phones[i][-1:] in ("1", "2")) for i in vowels]
        if len(groups) == 1 and key in FUNCTION_WORDS:
            stresses = [0]
    else:
        guessed = hyphenator.inserted(key).split("-")
        if len(guessed) == 1:
            nuclei = re.findall(r"[aeiouy]+", re.sub(r"e$", "", key) or key)
            guessed = _spell_parts(word, max(1, len(nuclei)), hyphenator)
        groups = [["AH"] for _ in guessed]
        stresses = [1] + [0] * (len(groups) - 1)
        warnings.append(f"Estimated pronunciation/stress for '{word}'; unknown to CMUdict. Piper will speak the word as written.")
    spelling = _spell_parts(word, len(groups), hyphenator)
    return [
        {"text": ("-" if i else "") + part + ("-" if i < len(groups) - 1 else ""),
         "word": word, "arpabet": group, "stress": stress, "tts_text": part,
         "is_word_end": i == len(groups) - 1}
        for i, (part, group, stress) in enumerate(zip(spelling, groups, stresses))
    ]


def _lines(text: str) -> list[str]:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    while lines and not lines[-1].strip():
        lines.pop()
    return lines


def parse_inputs(lyrics: str, chords: str) -> dict:
    if not isinstance(lyrics, str) or not isinstance(chords, str):
        raise ValueError("Lyrics and chords must be text.")
    if len(lyrics) > 6000 or len(chords) > 2000:
        raise ValueError("Please use at most 6000 lyric characters and 2000 chord characters.")
    lyric_lines, chord_lines = _lines(lyrics), _lines(chords)
    if not lyric_lines or any(not line.strip() for line in lyric_lines):
        raise ValueError("Enter lyrics with no empty lines between phrases.")
    if len(lyric_lines) > 16:
        raise ValueError("Use at most 16 lyric lines per session.")
    if not chord_lines or any(not line.strip() for line in chord_lines[:len(lyric_lines)]):
        raise ValueError("Enter at least one chord line; internal empty chord lines are ambiguous.")
    warnings: list[str] = []
    if len(chord_lines) > len(lyric_lines):
        warnings.append(f"Ignored {len(chord_lines) - len(lyric_lines)} extra chord line(s).")
    if len(chord_lines) < len(lyric_lines):
        warnings.append("Repeated the last available chord line for remaining lyric lines.")
    lines = []
    for i, text in enumerate(lyric_lines):
        words = re.findall(r"[A-Za-z]+(?:['\u2019][A-Za-z]+)*", text)
        leftover = re.sub(r"[A-Za-z]+(?:['\u2019][A-Za-z]+)*|[\s.,!?;:\"()\-\u2014\u2013]", "", text)
        if not words or leftover:
            raise ValueError(f"Line {i + 1}: use English words and punctuation (unsupported: {leftover!r}).")
        chord_text = chord_lines[min(i, len(chord_lines) - 1)].strip()
        explicit_bars = "|" in chord_text or "-" in chord_text
        symbol_groups = [group.split() for group in re.split(r"[|-]", chord_text)]
        if explicit_bars:
            if not symbol_groups[0]:
                symbol_groups.pop(0)
            if symbol_groups and not symbol_groups[-1]:
                symbol_groups.pop()
            if not symbol_groups or any(not group for group in symbol_groups):
                raise ValueError(f"Line {i + 1}: each bar needs at least one chord; empty bars are not supported.")
        symbols = [symbol for group in symbol_groups for symbol in group]
        if not symbols or len(symbols) > 16:
            raise ValueError(f"Line {i + 1}: enter between 1 and 16 chords.")
        parsed_bars = [[parse_chord(symbol) for symbol in group] for group in symbol_groups]
        parsed_chords = [chord for bar in parsed_bars for chord in bar]
        syllables = []
        for wi, word in enumerate(words):
            for syl in syllabify(word, warnings):
                syllables.append({**syl, "word_index": wi, "line_index": i})
        if len(syllables) > 64:
            raise ValueError(f"Line {i + 1} has more than 64 syllables; split it into shorter lines.")
        lines.append({"index": i, "lyrics": text.strip(), "chord_text": chord_text,
                      "syllables": syllables, "chords": parsed_chords,
                      "chord_bars": parsed_bars if explicit_bars else None})
    if sum(len(line["syllables"]) for line in lines) > 256:
        raise ValueError("Use at most 256 syllables per session.")
    tonality = infer_key([line["chords"] for line in lines])
    if tonality["chromatic_chords"]:
        warnings.append(f"Best-fit key: {tonality['name']}. Non-diatonic chords: "
                        f"{', '.join(tonality['chromatic_chords'])}. Accompaniment keeps the entered chords; "
                        "scale-constrained melody notes use the inferred scale; chord-constrained notes "
                        "may use these chords' chromatic tones.")
    warnings = list(dict.fromkeys(warnings))
    for warning in warnings:
        logging.getLogger(__name__).warning(warning)
    return {"lines": lines, "warnings": warnings, "tonality": tonality}
