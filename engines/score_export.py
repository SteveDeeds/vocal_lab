"""MIDI, MusicXML and OpenUtau USTX export of edited vocal scores."""
from __future__ import annotations

import json
import math
import xml.etree.ElementTree as ET
from pathlib import Path
from xml.sax.saxutils import escape

STEP_NAMES = ["C", "C", "D", "D", "E", "F", "F", "G", "G", "A", "A", "B"]
ALTERS = [0, 1, 0, 1, 0, 0, 1, 0, 1, 0, 1, 0]
CHORD_KIND = {
    "": "major", "maj": "major", "m": "minor", "min": "minor", "maj7": "major-seventh",
    "7": "dominant", "m7": "minor-seventh", "min7": "minor-seventh", "dim": "diminished",
    "dim7": "diminished-seventh", "m7b5": "half-diminished", "aug": "augmented",
    "sus": "suspended-fourth", "sus4": "suspended-fourth", "sus2": "suspended-second",
    "6": "major-sixth", "m6": "minor-sixth", "9": "dominant-ninth", "m9": "minor-ninth",
    "maj9": "major-ninth", "5": "power", "add9": "major",
}
TYPES = {16: ("whole", False), 12: ("half", True), 8: ("half", False),
         6: ("quarter", True), 4: ("quarter", False), 3: ("eighth", True),
         2: ("eighth", False), 1: ("16th", False)}


def _pitch_xml(midi: int) -> str:
    pc, octave = midi % 12, midi // 12 - 1
    alter = f"<alter>{ALTERS[pc]}</alter>" if ALTERS[pc] else ""
    return f"<pitch><step>{STEP_NAMES[pc]}</step>{alter}<octave>{octave}</octave></pitch>"


def _harmony_xml(name: str, offset: float = 0) -> str:
    from parser import parse_chord

    chord = parse_chord(name)

    def root_xml(note: str, tag: str) -> str:
        alteration = 1 if "#" in note else -1 if "b" in note else 0
        return (f"<{tag}><{tag}-step>{note[0]}</{tag}-step>"
                + (f"<{tag}-alter>{alteration}</{tag}-alter>" if alteration else "") + f"</{tag}>")

    bass = root_xml(name.split("/")[1], "bass") if "/" in name else ""
    quality = chord["quality"]
    degree = ("<degree><degree-value>9</degree-value><degree-alter>0</degree-alter>"
              "<degree-type>add</degree-type></degree>") if quality == "add9" else ""
    return (f'<harmony>{root_xml(chord["root_name"], "root")}'
            f'<kind text="{escape(quality)}">{CHORD_KIND[quality]}</kind>{bass}{degree}'
            f'<offset>{offset}</offset></harmony>')


def _syllabic(text: str) -> tuple[str, str]:
    begins, ends = text.endswith("-"), text.startswith("-")
    return ("middle" if begins and ends else "begin" if begins else "end" if ends else "single"), text.strip("-")


def _ticks(eighths: float) -> int:
    ticks = round(eighths * 2)
    if not math.isclose(ticks, eighths * 2, abs_tol=1e-8):
        raise ValueError(f"Score duration {eighths} is not on the sixteenth-note grid.")
    return ticks


def _pieces(ticks: int) -> list[int]:
    out = []
    for size in TYPES:
        while ticks >= size:
            out.append(size)
            ticks -= size
    return out


def _musicxml(melody: dict) -> str:
    pickup = _ticks(melody.get("pickup_eighths", 1))
    end = max(_ticks(s["start_eighth"] + s["eighths"]) for s in melody["syllables"])
    end = max(end, _ticks(max(c["start_eighth"] + c["eighths"] for c in melody["chords"])))
    bounds = [0, pickup] if pickup else [0]
    while bounds[-1] < end:
        bounds.append(bounds[-1] + 16)
    measures = []
    for bar, (start, stop) in enumerate(zip(bounds, bounds[1:])):
        body = []
        if bar == 0:
            octave = "<clef-octave-change>-1</clef-octave-change>" if max(s["midi"] for s in melody["syllables"]) < 72 else ""
            tonality = melody.get("tonality")
            signature = (f"<key><fifths>{tonality['fifths']}</fifths><mode>{tonality['mode']}</mode></key>"
                         if tonality else "")
            body.append(f"<attributes><divisions>4</divisions>"
                        f"{signature}"
                        f"<time><beats>4</beats><beat-type>4</beat-type></time>"
                        f"<clef><sign>G</sign><line>2</line>{octave}</clef></attributes>"
                        f'<direction placement="above"><direction-type><metronome><beat-unit>quarter</beat-unit>'
                        f'<per-minute>{melody["tempo_bpm"]}</per-minute></metronome></direction-type>'
                        f'<sound tempo="{melody["tempo_bpm"]}"/></direction>')
        for chord in melody["chords"]:
            # Harmony offsets allow fractional divisions (e.g. three equal chords in a bar).
            onset = chord["start_eighth"] * 2
            if start <= onset < stop:
                body.append(_harmony_xml(chord["name"], onset - start))
        cursor = start

        def rest(ticks: int) -> None:
            for size in _pieces(ticks):
                typ, dot = TYPES[size]
                body.append(f"<note><rest/><duration>{size}</duration><voice>1</voice>"
                            f"<type>{typ}</type>{'<dot/>' if dot else ''}</note>")

        for syl in melody["syllables"]:
            a, b = _ticks(syl["start_eighth"]), _ticks(syl["start_eighth"] + syl["eighths"])
            left, right = max(a, start), min(b, stop)
            if right <= left:
                continue
            rest(left - cursor)
            pos = left
            for size in _pieces(right - left):
                typ, dot = TYPES[size]
                before, after = pos > a, pos + size < b
                ties = ('<tie type="stop"/>' if before else "") + ('<tie type="start"/>' if after else "")
                notations = ('<tied type="stop"/>' if before else "") + ('<tied type="start"/>' if after else "")
                syllabic, text = _syllabic(syl["text"])
                lyric = (f'<lyric number="1"><syllabic>{syllabic}</syllabic><text>{escape(text)}</text></lyric>'
                         if pos == a else "")
                body.append(f"<note>{_pitch_xml(syl['midi'])}<duration>{size}</duration>{ties}<voice>1</voice>"
                            f"<type>{typ}</type>{'<dot/>' if dot else ''}"
                            f"{'<notations>' + notations + '</notations>' if notations else ''}{lyric}</note>")
                pos += size
            cursor = right
        rest(stop - cursor)
        implicit = ' implicit="yes"' if bar == 0 and pickup else ""
        number = bar if pickup else bar + 1
        ending = '<barline location="right"><bar-style>light-heavy</bar-style></barline>' if stop == bounds[-1] else ""
        measures.append(f'<measure number="{number}"{implicit}>{"".join(body)}{ending}</measure>')
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n'
           '<score-partwise version="4.0">'
           f'<work><work-title>{escape(melody.get("title", "Melody"))}</work-title></work>'
           '<part-list><score-part id="P1"><part-name>Voice</part-name></score-part></part-list>'
           f'<part id="P1">{"".join(measures)}</part></score-partwise>\n')
    return xml


def export_musicxml(melody: dict, path: Path) -> Path:
    xml = _musicxml(melody)
    if melody.get("harmonies"):
        score = ET.fromstring(xml)
        part_list = score.find("part-list")
        for index, harmony in enumerate(melody["harmonies"], 2):
            part_id = f"P{index}"
            definition = ET.SubElement(part_list, "score-part", id=part_id)
            ET.SubElement(definition, "part-name").text = harmony["name"]
            part = ET.fromstring(_musicxml({**melody, "syllables": harmony["syllables"]})).find("part")
            part.set("id", part_id)
            score.append(part)
        xml = '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(score, encoding="unicode") + "\n"
    path.write_text(xml, encoding="utf-8")
    return path


def export_midi(melody: dict, path: Path) -> Path:
    import mido

    tpb, eighth_ticks = 480, 240
    pickup = melody.get("pickup_eighths", 1)
    lead = melody.get("accompaniment", {}).get("lead_in_eighths", 8 - pickup if pickup else 8)
    offset = round(lead * eighth_ticks)
    mid = mido.MidiFile(type=1, ticks_per_beat=tpb, charset="utf8")
    meta = mido.MidiTrack()
    meta.append(mido.MetaMessage("track_name", name=melody.get("title", "Melody")))
    meta.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(melody["tempo_bpm"])))
    meta.append(mido.MetaMessage("time_signature", numerator=4, denominator=4))
    if melody.get("tonality"):
        tonality = melody["tonality"]
        meta.append(mido.MetaMessage("key_signature",
                                     key=tonality["tonic_name"] + ("m" if tonality["mode"] == "minor" else "")))
    mid.tracks.append(meta)

    def build(name: str, channel: int, program: int, events: list[tuple]) -> None:
        track = mido.MidiTrack()
        track.append(mido.MetaMessage("track_name", name=name))
        track.append(mido.Message("program_change", program=program, channel=channel))
        timeline = []
        for start, dur, notes, lyric in events:
            if lyric is not None:
                timeline.append((start, 0, mido.MetaMessage("lyrics", text=lyric)))
            for note in notes:
                timeline.append((start, 1, mido.Message("note_on", note=note, velocity=90, channel=channel)))
                timeline.append((start + dur, -1, mido.Message("note_off", note=note, velocity=0, channel=channel)))
        timeline.sort(key=lambda x: (x[0], x[1]))
        now = 0
        for t, _, msg in timeline:
            track.append(msg.copy(time=t - now))
            now = t
        mid.tracks.append(track)

    vocal = [(offset + round(s["start_eighth"] * eighth_ticks), round(s["eighths"] * eighth_ticks),
              [s["midi"]], s["text"].strip("-") + ("" if s["is_word_end"] else "-"))
             for s in melody["syllables"]]
    build("Voice", 0, 52, vocal)
    for harmony in melody.get("harmonies", []):
        events = [(offset + round(s["start_eighth"] * eighth_ticks), round(s["eighths"] * eighth_ticks),
                   [s["midi"]], s["text"].strip("-") + ("" if s["is_word_end"] else "-"))
                  for s in harmony["syllables"]]
        build(harmony["name"], 2, 52, events)
    chords = [(offset + round(c["start_eighth"] * eighth_ticks),
               round((c["start_eighth"] + c["eighths"]) * eighth_ticks) - round(c["start_eighth"] * eighth_ticks),
               c["voicing_midi"], None) for c in melody["chords"]]
    build("Chords", 1, 89, chords)
    mid.save(str(path))
    return path


def export_ustx(melody: dict) -> str:
    pickup = melody.get("pickup_eighths", 1)
    lead = melody.get("accompaniment", {}).get("lead_in_eighths", 8 - pickup if pickup else 8)
    offset = _ticks(lead) * 120
    end = _ticks(max(item["start_eighth"] + item["eighths"]
                     for item in [*melody["syllables"], *melody["chords"]])) * 120 + offset
    duration = math.ceil(end / 1920) * 1920
    tracks: list[dict] = []
    voice_parts: list[dict] = []
    project = {
        "ustx_version": "0.6",
        "name": melody.get("title", "Melody"),
        "comment": "Edited vocal score from Phrasing Lab. Select a singer for each track in OpenUtau.",
        "key": (melody.get("tonality", {}).get("fifths", 0) * 7) % 12,
        "time_signatures": [{"bar_position": 0, "beat_per_bar": 4, "beat_unit": 4}],
        "tempos": [{"position": 0, "bpm": melody["tempo_bpm"]}],
        "tracks": tracks,
        "voice_parts": voice_parts,
        "wave_parts": [],
    }
    for index, part in enumerate([{"name": "Melody", **melody}, *melody.get("harmonies", [])]):
        tracks.append({
            "track_name": part["name"], "singer": "",
            "phonemizer": "OpenUtau.Core.DiffSinger.DiffSingerEnglishPhonemizer",
        })
        notes = []
        for syl in part["syllables"]:
            lyric = syl["text"].strip("-")
            phones = " ".join(phone.lower() for phone in syl.get("arpabet", []))
            if phones:
                lyric += f"[{phones}]"
            notes.append({
                "position": offset + _ticks(syl["start_eighth"]) * 120,
                "duration": _ticks(syl["eighths"]) * 120, "tone": syl["midi"], "lyric": lyric,
                "pitch": {"data": [{"x": -40, "y": 0, "shape": "io"}, {"x": 40, "y": 0, "shape": "io"}],
                          "snap_first": False},
                "vibrato": {"length": 0, "period": 175, "depth": 25, "in": 10, "out": 10,
                            "shift": 0, "drift": 0, "vol_link": 0},
            })
        voice_parts.append({
            "name": part["name"], "track_no": index, "position": 0,
            "duration": duration, "notes": notes, "curves": [],
        })
    # JSON values are YAML 1.2; unquoted top-level keys let OpenUtau detect USTX.
    return "\n".join(f"{key}: {json.dumps(value, ensure_ascii=False)}" for key, value in project.items()) + "\n"
