"""Major/minor key inference from chord coverage and phrase-level tonal evidence."""
from __future__ import annotations

MAJOR = (0, 2, 4, 5, 7, 9, 11)
MINOR = (0, 2, 3, 5, 7, 8, 10)
# Relative major/minor pairs, root of the major key, and circle-of-fifths signature.
SIGNATURES = (
    ("C", "A", 0, 0), ("G", "E", 7, 1), ("D", "B", 2, 2),
    ("A", "F#", 9, 3), ("E", "C#", 4, 4), ("B", "G#", 11, 5),
    ("F#", "D#", 6, 6), ("F", "D", 5, -1), ("Bb", "G", 10, -2),
    ("Eb", "C", 3, -3), ("Ab", "F", 8, -4), ("Db", "Bb", 1, -5),
)
LETTER_PCS = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def _scale_names(tonic_name: str, pitches: list[int]) -> list[str]:
    letters = "CDEFGAB"
    start = letters.index(tonic_name[0])
    names = []
    for i, pc in enumerate(pitches):
        letter = letters[(start + i) % 7]
        alteration = (pc - LETTER_PCS[letter] + 6) % 12 - 6
        names.append(letter + ("#" * alteration if alteration > 0 else "b" * -alteration))
    return names


def infer_key(chord_lines: list[list[dict]]) -> dict:
    chords = [chord for line in chord_lines for chord in line]
    if not chords or any(not line for line in chord_lines):
        raise ValueError("Key inference needs at least one chord per phrase.")
    candidates = []
    prefer_flats = any("b" in c["root_name"] for c in chords)
    for major_name, minor_name, major_root, fifths in SIGNATURES:
        if fifths == 6 and prefer_flats:
            major_name, minor_name, fifths = "Gb", "Eb", -6
        for mode, intervals in (("major", MAJOR), ("minor", MINOR)):
            tonic = major_root if mode == "major" else (major_root + 9) % 12
            ordered_scale = [(tonic + n) % 12 for n in intervals]
            scale = set(ordered_scale)
            outside = sum(len(set(c["chord_tones"]) - scale)
                          + 2 * (c["root_pc"] not in scale)
                          + (c["bass_pc"] not in scale) for c in chords)
            context = 0.5 * sum(c["root_pc"] == tonic for c in chords)
            context += float(chords[0]["root_pc"] == tonic)
            for line in chord_lines:
                context += 0.5 * (line[0]["root_pc"] == tonic)
                if line[-1]["root_pc"] == tonic:
                    context += 3
                    if len(line) > 1:
                        previous = (line[-2]["root_pc"] - tonic) % 12
                        context += 2 if previous == 7 else 0.75 if mode == "minor" and previous == 10 else 0
            tonic_name = major_name if mode == "major" else minor_name
            relative = f"{minor_name} minor" if mode == "major" else f"{major_name} major"
            candidates.append({
                "name": f"{tonic_name} {mode}", "tonic_name": tonic_name, "tonic_pc": tonic,
                "mode": mode, "fifths": fifths, "scale_tones": sorted(scale),
                "scale_notes": _scale_names(tonic_name, ordered_scale),
                "relative_key": relative, "outside": outside, "context": context,
            })
    # Coverage takes precedence; tonic frequency and cadences distinguish relative keys.
    candidates.sort(key=lambda c: (c["outside"], -c["context"], abs(c["fifths"])))
    selected = candidates[0]
    chromatic = list(dict.fromkeys(c["name"] for c in chords
                                  if set(c["chord_tones"]) - set(selected["scale_tones"])))
    return {k: v for k, v in selected.items() if k not in ("outside", "context")} | {
        "chromatic_chords": chromatic,
        "basis": "Chord-tone coverage across all lines; tonic emphasis and phrase-ending cadences. "
                 "Relative major/minor share a scale, so the tonal center is a preference, not certainty.",
    }
