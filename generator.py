"""Deterministic, stress-aware phrasing ideas on an eighth/sixteenth grid."""
from __future__ import annotations

import copy
import json
import logging
import math
import re
from functools import lru_cache
from pathlib import Path

from parser import syllabify

PATTERNS_PATH = Path(__file__).with_name("patterns.json")
RANGES = {"tenor": (48, 67), "alto": (60, 79)}
NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


def note_name(midi: int) -> str:
    return f"{NOTE_NAMES[midi % 12]}{midi // 12 - 1}"


def _partition(items: list[dict], count: int) -> list[list[dict]]:
    """Keep word boundaries when reasonably close to evenly spaced chord changes."""
    bounds = [0]
    n = len(items)
    for k in range(1, count):
        target = n * k / count
        lo = bounds[-1] + (1 if n >= count else 0)
        hi = n - (count - k if n >= count else 0)
        candidates = range(lo, hi + 1)
        cut = min(candidates, key=lambda x: abs(x - target) + (
            0 if x == 0 or items[x - 1]["is_word_end"] else 0.6))
        bounds.append(cut)
    bounds.append(n)
    return [items[a:b] for a, b in zip(bounds, bounds[1:])]


def _tresillo_onsets(syllables: list[dict], accents: list[int]) -> list[float]:
    slots = [k / 2 for k in range(16)]
    n = len(syllables)

    @lru_cache(maxsize=None)
    def best(i: int, slot: int) -> tuple[float, tuple[float, ...]]:
        if i == n:
            return 0.0, ()
        choices = []
        for j in range(slot, len(slots) - (n - i) + 1):
            t = slots[j]
            distance = min(abs(t - a) for a in accents)
            cost = (distance * 8 if syllables[i]["stress"] else (2 if t in accents else 0))
            cost += 0.03 * t
            tail_cost, tail = best(i + 1, j + 1)
            choices.append((cost + tail_cost, (t,) + tail))
        return min(choices)

    return list(best(0, 0)[1])


def _onsets(syllables: list[dict], rule: dict, bar_index: int) -> list[float]:
    key, n = rule["id"], len(syllables)
    if key == "anchor_run":
        anchor = next((i for i, s in enumerate(syllables) if s["stress"]), 0)
        return [float(i - anchor) if i <= anchor else
                float(rule["anchor_duration"] + (i - anchor - 1) * rule["passing_duration"])
                for i in range(n)]
    if key == "syncopated":
        out, cursor = [], -float(rule["anticipation"])
        for syl in syllables:
            candidates = [float(t) for t in range(-1, 8)
                          if (t % 2 == 1) == bool(syl["stress"]) and t >= cursor]
            onset = candidates[0]
            out.append(onset)
            cursor = onset + 1
        return out
    if key == "conversational":
        rest = rule["rests"][bar_index % len(rule["rests"])]
        if n == 1:
            return [float(rest)]
        if n >= 4:
            out, cursor = [], float(rest)
            for i in range(n):
                out.append(cursor)
                cursor += rule["tight_durations"][i % len(rule["tight_durations"])]
            return out
        step = min(1.0, math.floor((7.5 - rest) / (n - 1) * 2) / 2)
        return [rest + i * step for i in range(n)]
    if key == "tresillo":
        return _tresillo_onsets(syllables, rule["accents"])
    out, cursor = [], 0.0
    for i in range(n):
        out.append(cursor)
        cursor += rule["steady_durations"][i % len(rule["steady_durations"])]
    return out


def _nearest(pcs: list[int], reference: float, limits: tuple[int, int]) -> int:
    notes = [m for m in range(limits[0], limits[1] + 1) if m % 12 in pcs]
    return min(notes, key=lambda m: (abs(m - reference), m))


def _step(previous: int, scale: list[int], direction: int, limits: tuple[int, int]) -> int:
    choices = [m for m in range(limits[0], limits[1] + 1)
               if m % 12 in scale and 0 < (m - previous) * direction <= 2]
    return min(choices, key=lambda m: abs(m - previous)) if choices else _nearest(scale, previous, limits)


def _assign_pitches(notes: list[dict], lines: list[dict], rule: dict, limits: tuple[int, int],
                    tonality: dict) -> None:
    tonic = tonality["tonic_pc"]
    scale = tonality["scale_tones"]
    for line in lines:
        phrase = [n for n in notes if n["line_index"] == line["index"]]
        previous = _nearest([tonic], limits[0] + 5, limits)
        last_stress = max((i for i, s in enumerate(phrase) if s["stress"]), default=len(phrase) - 1)
        for i, syl in enumerate(phrase):
            chord = syl["_chord"]
            chord_tones = [pc for pc in chord["chord_tones"] if pc in scale]
            stable_tones = chord_tones or scale
            beat = (syl["start_eighth"] - syl["_bar_start"]) % 8
            key = rule["id"]
            if key == "anchor_run":
                pitch = (_nearest(stable_tones, previous, limits)
                         if beat in rule["strong_beats"] else
                         _step(previous, scale, rule["step_direction"][i % len(rule["step_direction"])], limits))
            elif key == "syncopated":
                if syl["stress"]:
                    leaps = rule["leaps"]
                    desired = previous + leaps[i % len(leaps)]
                    choices = [m for m in range(previous + 3, min(limits[1], previous + 7) + 1)
                               if m % 12 in stable_tones]
                    pitch = (min(choices, key=lambda m: abs(m - desired)) if choices else
                             _nearest(stable_tones, previous - 2, limits))
                else:
                    pitch = _step(previous, scale, -1, limits)
            elif key == "conversational":
                center = _nearest([chord["root_pc"]], limits[0] + 5, limits)
                pitch = (_step(previous, scale, 1, limits) if i == last_stress else
                         _nearest(scale, center + rule["narrow_intervals"][i % len(rule["narrow_intervals"])], limits))
            elif key == "tresillo":
                if beat in rule["accents"]:
                    degree = rule["arpeggio"][rule["accents"].index(beat)]
                    if syl["_bar_index"] % 2:
                        degree = 2 - degree
                    pc = (chord["root_pc"] + chord["intervals"][degree % len(chord["intervals"])]) % 12
                    pitch = _nearest([pc] if pc in scale else stable_tones, limits[0] + 7, limits)
                else:
                    pitch = _step(previous, scale, 1 if i % 2 else -1, limits)
            else:
                pitch = _nearest(stable_tones, limits[0] + 7 - i % 3 * 2, limits)
            syl["midi"], syl["note"] = pitch, note_name(pitch)
            previous = pitch
        if rule["id"] == "pattern_break":
            if line["index"] == lines[-1]["index"]:
                leap = rule["final_leap"]
                if len(phrase) > 1:
                    final_chord = phrase[-1]["_chord"]
                    final_tones = [pc for pc in final_chord["chord_tones"] if pc in scale] or scale
                    pairs = [(m - leap, m) for m in range(limits[0] + leap, limits[1] + 1)
                             if m % 12 in final_tones and (m - leap) % 12 in scale]
                    if pairs:
                        penultimate, final = min(pairs, key=lambda pair: (
                            pair[1] % 12 != tonic, abs(pair[0] - phrase[-2]["midi"])))
                    else:
                        penultimate = _nearest(scale, min(phrase[-2]["midi"], limits[1] - 3), limits)
                        final = _nearest(final_tones, penultimate + leap, limits)
                    phrase[-2].update(midi=penultimate, note=note_name(penultimate))
                else:
                    final = _nearest(scale, min(limits[1], limits[0] + leap), limits)
            else:
                final = _nearest([tonic], limits[0], limits)
                if len(phrase) > 1 and phrase[-2]["midi"] <= final:
                    above = _step(final, scale, 1, limits)
                    phrase[-2].update(midi=above, note=note_name(above))
            phrase[-1].update(midi=final, note=note_name(final))


def generate_variations(parsed: dict, bpm: float = 95, vocal_octave: str = "tenor") -> list[dict]:
    if isinstance(bpm, bool) or not isinstance(bpm, (int, float)) or not math.isfinite(bpm) or not 40 <= bpm <= 200:
        raise ValueError("BPM must be a finite number between 40 and 200.")
    if vocal_octave not in RANGES:
        raise ValueError("vocal_octave must be 'tenor' (C3-G4) or 'alto' (C4-G5).")
    config = json.loads(PATTERNS_PATH.read_text(encoding="utf-8"))
    tonality = parsed["tonality"]
    bar = config["bar_eighths"]
    variations = []
    for rule in config["strategies"]:
        notes: list[dict] = []
        chords: list[dict] = []
        line_meta = []
        cursor = 0.0
        bar_index = 0
        for line in parsed["lines"]:
            line_start = cursor
            if rule["id"] == "pattern_break" and line["index"] == parsed["lines"][-1]["index"]:
                phrase = []
                last_words = max(0, max(s["word_index"] for s in line["syllables"]) - 1)
                paused = False
                for i, syl in enumerate(line["syllables"]):
                    if not paused and syl["word_index"] >= last_words:
                        cursor += rule["pause_eighths"]
                        paused = True
                    duration = rule["break_durations"][i % len(rule["break_durations"])]
                    phrase.append({**syl, "start_eighth": cursor, "eighths": duration})
                    cursor += duration
                line_end = math.ceil(cursor / bar) * bar
                n_bars = int((line_end - line_start) / bar)
                # Spread chord changes over whole bars, retaining every entered chord.
                n_bars = max(n_bars, len(line["chords"]))
                line_end = line_start + n_bars * bar
                boundaries = [line_start + math.floor(i * n_bars / len(line["chords"])) * bar
                              for i in range(len(line["chords"]))] + [line_end]
                for i, chord in enumerate(line["chords"]):
                    chords.append({**chord, "start_eighth": boundaries[i], "eighths": boundaries[i + 1] - boundaries[i]})
                for syl in phrase:
                    chord = next(c for c in reversed(chords) if c["start_eighth"] <= syl["start_eighth"])
                    syl.update(_chord=chord, _bar_start=line_start, _bar_index=bar_index)
                    notes.append(syl)
                cursor = line_end
            else:
                groups = _partition(line["syllables"], len(line["chords"]))
                for chord, group in zip(line["chords"], groups):
                    count = max(1, math.ceil(len(group) / rule["max_syllables_per_bar"]))
                    for chunk in _partition(group, count):
                        positions = _onsets(chunk, rule, bar_index) if chunk else []
                        if notes and positions and cursor + positions[0] <= notes[-1]["start_eighth"]:
                            cursor += bar
                            chords[-1]["eighths"] += bar
                        chord_start = cursor
                        chords.append({**chord, "start_eighth": chord_start, "eighths": bar})
                        for syl, onset in zip(chunk, positions):
                            notes.append({**syl, "start_eighth": cursor + onset,
                                          "_chord": chord, "_bar_start": cursor, "_bar_index": bar_index,
                                          "_bar_end": cursor + bar})
                        cursor += bar
                        bar_index += 1
                line_end = cursor
            line_meta.append({"index": line["index"], "lyrics": line["lyrics"], "chords": line["chord_text"],
                              "start_eighth": line_start, "end_eighth": cursor,
                              "scale": f"{tonality['name']} (whole progression; relative {tonality['relative_key']})"})
            if rule["id"] != "pattern_break" or line["index"] != parsed["lines"][-1]["index"]:
                phrase = [s for s in notes if s["line_index"] == line["index"]]
                for i, syl in enumerate(phrase):
                    end = phrase[i + 1]["start_eighth"] if i + 1 < len(phrase) else line_end
                    if rule["id"] == "conversational":
                        end = min(end, syl["_bar_end"])
                    syl["eighths"] = end - syl["start_eighth"]
        # A new phrase's pickup/anticipation borrows from the previous phrase's final hold.
        for left, right in zip(notes, notes[1:]):
            left["eighths"] = min(left["eighths"], right["start_eighth"] - left["start_eighth"])
        shift = max(0.0, -notes[0]["start_eighth"])
        _assign_pitches(notes, parsed["lines"], rule, RANGES[vocal_octave], tonality)
        for i, syl in enumerate(notes):
            syl["index"] = i + 1
            syl["start_eighth"] += shift
            syl["duration_s"] = syl["eighths"] * 30 / bpm
            syl["chord"] = syl["_chord"]["name"]
            for key in list(syl):
                if key.startswith("_"):
                    del syl[key]
        for c in chords:
            c["start_eighth"] += shift
        if shift:
            chords[0]["start_eighth"] = 0
            chords[0]["eighths"] += shift
        for line in line_meta:
            line["start_eighth"] += shift
            line["end_eighth"] += shift
        melody = {
            "title": rule["name"], "lyric_line": "\n".join(l["lyrics"] for l in line_meta),
            "tempo_bpm": bpm, "eighth_note_s": 30 / bpm, "time_signature": "4/4",
            "tonality": tonality,
            "pickup_eighths": shift, "syllables": notes, "chords": chords,
            "accompaniment": {"lead_in_eighths": 8 - shift if shift else 8,
                              "tail_s": 1.2, "click_every_eighths": 2},
        }
        variations.append({"id": rule["id"], "name": rule["name"], "description": rule["description"],
                           "lines": line_meta, "melody": melody})
    return variations


def build_custom_variation(source: dict, edits: list, vocal_octave: str) -> tuple[dict, list[str]]:
    """Apply validated edits without regenerating the source's timing or harmony."""
    if not isinstance(edits, list) or len(edits) != len(source["syllables"]):
        raise ValueError("Custom must retain the source idea's syllable count.")
    low, high = RANGES[vocal_octave]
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
        if start < previous_end or length < 0.5 or start + length > end:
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
            merged, manifest["input"]["vocal_octave"])
        warnings.extend(messages)
        line = variation["lines"][index]
        part = [s for s in variation["melody"]["syllables"] if s["line_index"] == index]
        start = min(source["lines"][index]["start_eighth"], original[0]["start_eighth"])
        if any(s["start_eighth"] < start or s["start_eighth"] + s["eighths"] > line["end_eighth"]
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
