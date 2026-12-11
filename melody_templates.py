"""Authored melody templates, local persistence, and constraint-based lyric fitting."""
from __future__ import annotations

import copy
import json
import math
import re
import threading
import uuid
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).parent
PATTERNS_PATH = ROOT / "patterns.json"
SAVED_PATH = ROOT / "output" / "melody_templates.json"
TEMPLATE_LOCK = threading.Lock()
RANGES = {"tenor": (48, 67), "alto": (60, 79)}
NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


def note_name(midi: int) -> str:
    return f"{NOTE_NAMES[midi % 12]}{midi // 12 - 1}"


def _grid(value: object) -> bool:
    return type(value) in (int, float) and math.isfinite(value) and value * 2 % 1 == 0


def validate_template(data: dict) -> dict:
    if not isinstance(data, dict):
        raise ValueError("Provide a melody template object.")
    name, description = data.get("name"), data.get("description", "")
    tonic, mode, length = data.get("tonic_pc"), data.get("mode"), data.get("length_eighths")
    if not isinstance(name, str) or not name.strip() or len(name) > 80:
        raise ValueError("Give the melody a name of 1-80 characters.")
    if not isinstance(description, str) or len(description) > 500:
        raise ValueError("Melody descriptions must be at most 500 characters.")
    if type(tonic) is not int or not 0 <= tonic < 12 or mode not in ("major", "minor"):
        raise ValueError("Choose a reference tonic and major/minor mode.")
    if not _grid(length) or not 8 <= length <= 128 or length % 8:
        raise ValueError("Melody length must be 1-16 whole 4/4 bars.")
    originals = data.get("notes")
    if not isinstance(originals, list) or not 1 <= len(originals) <= 256:
        raise ValueError("A melody needs 1-256 notes.")
    notes, previous_end = [], -8
    for i, original in enumerate(originals):
        if not isinstance(original, dict):
            raise ValueError(f"Invalid template note {i + 1}.")
        pitch, start, duration = (original.get(k) for k in ("midi", "start_eighth", "eighths"))
        rule, priority = original.get("rule"), original.get("priority")
        if (type(pitch) is not int or not 0 <= pitch <= 127 or
                not _grid(start) or not _grid(duration) or duration < .5 or
                start < previous_end or start + duration > length):
            raise ValueError(f"Template note {i + 1}: use ordered, non-overlapping MIDI notes on the "
                             "sixteenth-note grid, within the melody's bars or its one-bar pickup.")
        if rule not in ("scale", "chord", "locked") or type(priority) is not int or not 1 <= priority <= 3:
            raise ValueError(f"Template note {i + 1}: choose scale/chord/locked and priority 1, 2, or 3.")
        notes.append(dict(midi=pitch, start_eighth=start, eighths=duration, rule=rule, priority=priority))
        previous_end = start + duration
    return dict(name=name.strip(), description=description.strip(), tonic_pc=tonic, mode=mode,
                length_eighths=length, notes=notes)


def builtin_templates() -> list[dict]:
    rows = json.loads(PATTERNS_PATH.read_text(encoding="utf-8"))["templates"]
    return [{**validate_template(row), "id": row["id"], "builtin": True} for row in rows]


def _saved_templates() -> list[dict]:
    if not SAVED_PATH.exists():
        return []
    rows = json.loads(SAVED_PATH.read_text(encoding="utf-8"))
    if not isinstance(rows, list):
        raise ValueError("Saved melody library is invalid; restore output/melody_templates.json from a backup.")
    result = []
    for row in rows:
        if not isinstance(row, dict) or not re.fullmatch(r"saved_[0-9a-f]{32}", str(row.get("id", ""))):
            raise ValueError("Saved melody library contains an invalid identifier.")
        result.append({**validate_template(row), "id": row["id"], "builtin": False})
    if len({row["id"] for row in result}) != len(result):
        raise ValueError("Saved melody library contains duplicate identifiers.")
    return result


def load_templates() -> list[dict]:
    with TEMPLATE_LOCK:
        return builtin_templates() + _saved_templates()


def save_template(data: dict) -> dict:
    validated = validate_template(data)
    template_id = data.get("id")
    if template_id is not None and (not isinstance(template_id, str) or
                                    not re.fullmatch(r"saved_[0-9a-f]{32}", template_id)):
        raise ValueError("Built-in melodies cannot be overwritten; save a copy instead.")
    with TEMPLATE_LOCK:
        rows = _saved_templates()
        if template_id is not None and not any(row["id"] == template_id for row in rows):
            raise ValueError("Saved melody not found. Reload the library before saving.")
        row = {**validated, "id": template_id or "saved_" + uuid.uuid4().hex, "builtin": False}
        rows = [row if old["id"] == row["id"] else old for old in rows]
        if template_id is None:
            rows.append(row)
        SAVED_PATH.parent.mkdir(parents=True, exist_ok=True)
        temporary = SAVED_PATH.with_name(f".melody_templates_{uuid.uuid4().hex}.tmp")
        try:
            temporary.write_text(json.dumps(rows, indent=2, ensure_ascii=True), encoding="utf-8")
            temporary.replace(SAVED_PATH)
        finally:
            temporary.unlink(missing_ok=True)
        return row


def _fit_rhythm(targets: list[dict], syllables: list[dict]) -> tuple[list[dict], dict]:
    count = len(syllables)
    splitting = count > len(targets)
    if count > sum(int(note["eighths"] * 2) for note in targets):
        raise ValueError("Too many syllables for this melody on the sixteenth-note grid. "
                         "Add or lengthen notes in Melody templates, or shorten the lyric line.")

    @lru_cache(maxsize=None)
    def best(i: int, j: int) -> tuple[float, tuple[int, ...]]:
        if i == len(targets):
            return (0, ()) if j == count else (math.inf, ())
        target = targets[i]
        capacity = min(int(target["eighths"] * 2), count - j) if splitting else min(1, count - j)
        choices = []
        for size in range(1 if splitting else 0, capacity + 1):
            tail_cost, tail = best(i + 1, j + size)
            if not math.isfinite(tail_cost):
                continue
            if not size:
                cost = 100 ** target["priority"]
            else:
                boundaries = sum(syllables[k]["word_index"] != syllables[k - 1]["word_index"]
                                 for k in range(j + 1, j + size))
                cost = (size - 1) * (4 / target["eighths"] + .1 * target["priority"]) + 8 * boundaries
                cost += .25 * target["priority"] * (not syllables[j]["stress"])
            choices.append((cost + tail_cost, (size,) + tail))
        return min(choices) if choices else (math.inf, ())

    cost, allocation = best(0, 0)
    if not math.isfinite(cost):
        raise ValueError("The lyrics cannot fit this melody without exceeding the sixteenth-note grid.")
    notes, cursor = [], 0
    for index, (target, size) in enumerate(zip(targets, allocation)):
        if not size:
            continue
        ticks, extra = divmod(int(target["eighths"] * 2), size)
        start = target["start_eighth"]
        for part in range(size):
            duration = (ticks + (part < extra)) / 2
            notes.append({**syllables[cursor], **target, "start_eighth": start, "eighths": duration,
                          "template_note_index": index})
            cursor += 1
            start += duration
    return notes, {"omitted": allocation.count(0), "splits": sum(max(0, size - 1) for size in allocation)}


def _fit_pitches(notes: list[dict], template: dict, chords: list[dict],
                 tonality: dict, limits: tuple[int, int]) -> list[str]:
    low, high = limits
    transposition = tonality["tonic_pc"] - template["tonic_pc"]
    targets = [note["midi"] + transposition for note in notes]
    offsets = range(-132, 133, 12)
    # Choose one register for the phrase, not an independent octave for each note.
    offset = min(offsets, key=lambda shift: (
        sum(max(low - pitch - shift, 0, pitch + shift - high) ** 2 for pitch in targets),
        abs(shift - (low - RANGES["tenor"][0])),
        abs(sum(targets) / len(targets) + shift - (low + high) / 2)))
    targets = [pitch + offset for pitch in targets]
    allowed = []
    for note, target in zip(notes, targets):
        chord = next(c for c in chords if c["start_eighth"] <= note["start_eighth"] <
                     c["start_eighth"] + c["eighths"])
        note["chord"] = chord["name"]
        if note["rule"] == "locked":
            choices = {target} if low <= target <= high else set()
        else:
            pcs = chord["chord_tones"] if note["rule"] == "chord" else tonality["scale_tones"]
            choices = {pitch for pitch in range(low, high + 1) if pitch % 12 in pcs}
        if not choices:
            raise ValueError(f"Cannot fit locked note {note_name(target)} within {note_name(low)}-"
                             f"{note_name(high)}. Narrow the template's range or change its rule.")
        allowed.append(choices)

    warnings = []
    first = 0
    while first < len(notes):
        end = first + 1
        while end < len(notes) and notes[end]["word_index"] == notes[first]["word_index"]:
            end += 1
        common = set.intersection(*allowed[first:end])
        if common:
            for i in range(first, end):
                allowed[i] = common
        elif end - first > 1:
            warnings.append(f"Harmonic rules require pitch changes inside '{notes[first]['word']}'.")
        first = end

    states: dict[int, tuple[float, tuple[int, ...]]] = {}
    for i, (note, target, choices) in enumerate(zip(notes, targets, allowed)):
        next_states = {}
        same_word = i > 0 and note["word_index"] == notes[i - 1]["word_index"]
        common_word_pitch = same_word and allowed[i] == allowed[i - 1]
        for pitch in sorted(choices):
            own_cost = 2 * abs(pitch - target)
            if not states:
                next_states[pitch] = (own_cost, (pitch,))
                continue
            paths = [
                (cost + own_cost + 1.5 * abs((pitch - previous) - (target - targets[i - 1]))
                 + (20 if same_word and pitch != previous else 0), path + (pitch,))
                for previous, (cost, path) in states.items()
                if not common_word_pitch or pitch == previous
            ]
            if paths:
                next_states[pitch] = min(paths)
        states = next_states
    pitches = min(states.values())[1]
    for note, pitch in zip(notes, pitches):
        note.update(midi=pitch, note=note_name(pitch))
    return list(dict.fromkeys(warnings))


def generate_variations(parsed: dict, bpm: float = 95, vocal_octave: str = "tenor",
                        templates: list[dict] | None = None) -> list[dict]:
    if type(bpm) not in (int, float) or not math.isfinite(bpm) or not 40 <= bpm <= 200:
        raise ValueError("BPM must be a finite number between 40 and 200.")
    if not isinstance(vocal_octave, str) or vocal_octave not in RANGES:
        raise ValueError("vocal_octave must be 'tenor' (C3-G4) or 'alto' (C4-G5).")
    variations = []
    for template in builtin_templates() if templates is None else templates:
        template = {**template, **validate_template(template)}
        notes, chords, lines = [], [], []
        pickup = max(0, -template["notes"][0]["start_eighth"])
        cursor = pickup
        for line in parsed["lines"]:
            chord_bars = line.get("chord_bars")
            bars = max(int(template["length_eighths"] / 8),
                       len(chord_bars) if chord_bars is not None else len(line["chords"]))
            if chord_bars is None:
                boundaries = [math.floor(i * bars / len(line["chords"])) * 8
                              for i in range(len(line["chords"]))] + [bars * 8]
            else:
                boundaries = [bar * 8 + i * 8 / len(group)
                              for bar, group in enumerate(chord_bars) for i in range(len(group))] + [bars * 8]
            local_chords = [{**chord, "start_eighth": boundaries[i],
                             "eighths": boundaries[i + 1] - boundaries[i]}
                            for i, chord in enumerate(line["chords"])]
            local_chords[0]["start_eighth"] -= pickup
            local_chords[0]["eighths"] += pickup
            fitted, stats = _fit_rhythm(template["notes"], line["syllables"])
            messages = _fit_pitches(fitted, template, local_chords, parsed["tonality"], RANGES[vocal_octave])
            summary = (f"{stats['omitted']} lower-priority notes omitted as rests; "
                       f"{stats['splits']} extra syllable attacks from split notes.")
            if bars * 8 > template["length_eighths"]:
                summary += " Trailing bars rest to retain all entered chords."
            if chord_bars is not None and bars > len(chord_bars):
                summary += f" Final chord held through {bars - len(chord_bars)} remaining template bar(s)."
            summary += " " + " ".join(messages)
            if notes and fitted[0]["start_eighth"] + cursor < notes[-1]["start_eighth"] + notes[-1]["eighths"]:
                cursor += 8
                chords[-1]["eighths"] += 8
                summary += " Added a bar to preserve the pickup without overlapping vocals."
            lines.append({"index": line["index"], "lyrics": line["lyrics"], "chords": line["chord_text"],
                          "start_eighth": cursor, "end_eighth": cursor + bars * 8,
                          "scale": parsed["tonality"]["name"], "fitting": summary.strip()})
            notes.extend({**note, "start_eighth": note["start_eighth"] + cursor,
                          "duration_s": note["eighths"] * 30 / bpm} for note in fitted)
            for chord in local_chords:
                start = max(0, chord["start_eighth"]) if chords else chord["start_eighth"]
                chords.append({**chord, "start_eighth": start + cursor,
                               "eighths": chord["start_eighth"] + chord["eighths"] - start})
            cursor += bars * 8
        for i, note in enumerate(notes, 1):
            note["index"] = i
        melody = {
            "title": template["name"], "lyric_line": "\n".join(line["lyrics"] for line in lines),
            "tempo_bpm": bpm, "eighth_note_s": 30 / bpm, "time_signature": "4/4",
            "tonality": copy.deepcopy(parsed["tonality"]), "pickup_eighths": pickup,
            "syllables": notes, "chords": chords,
            "accompaniment": {"lead_in_eighths": 8 - pickup if pickup else 8,
                              "tail_s": 1.2, "click_every_eighths": 2},
        }
        variations.append({"id": template["id"], "name": template["name"], "description": template["description"],
                           "template": copy.deepcopy(template), "lines": lines, "melody": melody})
    return variations
