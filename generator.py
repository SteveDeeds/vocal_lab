"""Melody generation entry point and validated editing/render assembly."""
from __future__ import annotations

import copy
import logging
import math
import re

from melody_templates import RANGES, generate_variations, note_name
from parser import syllabify


def build_custom_variation(source: dict, edits: list, vocal_octave: str,
                           line_index: int | None = None) -> tuple[dict, list[str]]:
    """Apply validated edits without regenerating the source's timing or harmony."""
    if not isinstance(edits, list) or len(edits) != len(source["syllables"]):
        raise ValueError("Custom must retain the source idea's syllable count.")
    low, high = RANGES[vocal_octave]
    if line_index is not None and (type(line_index) is not int or not 0 <= line_index < len(source["lines"])):
        raise ValueError("line_index must identify a line in this session.")
    end = max([c["start_eighth"] + c["eighths"] for c in source["chords"]] +
              [line["end_eighth"] for line in source["lines"]])
    notes, previous_end = [], 0.0
    for i, (original, edit) in enumerate(zip(source["syllables"], edits)):
        if not isinstance(edit, dict):
            raise ValueError(f"Invalid Custom note {i + 1}.")
        text, midi = edit.get("text"), edit.get("midi")
        start, length = edit.get("start_eighth"), edit.get("eighths")
        if (not isinstance(text, str) or len(text) > 80 or
                not re.fullmatch(r"-?[A-Za-z]+(?:['\u2019][A-Za-z]+)*-?", text) or
                type(midi) is not int or not low <= midi <= high or
                any(type(v) not in (int, float) or not math.isfinite(v) or v * 2 % 1
                    for v in (start, length))):
            raise ValueError(f"Note {i + 1}: use an English syllable, the vocal range, and the sixteenth-note grid.")
        if line_index is not None and original["line_index"] == line_index:
            line = source["lines"][line_index]
            minimum = line["start_eighth"] - 8
            if i and source["syllables"][i - 1]["line_index"] == line_index:
                minimum = previous_end
            maximum = line["end_eighth"]
        elif line_index is not None and i and source["syllables"][i - 1]["line_index"] == line_index:
            minimum, maximum = original["start_eighth"], end
        else:
            minimum, maximum = previous_end, end
        if start < minimum or length < 0.5 or start + length > maximum:
            raise ValueError(f"Note {i + 1}: notes must stay in order, not overlap, and fit within the song.")
        previous_end = start + length
        chord = next((c["name"] for c in source["chords"]
                      if c["start_eighth"] <= start < c["start_eighth"] + c["eighths"]), "(no chord)")
        notes.append({**original, "text": text, "midi": midi, "note": note_name(midi),
                      "start_eighth": start, "eighths": length,
                      "duration_s": length * 30 / source["tempo_bpm"], "chord": chord})

    warnings: list[str] = []
    groups: dict[tuple[int, int], list[dict]] = {}
    for note in notes:
        groups.setdefault((note["line_index"], note["word_index"]), []).append(note)
    for group in groups.values():
        word = "".join(n["text"].strip("-") for n in group)
        if word == group[0]["word"]:
            continue
        pronunciation = syllabify(word, warnings)
        if len(pronunciation) != len(group):
            raise ValueError(f"'{word}' has {len(pronunciation)} syllables; this word needs {len(group)} notes. "
                             "Keep the original word's syllable count.")
        for note, syl in zip(group, pronunciation):
            note.update({k: v for k, v in syl.items() if k != "text"})
    for warning in warnings:
        logging.getLogger(__name__).warning(warning)
    lines = copy.deepcopy(source["lines"])
    for line in lines:
        line["lyrics"] = " ".join(group[0]["word"] for (li, _), group in groups.items() if li == line["index"])
    pickup = source["pickup_eighths"]
    melody = {
        "title": "Custom vocals", "lyric_line": "\n".join(line["lyrics"] for line in lines),
        "tempo_bpm": source["tempo_bpm"], "eighth_note_s": 30 / source["tempo_bpm"],
        "time_signature": "4/4", "tonality": copy.deepcopy(source["tonality"]),
        "pickup_eighths": pickup, "syllables": notes, "chords": copy.deepcopy(source["chords"]),
        "accompaniment": {"lead_in_eighths": 8 - pickup if pickup else 8,
                          "tail_s": 1.2, "click_every_eighths": 2},
    }
    return {"id": "custom_render", "name": "Custom vocals",
            "description": f"User-edited copy of {source['name']}.", "lines": lines, "melody": melody}, warnings


def build_harmonies(notes: list[dict], parts: list) -> list[dict]:
    """Derive harmony lyrics and timing from validated melody notes, accepting only pitches."""
    if not isinstance(parts, list):
        raise ValueError("Harmony parts must be a list.")
    harmonies = []
    for part in parts:
        if (not isinstance(part, dict) or part.get("name") not in ("Harmony above", "Harmony below")
                or not isinstance(part.get("pitches"), list) or len(part["pitches"]) != len(notes)
                or any(type(pitch) is not int or not 0 <= pitch <= 127 for pitch in part["pitches"])):
            raise ValueError("Each harmony needs a name and one MIDI pitch (0-127) per melody note.")
        harmonies.append({
            "name": part["name"], "pitches": list(part["pitches"]),
            "syllables": [{**note, "midi": pitch, "note": note_name(pitch)}
                          for note, pitch in zip(notes, part["pitches"])],
        })
    return harmonies


def build_song_render(manifest: dict, drafts: list, line_index: int | None = None) -> tuple[dict, list[str]]:
    """Assemble independently edited lines on a shared bar grid, retaining pickups."""
    count = len(manifest["variations"][0]["lines"])
    if not isinstance(drafts, list) or len(drafts) != count:
        raise ValueError("Provide one edited draft for each song line.")
    if line_index is not None and (type(line_index) is not int or not 0 <= line_index < count):
        raise ValueError("Choose a valid line to render.")
    notes, chords, lines, warnings, harmonies = [], [], [], [], []
    cursor = None
    for index in range(count):
        if line_index is not None and index != line_index:
            continue
        draft = drafts[index]
        if not isinstance(draft, dict):
            raise ValueError(f"Invalid draft for line {index + 1}.")
        source = next((v for v in manifest["variations"] if v["id"] == draft.get("source_id")), None)
        if source is None:
            raise ValueError(f"Unknown source idea for line {index + 1}.")
        original = [s for s in source["syllables"] if s["line_index"] == index]
        edits = draft.get("syllables")
        if not isinstance(edits, list) or len(edits) != len(original):
            raise ValueError(f"Line {index + 1} must retain its syllable count.")
        selected = iter(edits)
        merged = [next(selected) if s["line_index"] == index else s for s in source["syllables"]]
        variation, messages = build_custom_variation(
            {**source, "tonality": source.get("tonality", manifest["tonality"])},
            merged, manifest["input"]["vocal_octave"], line_index=index)
        warnings.extend(messages)
        line = variation["lines"][index]
        part = [s for s in variation["melody"]["syllables"] if s["line_index"] == index]
        start = min(line["start_eighth"], part[0]["start_eighth"])
        if any(s["start_eighth"] < line["start_eighth"] - 8 or s["start_eighth"] + s["eighths"] > line["end_eighth"]
               for s in part):
            raise ValueError(f"Line {index + 1}: notes must stay inside the line editor's bounds.")
        bar_start = line["start_eighth"] - start if cursor is None else cursor
        shift = bar_start - line["start_eighth"]
        while notes and part[0]["start_eighth"] + shift < notes[-1]["start_eighth"] + notes[-1]["eighths"]:
            bar_start += 8
            shift += 8
        if cursor is not None and bar_start > cursor:
            warnings.append(f"Added a bar before line {index + 1} to preserve its pickup without overlapping vocals.")
            if chords:
                chords[-1]["eighths"] += bar_start - cursor
        chord_start = start if cursor is None else line["start_eighth"]
        for chord in source["chords"]:
            a, b = max(chord_start, chord["start_eighth"]), min(
                line["end_eighth"], chord["start_eighth"] + chord["eighths"])
            if b > a:
                chords.append({**chord, "start_eighth": a + shift, "eighths": b - a})
        if cursor is None and chords and chords[0]["start_eighth"] > 0:
            chords[0]["eighths"] += chords[0]["start_eighth"]
            chords[0]["start_eighth"] = 0
        shifted = [{**s, "start_eighth": s["start_eighth"] + shift} for s in part]
        harmonies.extend(build_harmonies(shifted, draft.get("harmonies", [])))
        notes.extend(shifted)
        cursor = line["end_eighth"] + shift
        lines.append({**line, "start_eighth": bar_start, "end_eighth": cursor})
    for index, note in enumerate(notes):
        note["index"] = index
    pickup = lines[0]["start_eighth"]
    title = "Song vocals" if line_index is None else f"Line {line_index + 1} vocals"
    melody = {
        "title": title, "lyric_line": "\n".join(l["lyrics"] for l in lines),
        "tempo_bpm": manifest["input"]["bpm"], "eighth_note_s": 30 / manifest["input"]["bpm"],
        "time_signature": "4/4", "tonality": copy.deepcopy(manifest["tonality"]),
        "pickup_eighths": pickup, "syllables": notes, "chords": chords, "harmonies": harmonies,
        "accompaniment": {"lead_in_eighths": 8 - pickup if pickup else 8,
                          "tail_s": 1.2, "click_every_eighths": 2},
    }
    return {"id": "diffsinger_render", "name": title, "description": "Snapshot of the edited song lines.",
            "lines": lines, "melody": melody}, list(dict.fromkeys(warnings))
