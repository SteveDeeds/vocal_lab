"""Focused parser, musical-behavior, score, API and failure-isolation checks."""
from __future__ import annotations

import json
import io
import os
import tempfile
import unittest
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import mido
import numpy as np
import soundfile as sf
import setup_voicebanks

from app_server import app, render_lock
from engines.common import ROOT, load_melody
from engines.score_export import export_midi, export_musicxml
from generator import build_custom_variation, build_harmonies, build_song_render, generate_variations
from parser import DEFAULT_CHORDS, DEFAULT_LYRICS, parse_chord, parse_inputs
from session_render import render_session, render_vocal


class ParserTests(unittest.TestCase):
    def test_line_alignment_trailing_blanks_and_warnings(self):
        parsed = parse_inputs("hello world\nsing with me\n\n", "Em\n\n")
        self.assertEqual(len(parsed["lines"]), 2)
        self.assertEqual([l["chord_text"] for l in parsed["lines"]], ["Em", "Em"])
        self.assertTrue(any("Repeated" in w for w in parsed["warnings"]))
        parsed = parse_inputs("hello world\n", "C\nnot-a-chord\n")
        self.assertEqual(len(parsed["lines"]), 1)
        self.assertTrue(any("Ignored" in w for w in parsed["warnings"]))
        with self.assertRaisesRegex(ValueError, "empty lines"):
            parse_inputs("hello\n\nworld", "C")
        with self.assertRaisesRegex(ValueError, "chord line"):
            parse_inputs("hello", "")

    def test_exact_last_line_and_stress(self):
        parsed = parse_inputs(DEFAULT_LYRICS, DEFAULT_CHORDS)
        last = parsed["lines"][-1]["syllables"]
        self.assertEqual(len(last), 13)
        self.assertEqual("".join(s["text"].replace("-", "") for s in last),
                         "wearealonetogetheronthissideofthewire")
        alone = [s for s in last if s["word"] == "alone"]
        self.assertEqual([s["stress"] for s in alone], [0, 1])
        self.assertTrue(all(s["arpabet"] for s in last))

    def test_chord_extensions_accidentals_and_slash_bass(self):
        self.assertEqual(parse_chord("Em7")["chord_tones"], [2, 4, 7, 11])
        self.assertEqual(parse_chord("Cmaj7")["chord_tones"], [0, 4, 7, 11])
        self.assertEqual(parse_chord("G/B")["voicing_midi"][0] % 12, 11)
        self.assertEqual(parse_chord("Bb")["root_pc"], 10)
        self.assertEqual(parse_chord("F#m")["root_pc"], 6)
        with self.assertRaisesRegex(ValueError, "Unsupported chord"):
            parse_chord("Cgarbage")

    def test_unknown_word_is_explicit(self):
        parsed = parse_inputs("zqxwvv sings", "Am")
        self.assertTrue(any("zqxwvv" in w for w in parsed["warnings"]))
        self.assertTrue(parsed["lines"][0]["syllables"][0]["arpabet"])

    def test_key_uses_all_lines_and_reports_relative_and_borrowed_chords(self):
        parsed = parse_inputs("sun moon\nstars light", "C D Em\nEm C D Em")
        key = parsed["tonality"]
        self.assertEqual(key["name"], "E minor")
        self.assertEqual(key["relative_key"], "G major")
        self.assertEqual(key["scale_notes"], ["E", "F#", "G", "A", "B", "C", "D"])
        self.assertFalse(key["chromatic_chords"])
        parsed = parse_inputs("sun moon stars light", "Am Dm E Am")
        self.assertEqual(parsed["tonality"]["name"], "A minor")
        self.assertIn("E", parsed["tonality"]["chromatic_chords"])
        self.assertTrue(any("Non-diatonic" in warning for warning in parsed["warnings"]))


class MusicalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parsed = parse_inputs(DEFAULT_LYRICS, DEFAULT_CHORDS)
        cls.variations = generate_variations(cls.parsed)

    def test_five_distinct_timelines_no_lost_syllables_and_ranges(self):
        expected = [s["word"] for line in self.parsed["lines"] for s in line["syllables"]]
        fingerprints = set()
        for variation in self.variations:
            notes = variation["melody"]["syllables"]
            self.assertEqual([s["word"] for s in notes], expected)
            self.assertTrue(all(48 <= s["midi"] <= 67 and s["eighths"] > 0 for s in notes))
            self.assertTrue(all(a["start_eighth"] + a["eighths"] <= b["start_eighth"]
                                for a, b in zip(notes, notes[1:])))
            self.assertTrue(all(float(s["eighths"] * 2).is_integer() for s in notes))
            fingerprints.add(tuple((s["start_eighth"], s["eighths"], s["midi"]) for s in notes))
        self.assertEqual(len(fingerprints), 5)
        upper = generate_variations(self.parsed, 120, "alto")
        self.assertTrue(all(60 <= s["midi"] <= 79 for v in upper for s in v["melody"]["syllables"]))
        for low, high in zip(self.variations, upper):
            for a, b in zip(low["melody"]["syllables"], high["melody"]["syllables"]):
                self.assertEqual(a["start_eighth"], b["start_eighth"])
                self.assertAlmostEqual(b["duration_s"], b["eighths"] * 0.25)
        for bpm in (float("nan"), True, 0, "95"):
            with self.assertRaises(ValueError):
                generate_variations(self.parsed, bpm)

    def test_every_strategy_stays_in_the_progression_key(self):
        examples = [
            (DEFAULT_LYRICS, DEFAULT_CHORDS, "E minor", {4, 6, 7, 9, 11, 0, 2}),
            ("sun moon stars light blue sky", "C D Em", "E minor", {4, 6, 7, 9, 11, 0, 2}),
            ("sun moon stars light blue sky", "Em C D G", "G major", {4, 6, 7, 9, 11, 0, 2}),
            ("sun moon stars light blue sky", "F#m D E F#m", "F# minor", {6, 8, 9, 11, 1, 2, 4}),
        ]
        for lyrics, chords, name, scale in examples:
            for register in ("tenor", "alto"):
                for variation in generate_variations(parse_inputs(lyrics, chords), vocal_octave=register):
                    with self.subTest(key=name, register=register, strategy=variation["id"]):
                        melody = variation["melody"]
                        outside = [s["note"] for s in melody["syllables"] if s["midi"] % 12 not in scale]
                        self.assertEqual(outside, [], f"{variation['id']} generated out-of-key notes")
                        self.assertEqual(melody["tonality"]["name"], name)

    def test_single_chord_dense_line_and_more_chords_than_syllables(self):
        for lyrics, chords in [(DEFAULT_LYRICS.splitlines()[-1], "Em"), ("sun", "C D Em G")]:
            for variation in generate_variations(parse_inputs(lyrics, chords)):
                notes = variation["melody"]["syllables"]
                self.assertTrue(all(n["eighths"] > 0 for n in notes))
                self.assertTrue(all(a["start_eighth"] < b["start_eighth"] for a, b in zip(notes, notes[1:])))
                self.assertEqual([c["name"] for c in variation["melody"]["chords"]][-1], chords.split()[-1])

    def test_anchor_quarter_and_chord_tones_on_strong_beats(self):
        anchor = generate_variations(parse_inputs("The veil of darkness", "Em"))[0]["melody"]
        stressed = next(s for s in anchor["syllables"] if s["stress"])
        self.assertEqual((stressed["start_eighth"] - anchor["pickup_eighths"]) % 8, 0)
        self.assertEqual(stressed["eighths"], 2)
        v = self.variations[0]["melody"]
        for s in v["syllables"]:
            if (s["start_eighth"] - v["pickup_eighths"]) % 8 in (0, 4):
                chord = parse_chord(s["chord"])
                self.assertIn(s["midi"] % 12, chord["chord_tones"])

    def test_anticipation_crosses_chord_changes(self):
        v = generate_variations(parse_inputs("sun moon stars light", "C G"))[1]["melody"]
        changes = [c["start_eighth"] for c in v["chords"][1:]]
        anticipations = [s for s in v["syllables"] if s["stress"] and
                         any(s["start_eighth"] == t - 1 and s["start_eighth"] + s["eighths"] > t for t in changes)]
        self.assertTrue(anticipations)
        notes = v["syllables"]
        self.assertTrue(any(b["midi"] - a["midi"] in (3, 5, 7) for a, b in zip(notes, notes[1:]) if b["stress"]))

    def test_delayed_entry_and_tresillo_accents(self):
        variations = generate_variations(parse_inputs("sun moon stars", "C"))
        delayed = variations[2]["melody"]
        self.assertIn(delayed["syllables"][0]["start_eighth"], (2, 3))
        tresillo = variations[3]["melody"]
        self.assertEqual([s["start_eighth"] for s in tresillo["syllables"]], [0, 3, 6])
        self.assertEqual([s["midi"] % 12 for s in tresillo["syllables"]], [0, 4, 7])
        dense = generate_variations(parse_inputs("sun moon stars light blue sky", "C"))[2]["melody"]
        self.assertTrue(any(s["eighths"] == 0.5 for s in dense["syllables"]))

    def test_pattern_break_stretch_pause_cadence_and_leap(self):
        v = self.variations[4]["melody"]
        for i in range(3):
            phrase = [s for s in v["syllables"] if s["line_index"] == i]
            self.assertEqual(phrase[-1]["midi"] % 12, 4)
            self.assertGreater(phrase[-2]["midi"], phrase[-1]["midi"])
        last = [s for s in v["syllables"] if s["line_index"] == 3]
        self.assertTrue({3, 4}.issubset({s["eighths"] for s in last}))
        before_last_words = next(i for i, s in enumerate(last) if s["word"] == "the")
        a, b = last[before_last_words - 1:before_last_words + 1]
        self.assertEqual(b["start_eighth"] - (a["start_eighth"] + a["eighths"]), 2)
        self.assertEqual(last[-1]["midi"] - last[-2]["midi"], 7)


class CustomMelodyTests(unittest.TestCase):
    def setUp(self):
        variation = generate_variations(parse_inputs("we are alone", "Em C D Em"), 120)[0]
        self.source = {**variation, **variation["melody"]}
        self.edits = [{k: s[k] for k in ("text", "midi", "start_eighth", "eighths")}
                      for s in self.source["syllables"]]

    def test_custom_pitch_timing_words_and_pronunciation_reach_the_score(self):
        self.edits[0].update(midi=49, start_eighth=0.5, eighths=1)
        self.edits[2]["text"], self.edits[3]["text"] = "a-", "-way"
        variation, warnings = build_custom_variation(self.source, self.edits, "tenor")
        melody = variation["melody"]
        first = melody["syllables"][0]
        self.assertEqual((first["midi"], first["start_eighth"], first["duration_s"]), (49, .5, .25))
        self.assertEqual(melody["lyric_line"], "we are away")
        expected = parse_inputs("away", "Em")["lines"][0]["syllables"]
        self.assertEqual([s["arpabet"] for s in melody["syllables"][2:]], [s["arpabet"] for s in expected])
        self.assertEqual([s["tts_text"] for s in melody["syllables"][2:]], [s["tts_text"] for s in expected])
        self.assertEqual(melody["chords"], self.source["chords"])
        self.assertEqual(self.source["syllables"][2]["word"], "alone")
        self.assertEqual(warnings, [])

    def test_custom_rejects_bad_grid_overlap_range_and_changed_syllable_count(self):
        import copy

        for edit in ({"midi": True}, {"midi": 80}, {"start_eighth": -0.5},
                     {"start_eighth": .1}, {"eighths": float("nan")},
                     {"eighths": 9}, {"eighths": 0}, {"text": "<script>"}):
            notes = copy.deepcopy(self.edits)
            notes[0].update(edit)
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                build_custom_variation(self.source, notes, "tenor")
        with self.assertRaisesRegex(ValueError, "syllable count"):
            build_custom_variation(self.source, self.edits[:-1], "tenor")
        self.edits[0]["text"] = "together"
        with self.assertRaisesRegex(ValueError, "has 3 syllables"):
            build_custom_variation(self.source, self.edits, "tenor")


class ScoreTests(unittest.TestCase):
    def test_exports_preserve_all_lyrics_rests_bars_ties_and_midi_grid(self):
        melody = generate_variations(parse_inputs("sun moon stars", "G/B C"))[1]["melody"]
        melody["syllables"][0].update(start_eighth=0, eighths=9.5)
        melody["syllables"][1].update(start_eighth=10.5, eighths=0.5)
        melody["syllables"][2].update(start_eighth=11, eighths=5)
        melody["pickup_eighths"] = 0
        with tempfile.TemporaryDirectory() as tmp:
            xml = ET.parse(export_musicxml(melody, Path(tmp) / "score.musicxml"))
            self.assertEqual(len(xml.findall(".//lyric")), 3)
            self.assertTrue(xml.findall(".//tie"))
            self.assertTrue(xml.findall(".//rest"))
            self.assertEqual(xml.findtext(".//bass/bass-step"), "B")
            for measure in xml.findall(".//measure"):
                self.assertEqual(sum(int(n.findtext("duration")) for n in measure.findall("note")), 16)
            midi = mido.MidiFile(export_midi(melody, Path(tmp) / "score.mid"), charset="utf8")
            self.assertEqual(sum(msg.type == "lyrics" for track in midi.tracks for msg in track), 3)
            onsets, tick = [], 0
            for msg in midi.tracks[1]:
                tick += msg.time
                if msg.type == "note_on":
                    onsets.append(tick)
            offset = round(melody["accompaniment"]["lead_in_eighths"] * 240)
            self.assertEqual(onsets, [offset + round(s["start_eighth"] * 240) for s in melody["syllables"]])
            original = load_melody()
            score = ET.parse(export_musicxml(original, Path(tmp) / "benchmark.musicxml"))
            self.assertEqual(len(score.findall(".//lyric")), 13)
            self.assertEqual(sum(int(n.findtext("duration")) for n in score.find(".//measure").findall("note")), 2)

    def test_key_signatures_follow_inferred_tonality_in_both_exports(self):
        for chords, fifths, mode, midi_key in (("Em C D Em", "1", "minor", "Em"),
                                              ("Bb Eb F Bb", "-2", "major", "Bb")):
            melody = generate_variations(parse_inputs("sun moon stars light", chords))[0]["melody"]
            with tempfile.TemporaryDirectory() as tmp:
                xml = ET.parse(export_musicxml(melody, Path(tmp) / "score.musicxml"))
                self.assertEqual(xml.findtext(".//key/fifths"), fifths)
                self.assertEqual(xml.findtext(".//key/mode"), mode)
                midi = mido.MidiFile(export_midi(melody, Path(tmp) / "score.mid"), charset="utf8")
                self.assertEqual([msg.key for msg in midi.tracks[0] if msg.type == "key_signature"], [midi_key])


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        self.payload = {"lyrics": DEFAULT_LYRICS, "chords": DEFAULT_CHORDS, "bpm": 95,
                        "engine": "piper_tts", "vocal_octave": "tenor"}

    def test_generate_shape_validation_and_busy_state(self):
        with patch("app_server.render_session", return_value={"status": "ok", "variations": []}) as render:
            response = self.client.post("/api/generate", json=self.payload)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(len(render.call_args.args[1]), 5)
        for payload in ([], {**self.payload, "bpm": -1}, {**self.payload, "engine": []},
                        *({**self.payload, "engine": key}
                          for key in ("formant", "kokoro_psola", "diffsinger", "nnsvs_midi")),
                        {**self.payload, "chords": ""}, {**self.payload, "vocal_octave": []}):
            self.assertEqual(self.client.post("/api/generate", json=payload).status_code, 400)
        with render_lock:
            self.assertEqual(self.client.post("/api/generate", json=self.payload).status_code, 429)
        self.assertEqual(self.client.post("/api/generate", json=self.payload,
                                         headers={"Origin": "https://example.com"}).status_code, 403)
        self.assertEqual(self.client.get("/requirements.txt").status_code, 404)
        engines = self.client.get("/api/engines")
        self.assertEqual(engines.status_code, 200)
        self.assertEqual([row["key"] for row in engines.json["engines"]], ["piper_tts"])

    def test_prepare_persists_editable_notes_without_rendering(self):
        payload = {key: value for key, value in self.payload.items() if key != "engine"}
        with tempfile.TemporaryDirectory(dir=ROOT / "output", prefix="_test_") as tmp:
            with (patch("session_render.OUTPUT_DIR", Path(tmp) / "output"),
                  patch("session_render.export_midi") as midi,
                  patch("session_render.export_musicxml") as musicxml,
                  patch("app_server.render_session") as render,
                  patch("session_render.importlib.import_module") as load,
                  render_lock):
                response = self.client.post("/api/prepare", json=payload)
                self.assertEqual(response.status_code, 200)
                manifest = response.json
                self.assertEqual(manifest["status"], "ready")
                self.assertIsNone(manifest["model_load_time_s"])
                self.assertEqual(len(manifest["variations"]), 5)
                expected_count = sum(len(line["syllables"]) for line in
                                     parse_inputs(DEFAULT_LYRICS, DEFAULT_CHORDS)["lines"])
                for variation in manifest["variations"]:
                    self.assertEqual(variation["status"], "not_rendered")
                    self.assertEqual(variation["files"], {})
                    self.assertEqual(len(variation["syllables"]), expected_count)
                    self.assertTrue(variation["chords"])
                for mock in (load, midi, musicxml, render):
                    mock.assert_not_called()
            directory = Path(tmp) / "output" / manifest["id"]
            self.assertEqual([file.name for file in directory.iterdir()], ["manifest.json"])
            saved = json.loads((directory / "manifest.json").read_text())
            self.assertEqual(saved, manifest)
            source = saved["variations"][0]
            draft = {"version": 1, "session_id": saved["id"], "source_id": source["id"],
                     "line_index": 0, "syllables": [
                         {key: note[key] for key in ("text", "midi", "start_eighth", "eighths")}
                         for note in source["syllables"]]}
            with patch("app_server.ROOT", Path(tmp)), patch("app_server.render_session", return_value={"status": "ok"}) as render:
                response = self.client.post(f"/api/sessions/{saved['id']}/render-custom", json=draft)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(render.call_args.args[2]["line_index"], 0)
        for invalid in ([], {**payload, "lyrics": ""}, {**payload, "bpm": -1}):
            self.assertEqual(self.client.post("/api/prepare", json=invalid).status_code, 400)

    def test_engine_availability_filters_legacy_results_and_reports_missing_voice(self):
        with tempfile.TemporaryDirectory() as tmp:
            results = Path(tmp) / "results.json"
            results.write_text(json.dumps({"engines": [
                {"key": "formant"}, {"key": "piper_tts", "name": "Piper"},
            ]}), encoding="utf-8")
            with patch("app_server.RESULTS_PATH", results), patch("app_server.ROOT", Path(tmp)):
                response = self.client.get("/api/engines")
        self.assertEqual(response.status_code, 200)
        data = response.json
        self.assertEqual([row["key"] for row in data["benchmark"]["engines"]], ["piper_tts"])
        self.assertFalse(data["engines"][0]["available"])
        self.assertIn("piper/en_US-ryan-medium.onnx", data["engines"][0]["missing"])
        self.assertFalse(data["engines"][0]["fallback_available"])

    def test_variation_failure_keeps_scores_and_renders_remaining(self):
        parsed = parse_inputs("sun", "C")
        variations = generate_variations(parsed)
        payload = {**self.payload, "lyrics": "sun", "chords": "C"}
        vocal = (np.sin(np.arange(44100 * 5) * 2 * np.pi * 220 / 44100).astype(np.float32) * .1,
                 0.6, [], [])
        vocal = (*vocal, [vocal[0]])
        effects = [RuntimeError("injected first variation failure")] + [vocal] * 4
        with tempfile.TemporaryDirectory(dir=ROOT / "output", prefix="_test_") as tmp:
            with (patch("session_render.OUTPUT_DIR", Path(tmp)),
                  patch("engines.engine_phonon_tts.PiperEngine.load"),
                  patch("session_render.render_vocal", side_effect=effects)):
                with self.assertLogs("session_render", level="ERROR"):
                    manifest = render_session(parsed, variations, payload)
            self.assertEqual(manifest["status"], "partial")
            self.assertEqual([v["status"] for v in manifest["variations"]], ["error"] + ["ok"] * 4)
            self.assertIn("musicxml", manifest["variations"][0]["files"])
            path = next(Path(tmp).glob("session_*")) / "manifest.json"
            self.assertEqual(json.loads(path.read_text())["status"], "partial")

    def test_custom_render_validates_source_and_keeps_original_session(self):
        variation = generate_variations(parse_inputs("we are alone", "Em"), 120)[0]
        source = {**variation, **variation["melody"]}
        session_id = "session_" + "a" * 32
        inputs = {**self.payload, "lyrics": "we are alone", "chords": "Em", "bpm": 120}
        manifest = {"input": inputs, "variations": [source]}
        draft = {"version": 1, "session_id": session_id, "source_id": source["id"], "engine": "piper_tts",
                 "syllables": [{k: s[k] for k in ("text", "midi", "start_eighth", "eighths")}
                               for s in source["syllables"]]}
        draft["syllables"][0]["midi"] = 49
        route = f"/api/sessions/{session_id}/render-custom"
        with tempfile.TemporaryDirectory() as tmp, patch("app_server.ROOT", Path(tmp)):
            path = Path(tmp) / "output" / session_id / "manifest.json"
            path.parent.mkdir(parents=True)
            original = json.dumps(manifest)
            path.write_text(original, encoding="utf-8")
            with patch("app_server.render_session", return_value={"status": "ok"}) as render:
                response = self.client.post(route, json=draft)
                self.assertEqual(response.status_code, 200)
                parsed, variations, actual_input = render.call_args.args
                self.assertEqual(len(variations), 1)
                self.assertEqual(variations[0]["melody"]["syllables"][0]["midi"], 49)
                self.assertEqual(actual_input["source_session"], session_id)
                self.assertEqual(actual_input["engine"], "piper_tts")
                self.assertEqual(path.read_text(encoding="utf-8"), original)
                for bad in ([], {**draft, "version": 2}, {**draft, "version": True}, {**draft, "session_id": "wrong"},
                            {**draft, "source_id": "missing"}, {**draft, "syllables": []},
                            {**draft, "engine": []}):
                    self.assertEqual(self.client.post(route, json=bad).status_code, 400)
                with render_lock:
                    self.assertEqual(self.client.post(route, json=draft).status_code, 429)
                self.assertEqual(self.client.post(route, json=draft,
                                                 headers={"Origin": "https://example.com"}).status_code, 403)
                self.assertEqual(self.client.post("/api/sessions/session_bad/render-custom", json=draft).status_code, 404)
                manifest["input"]["engine"] = "formant"
                path.write_text(json.dumps(manifest), encoding="utf-8")
                legacy_draft = {key: value for key, value in draft.items() if key != "engine"}
                self.assertEqual(self.client.post(route, json=legacy_draft).status_code, 200)
                self.assertEqual(render.call_args.args[2]["engine"], "piper_tts")
            with patch("app_server.render_session", side_effect=RuntimeError("injected")):
                with self.assertLogs("app_server", level="ERROR"):
                    self.assertEqual(self.client.post(route, json=draft).status_code, 500)
            self.assertFalse(render_lock.locked())

    def test_line_render_uses_only_selected_notes_and_rebases_chords(self):
        parsed = parse_inputs(DEFAULT_LYRICS, DEFAULT_CHORDS)
        sources = [{**v, **v["melody"]} for v in generate_variations(parsed)]
        session_id = "session_" + "b" * 32
        route = f"/api/sessions/{session_id}/render-custom"
        with tempfile.TemporaryDirectory() as tmp, patch("app_server.ROOT", Path(tmp)):
            path = Path(tmp) / "output" / session_id / "manifest.json"
            path.parent.mkdir(parents=True)
            original = json.dumps({"input": self.payload, "variations": sources})
            path.write_text(original, encoding="utf-8")
            with patch("app_server.render_session", return_value={"status": "ok"}) as render:
                for source in sources:
                    for index in (0, 1, 3):
                        with self.subTest(source=source["id"], line=index):
                            draft = {"version": 1, "session_id": session_id, "source_id": source["id"],
                                     "line_index": index, "syllables": [
                                         {k: s[k] for k in ("text", "midi", "start_eighth", "eighths")}
                                         for s in source["syllables"]]}
                            draft["harmonies"] = [{"name": "Harmony above", "pitches": [
                                s["midi"] + 3 for s in source["syllables"] if s["line_index"] == index]}]
                            response = self.client.post(route, json=draft)
                            self.assertEqual(response.status_code, 200, response.json)
                            _, variations, inputs = render.call_args.args
                            melody = variations[0]["melody"]
                            expected = [s for s in source["syllables"] if s["line_index"] == index]
                            start = min(source["lines"][index]["start_eighth"], expected[0]["start_eighth"])
                            end = source["lines"][index]["end_eighth"] - start
                            self.assertEqual([s["text"] for s in melody["syllables"]],
                                             [s["text"] for s in expected])
                            self.assertEqual(melody["syllables"][0]["start_eighth"],
                                             expected[0]["start_eighth"] - start)
                            self.assertEqual(melody["chords"][0]["start_eighth"], 0)
                            self.assertEqual(melody["chords"][-1]["start_eighth"] +
                                             melody["chords"][-1]["eighths"], end)
                            self.assertEqual(melody["lyric_line"], source["lines"][index]["lyrics"])
                            self.assertEqual(inputs["line_index"], index)
                            self.assertEqual(len(variations[0]["lines"]), 1)
                            harmony = melody["harmonies"][0]
                            self.assertEqual(harmony["pitches"], draft["harmonies"][0]["pitches"])
                            self.assertEqual([s["start_eighth"] for s in harmony["syllables"]],
                                             [s["start_eighth"] for s in melody["syllables"]])
                self.assertEqual(self.client.post(route, json={**draft, "harmonies": [
                    {"name": "Harmony above", "pitches": [128]}]}).status_code, 400)
                for index in (-1, 4, True, "1"):
                    self.assertEqual(self.client.post(route, json={**draft, "line_index": index}).status_code, 400)
                # Valid song-wide timing must still be rejected if it escapes the selected line.
                source = sources[2]
                edits = [{k: s[k] for k in ("text", "midi", "start_eighth", "eighths")}
                         for s in source["syllables"]]
                last = max(i for i, s in enumerate(source["syllables"]) if s["line_index"] == 0)
                edits[last]["eighths"] += 0.5
                self.assertEqual(self.client.post(route, json={
                    **draft, "source_id": source["id"], "line_index": 0, "syllables": edits
                }).status_code, 400)
            self.assertEqual(path.read_text(encoding="utf-8"), original)


class HarmonyTests(unittest.TestCase):
    def test_harmonies_derive_timing_and_words_and_validate_pitches(self):
        source = generate_variations(parse_inputs("we sing tonight", "C"))[0]["melody"]
        notes = source["syllables"]
        pitches = [s["midi"] + 4 for s in notes]
        harmony = build_harmonies(notes, [{"name": "Harmony above", "pitches": pitches}])[0]
        for original, note, pitch in zip(notes, harmony["syllables"], pitches):
            self.assertEqual(note["midi"], pitch)
            for key in ("text", "start_eighth", "eighths", "phonemes"):
                if key in original:
                    self.assertEqual(note[key], original[key])
        for parts in (None, {}, [{"name": "wrong", "pitches": pitches}],
                      [{"name": "Harmony above", "pitches": pitches[:-1]}],
                      *([{"name": "Harmony above", "pitches": [bad] * len(notes)}]
                        for bad in (-1, 128, True, 60.5))):
            with self.assertRaises(ValueError):
                build_harmonies(notes, parts)

    def test_song_assembly_and_exports_preserve_line_harmony_alignment(self):
        parsed = parse_inputs("we sing tonight\nwe are alone", "C\nEm")
        variations = generate_variations(parsed)
        manifest = {"input": {"bpm": 95, "vocal_octave": "tenor"}, "tonality": parsed["tonality"],
                    "variations": [{**v, **v["melody"]} for v in variations]}
        drafts = []
        for index, source in enumerate(manifest["variations"][:2]):
            notes = [s for s in source["syllables"] if s["line_index"] == index]
            drafts.append({"source_id": source["id"], "syllables": notes, "harmonies": [
                {"name": "Harmony below", "pitches": [s["midi"] - 3 for s in notes]}]})
        variation, _ = build_song_render(manifest, drafts)
        melody = variation["melody"]
        self.assertEqual(len(melody["harmonies"]), 2)
        for index, harmony in enumerate(melody["harmonies"]):
            notes = [s for s in melody["syllables"] if s["line_index"] == index]
            self.assertEqual([(s["start_eighth"], s["eighths"], s["text"]) for s in harmony["syllables"]],
                             [(s["start_eighth"], s["eighths"], s["text"]) for s in notes])
        with tempfile.TemporaryDirectory() as tmp:
            xml = ET.parse(export_musicxml(melody, Path(tmp) / "score.musicxml"))
            self.assertEqual(len(xml.findall("part")), 3)
            midi = mido.MidiFile(export_midi(melody, Path(tmp) / "score.mid"))
            for index, harmony in enumerate(melody["harmonies"], 2):
                actual = [msg.note for msg in midi.tracks[index] if msg.type == "note_on"]
                self.assertEqual(actual, harmony["pitches"])
            self.assertEqual(len(midi.tracks), 5)
        single, _ = build_song_render(manifest, drafts, 1)
        self.assertEqual(len(single["melody"]["harmonies"]), 1)
        self.assertEqual(single["melody"]["harmonies"][0]["syllables"][0]["start_eighth"],
                         single["melody"]["syllables"][0]["start_eighth"])

    def test_vocal_render_synthesizes_parts_separately_and_mixes_in_sync(self):
        melody = generate_variations(parse_inputs("sun", "C"))[0]["melody"]
        melody["harmonies"] = build_harmonies(melody["syllables"], [
            {"name": "Harmony above", "pitches": [72]},
            {"name": "Harmony below", "pitches": [48]},
        ])
        calls = []

        def sing(score):
            calls.append(score)
            return SimpleNamespace(audio=np.ones(44100, dtype=np.float32) * 0.1, sample_rate=44100,
                                   onset_offset_s=0, notes=[], status="ok")

        audio, onset, _, errors, stems = render_vocal(SimpleNamespace(key="test", render=sing), melody)
        self.assertEqual(len(calls), 3)
        self.assertEqual([s["syllables"][0]["midi"] for s in calls],
                         [melody["syllables"][0]["midi"], 72, 48])
        self.assertTrue(all(score["syllables"][0]["start_eighth"] == 0 for score in calls))
        start = round((onset + melody["syllables"][0]["start_eighth"] * melody["eighth_note_s"]) * 44100)
        self.assertAlmostEqual(float(audio[start + 100]), 0.3, places=5)
        self.assertEqual(len(stems), 3)
        for stem in stems:
            self.assertEqual(stem.shape, audio.shape)
            self.assertAlmostEqual(float(stem[start + 100]), 0.1, places=5)
        np.testing.assert_allclose(sum(stems), audio)
        self.assertEqual(errors, [])

    def test_render_saves_aligned_dry_stems_without_extra_synthesis(self):
        parsed = parse_inputs("sun\nmoon", "C\nG")
        for harmony_count in (0, 2):
            with self.subTest(harmony_count=harmony_count):
                variation = generate_variations(parsed)[0]
                melody = variation["melody"]
                last_line = [s for s in melody["syllables"] if s["line_index"] == 1]
                melody["harmonies"] = build_harmonies(last_line, [
                    {"name": "Harmony above", "pitches": [72] * len(last_line)},
                    {"name": "Harmony below", "pitches": [48] * len(last_line)},
                ][:harmony_count])
                calls = []

                def sing(score):
                    self.assertNotIn("harmonies", score)
                    calls.append(score)
                    samples = np.arange(44100 * 2) / 44100
                    audio = (0.1 * np.sin(2 * np.pi * score["syllables"][0]["midi"] * 5 * samples))
                    return SimpleNamespace(audio=audio.astype(np.float32), sample_rate=44100,
                                           onset_offset_s=0.1, notes=[], status="ok")

                engine = SimpleNamespace(key="test", load=lambda: None, render=sing)
                _, onset, _, _, raw_stems = render_vocal(engine, melody)
                calls.clear()
                with tempfile.TemporaryDirectory(dir=ROOT / "output", prefix="_test_") as tmp:
                    with (patch("session_render.OUTPUT_DIR", Path(tmp)),
                          patch("engines.engine_phonon_tts.PiperEngine.load"),
                          patch("engines.engine_phonon_tts.PiperEngine.render", side_effect=sing)):
                        manifest = render_session(parsed, [variation], {"engine": "piper_tts"})
                    self.assertEqual(manifest["status"], "ok")
                    self.assertEqual(len(calls), 2 + harmony_count)
                    row = manifest["variations"][0]
                    keys = ["dry_melody", *(f"dry_harmony_{i + 1}" for i in range(harmony_count))]
                    self.assertEqual({key for key in row["files"] if key.startswith("dry_")}, set(keys))
                    dry, sr = sf.read(ROOT / row["files"]["dry"].lstrip("/"), dtype="float32")
                    shift = round((onset - 0.15) * 44100)
                    exported = []
                    for index, key in enumerate(keys):
                        path = ROOT / row["files"][key].lstrip("/")
                        stem, stem_sr = sf.read(path, dtype="float32")
                        self.assertEqual(stem_sr, sr)
                        self.assertEqual(stem.shape, dry.shape)
                        self.assertEqual(sf.info(path).subtype, "FLOAT")
                        self.assertGreater(float(np.max(np.abs(stem))), 0)
                        np.testing.assert_array_equal(np.flatnonzero(stem),
                                                      np.flatnonzero(raw_stems[index][shift:]))
                        exported.append(stem)
                    np.testing.assert_allclose(sum(exported), dry, atol=1 / 32768 + 1e-7)
                    if harmony_count:
                        first_harmony = np.flatnonzero(raw_stems[1])
                        self.assertGreater(first_harmony[0], np.flatnonzero(raw_stems[0])[0])
                        self.assertFalse(np.any(exported[1][:first_harmony[0] - shift]))
                    saved = json.loads((Path(tmp) / manifest["id"] / "manifest.json").read_text())
                    self.assertEqual(saved["variations"][0]["files"], row["files"])


class DiffSingerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        parsed = parse_inputs(DEFAULT_LYRICS, DEFAULT_CHORDS)
        cls.variations = generate_variations(parsed)
        cls.manifest = {
            "input": {"bpm": 95, "vocal_octave": "tenor"}, "tonality": parsed["tonality"],
            "variations": [{**v, **v["melody"]} for v in cls.variations],
        }

    def drafts(self, sources):
        return [{"source_id": self.variations[source]["id"],
                 "syllables": [{k: s[k] for k in ("text", "midi", "start_eighth", "eighths")}
                               for s in self.variations[source]["melody"]["syllables"]
                               if s["line_index"] == index]}
                for index, source in enumerate(sources)]

    def test_whole_song_preserves_uniform_source_and_pickups(self):
        for index, original in enumerate(self.variations):
            with self.subTest(source=original["id"]):
                result, warnings = build_song_render(self.manifest, self.drafts([index] * 4))
                signature = lambda melody: [(s["text"], s["midi"], s["start_eighth"], s["eighths"])
                                             for s in melody["syllables"]]
                self.assertEqual(signature(result["melody"]), signature(original["melody"]))
                self.assertEqual(result["melody"]["chords"], original["melody"]["chords"])
                self.assertFalse(warnings)

    def test_mixed_lines_keep_edits_and_make_room_for_pickups(self):
        drafts = self.drafts([1, 0, 2, 4])
        drafts[2]["syllables"][0]["midi"] = 60
        result, warnings = build_song_render(self.manifest, drafts)
        notes = result["melody"]["syllables"]
        self.assertTrue(any("Added a bar before line 2" in w for w in warnings))
        self.assertTrue(all(a["start_eighth"] + a["eighths"] <= b["start_eighth"]
                            for a, b in zip(notes, notes[1:])))
        self.assertEqual(next(s for s in notes if s["line_index"] == 2)["midi"], 60)
        for index in range(4):
            part = [s for s in notes if s["line_index"] == index]
            self.assertEqual([s["midi"] for s in part], [s["midi"] for s in drafts[index]["syllables"]])
            self.assertEqual([s["start_eighth"] - part[0]["start_eighth"] for s in part],
                             [s["start_eighth"] - drafts[index]["syllables"][0]["start_eighth"]
                              for s in drafts[index]["syllables"]])
        line, _ = build_song_render(self.manifest, drafts, 1)
        self.assertEqual({s["line_index"] for s in line["melody"]["syllables"]}, {1})
        with self.assertRaises(ValueError):
            build_song_render(self.manifest, drafts, True)
        drafts[0]["syllables"].pop()
        with self.assertRaisesRegex(ValueError, "syllable count"):
            build_song_render(self.manifest, drafts)

    def test_parameters_reject_invalid_values_and_unsupported_controls(self):
        from engines.engine_diffsinger import validate_options

        profile = {"modes": [{"id": "core"}], "pitch": True, "expression": True,
                   "timbre": False, "velocity": True, "velocity_range": [0.5, 2]}
        for settings in ({"steps": True}, {"pitch_steps": 1.5}, {"timbre": .5},
                         {"expression": float("nan")}, {"mode": "other"}, {"unknown": 1},
                         {"pitch_mode": "wrong"}, {"velocity": 4}):
            with self.subTest(settings=settings), self.assertRaises(ValueError):
                validate_options(settings, profile)
        self.assertEqual(validate_options({"pitch_mode": "score"}, profile)["mode"], "core")

    def test_frame_allocation_and_sampling_preserve_model_contracts(self):
        from engines.engine_diffsinger import _allocate, _sampling

        frames = _allocate(np.array([1., 8., 1.]), 23)
        self.assertEqual(int(frames.sum()), 23)
        self.assertTrue(np.all(frames > 0))
        self.assertGreater(frames[1], frames[0])
        with self.assertRaises(ValueError):
            _allocate(np.array([1., 1., 1.]), 2)
        class Model:
            def get_inputs(self):
                return []
        values = _sampling({"max_depth": 400}, 30, Model())
        self.assertEqual(values["depth"] % values["speedup"], 0)
        self.assertGreaterEqual(values["depth"] / values["speedup"], 30)

    def test_profile_loading_reports_missing_assets_and_invalid_yaml(self):
        from engines.engine_diffsinger import _asset, read_profile, register_profile

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "dsconfig.yaml").write_text("acoustic: [unclosed", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Invalid YAML"):
                read_profile(folder)
            with self.assertRaisesRegex(ValueError, "outside voicebank"):
                _asset(folder, folder, "../outside.onnx")
            with self.assertRaisesRegex(ValueError, "absolute"):
                register_profile("relative-voice-folder")

    def make_variance_voicebank(self, root, multilingual=False):
        import yaml

        phones = {p: i for i, p in enumerate(("SP", "aa", "iy", "s", "w", "L", "t", "t0"))}
        if multilingual:
            phones = {p if p == "SP" else f"en/{p}": i for p, i in phones.items()}
        config = {"phonemes": "phones.json", "sample_rate": 44100, "hop_size": 512,
                  "num_mel_bins": 128, "mel_base": "e", "use_tension_embed": True}
        if multilingual:
            config.update(use_lang_id=True, languages="languages.json")
            (root / "languages.json").write_text('{"en": 2}', encoding="utf-8")
        vocoder = root / "dsvocoder"
        vocoder.mkdir()
        (vocoder / "vocoder.yaml").write_text(yaml.safe_dump({
            **config, "model": "vocoder.onnx",
        }), encoding="utf-8")
        (vocoder / "vocoder.onnx").touch()
        (root / "phones.json").write_text(json.dumps(phones), encoding="utf-8")
        (root / "acoustic.onnx").touch()
        (root / "dsconfig.yaml").write_text(yaml.safe_dump({
            **config, "acoustic": "acoustic.onnx",
        }), encoding="utf-8")
        for offset, (folder, key) in enumerate(
            (("dsdur", "dur"), ("dspitch", "pitch"), ("dsvariance", "variance")), 1
        ):
            base = root / folder
            base.mkdir()
            if multilingual:
                (base / "languages.json").write_text(json.dumps({"en": offset + 2}), encoding="utf-8")
            (base / "phones.json").write_text(
                json.dumps({p: i + offset * 10 for p, i in phones.items()}), encoding="utf-8")
            (base / f"{folder}-linguistic.onnx").touch()
            (base / f"{key}.onnx").touch()
            (base / "dsconfig.yaml").write_text(yaml.safe_dump({
                **config, "linguistic": f"{folder}-linguistic.onnx", key: f"{key}.onnx",
                "use_expr": True, **{f"predict_{v}": True for v in
                                    ("energy", "breathiness", "voicing", "tension")},
            }), encoding="utf-8")
        (root / "dsdur" / "dsdict-en.yaml").write_text(yaml.safe_dump({
            "replacements": [{"from": "v", "to": "w"}, {"from": "w", "to": "L"},
                             {"from": "t", "to": "t0"}],
        }), encoding="utf-8")
        return phones

    def test_shared_package_discovery_keeps_assets_inside_singer_or_core(self):
        import yaml
        from engines.engine_diffsinger import _asset, profiles, read_profile, register_profile

        with tempfile.TemporaryDirectory() as tmp:
            voices = Path(tmp) / "voices"
            package = voices / "JoNah package"
            singer = package / "Singer"
            singer.mkdir(parents=True)
            self.make_variance_voicebank(singer)
            core = package / "0_CORE"
            core.mkdir()
            (singer / "acoustic.onnx").rename(core / "acoustic.onnx")
            path = singer / "dsconfig.yaml"
            config = yaml.safe_load(path.read_text(encoding="utf-8"))
            config["acoustic"] = "../0_CORE/acoustic.onnx"
            path.write_text(yaml.safe_dump(config), encoding="utf-8")
            (singer / "character.yaml").write_text("name: JoNah test singer\n", encoding="utf-8")
            (package / "unrelated.onnx").touch()
            profile = read_profile(package)
            self.assertEqual(profile["path"], str(singer.resolve()))
            self.assertEqual(profile["name"], "JoNah test singer")
            self.assertEqual(_asset(singer, singer, config["acoustic"]), (core / "acoustic.onnx").resolve())
            with self.assertRaisesRegex(ValueError, "outside voicebank"):
                _asset(singer, singer, "../unrelated.onnx")
            with (patch("engines.engine_diffsinger.VOICE_DIR", voices),
                  patch("engines.engine_diffsinger.PROFILE_PATH", Path(tmp) / "profiles.json")):
                self.assertEqual([p["id"] for p in profiles()], [profile["id"]])
                self.assertTrue(register_profile(str(package))["available"])
                self.assertEqual(len(profiles()), 1)

    def test_language_profiles_reject_missing_or_invalid_ids(self):
        from engines.engine_diffsinger import read_profile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.make_variance_voicebank(root, multilingual=True)
            self.assertTrue(read_profile(root)["available"])
            path = root / "dspitch" / "languages.json"
            for value in ({"en": True}, {"en": -1}, {"en": "2"}, {"fr": 1}):
                path.write_text(json.dumps(value), encoding="utf-8")
                with self.subTest(value=value), self.assertRaisesRegex(ValueError, "language"):
                    read_profile(root)

    def test_variance_profile_requires_predictions_and_complete_predictor_vocabularies(self):
        import yaml
        from engines.engine_diffsinger import read_profile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.make_variance_voicebank(root)
            self.assertTrue(read_profile(root)["variance"])
            path = root / "dsvariance" / "dsconfig.yaml"
            original = path.read_text(encoding="utf-8")
            config = yaml.safe_load(original)
            config["predict_tension"] = False
            path.write_text(yaml.safe_dump(config), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "every required acoustic control"):
                read_profile(root)
            path.write_text(original, encoding="utf-8")
            vocabulary = root / "dspitch" / "phones.json"
            vocabulary.write_text('{"SP": 0}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "dspitch is missing"):
                read_profile(root)

    def test_predictors_need_english_phones_not_unused_training_tokens(self):
        from engines.engine_diffsinger import read_profile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            phones = self.make_variance_voicebank(root, multilingual=True)
            phones.update({"xxx": 100, "ja/a": 101})
            (root / "phones.json").write_text(json.dumps(phones), encoding="utf-8")
            (root / "languages.json").write_text('{"en": 2, "ja": 3}', encoding="utf-8")
            self.assertTrue(read_profile(root)["available"])
            path = root / "dspitch" / "phones.json"
            predictor_phones = json.loads(path.read_text(encoding="utf-8"))
            del predictor_phones["en/t0"]
            path.write_text(json.dumps(predictor_phones), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "dspitch is missing"):
                read_profile(root)

    def test_predictor_speakers_match_names_before_using_legacy_order(self):
        from engines.engine_diffsinger import DiffSingerEngine

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            np.full(256, .25, dtype="<f4").tofile(root / "tiger_fresh.emb")
            np.full(256, .75, dtype="<f4").tofile(root / "tiger_glam.emb")
            engine = DiffSingerEngine.__new__(DiffSingerEngine)
            engine.root = root
            engine.profile = {"modes": [{"id": "acoustic/tiger_glam"},
                                        {"id": "acoustic/tiger_fresh"}]}
            engine.settings = {"mode": "acoustic/tiger_glam"}
            config = {"speakers": ["tiger_fresh", "tiger_glam"]}
            embedding = engine._speaker(config, root, 3)["spk_embed"]
            np.testing.assert_array_equal(embedding, np.full((1, 3, 256), .75))
            engine.settings["mode"] = "acoustic/legacy_power"
            engine.profile["modes"][0]["id"] = "acoustic/legacy_power"
            embedding = engine._speaker(config, root, 3)["spk_embed"]
            np.testing.assert_array_equal(embedding, np.full((1, 3, 256), .25))

    def test_bank_replacements_predictor_tokens_and_learned_variance_are_used(self):
        from engines.engine_diffsinger import DiffSingerEngine, VARIANCES, read_profile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            vocabulary = self.make_variance_voicebank(root, multilingual=True)
            feeds = {}

            class Model:
                def __init__(self, path):
                    self.name = path.stem

                def get_inputs(self):
                    if self.name.endswith("-linguistic"):
                        names = ["tokens", "word_div", "word_dur"] if self.name.startswith("dsdur") else [
                            "tokens", "ph_dur"]
                        names.append("languages")
                    else:
                        names = {
                            "dur": ["encoder_out", "x_masks", "ph_midi"],
                            "pitch": ["encoder_out", "ph_dur", "note_midi", "note_rest", "note_dur",
                                      "pitch", "expr", "retake", "steps"],
                            "variance": ["encoder_out", "ph_dur", "pitch", *VARIANCES, "retake", "steps"],
                            "acoustic": ["tokens", "languages", "durations", "f0", "tension", "gender", "velocity", "steps"],
                            "vocoder": ["mel", "f0"],
                        }[self.name]
                    ints = {"tokens", "word_div", "word_dur", "ph_dur", "ph_midi",
                            "note_dur", "durations", "steps", "languages"}
                    bools = {"x_masks", "note_rest", "retake"}
                    return [SimpleNamespace(name=n, shape=[] if n == "steps" else [1, "n"],
                                            type="tensor(int64)" if n in ints else
                                            "tensor(bool)" if n in bools else "tensor(float)")
                            for n in names]

                def get_outputs(self):
                    return [SimpleNamespace(name=f"{n}_pred") for n in reversed(VARIANCES)]

                def run(self, _, values):
                    feeds[self.name] = values
                    if self.name.endswith("-linguistic"):
                        count = values["tokens"].shape[1]
                        return [np.zeros((1, count, 256)), np.zeros((1, count), dtype=bool)]
                    if self.name == "dur":
                        return [np.ones_like(values["ph_midi"], dtype=np.float32)]
                    if self.name == "pitch":
                        return [np.repeat(values["note_midi"], values["note_dur"][0])[None]]
                    if self.name == "variance":
                        return [np.full_like(values["pitch"], .4 if n == "tension" else .1)
                                for n in reversed(VARIANCES)]
                    if self.name == "acoustic":
                        return [np.zeros((*values["f0"].shape, 128))]
                    return [np.sin(np.arange(values["f0"].size * 512) * .03).astype(np.float32)]

            with patch("engines.engine_diffsinger._session", side_effect=Model):
                engine = DiffSingerEngine(read_profile(root), {})
                engine.load()
                melody = {"eighth_note_s": .25, "syllables": [
                    {"start_eighth": 0, "eighths": 2, "midi": 60,
                     "arpabet": ["V", "W", "T", "AA"], "word": "test"},
                ]}
                for mode in ("predicted", "score"):
                    engine.settings["pitch_mode"] = mode
                    result = engine.render(melody)
                    self.assertGreater(result.audio.size, 0)
                    sequence = ["SP", "en/w", "en/L", "en/t0", "en/aa", "SP"]
                    acoustic_tokens = np.array([[vocabulary[p] for p in sequence]])
                    np.testing.assert_array_equal(feeds["acoustic"]["tokens"], acoustic_tokens)
                    np.testing.assert_array_equal(feeds["acoustic"]["languages"], [[0, 2, 2, 2, 2, 0]])
                    for folder, offset in (("dsdur", 10), ("dspitch", 20), ("dsvariance", 30)):
                        np.testing.assert_array_equal(
                            feeds[f"{folder}-linguistic"]["tokens"], acoustic_tokens + offset)
                        language = offset // 10 + 2
                        np.testing.assert_array_equal(
                            feeds[f"{folder}-linguistic"]["languages"],
                            [[0, language, language, language, language, 0]])
                    np.testing.assert_allclose(feeds["acoustic"]["tension"], .4)
                    self.assertEqual(feeds["variance"]["retake"].shape[-1], 4)
                    self.assertTrue(feeds["variance"]["retake"].all())

    def test_render_api_validates_snapshot_and_shares_existing_lock(self):
        profile = {"id": "test-profile", "name": "Test voice", "notice": "Test terms",
                   "modes": [{"id": "core"}], "pitch": True, "expression": True,
                   "timbre": False, "velocity": True, "velocity_range": [0.5, 2]}
        session_id = "session_" + "b" * 32
        payload = {"version": 1, "session_id": session_id, "profile_id": profile["id"],
                   "settings": {"steps": 20}, "lines": self.drafts([1, 0, 2, 4])}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "output" / session_id
            source.mkdir(parents=True)
            path = source / "manifest.json"
            original = json.dumps(self.manifest)
            path.write_text(original, encoding="utf-8")
            with (patch("app_server.ROOT", root),
                  patch("engines.engine_diffsinger.resolve_profile", return_value=profile),
                  patch("app_server.render_session", return_value={"status": "ok"}) as render):
                client = app.test_client()
                route = f"/api/sessions/{session_id}/render-diffsinger"
                response = client.post(route, json=payload)
                self.assertEqual(response.status_code, 200, response.json)
                parsed, variations, inputs = render.call_args.args
                self.assertEqual(len(variations[0]["melody"]["syllables"]), 45)
                self.assertEqual(inputs["engine"], "diffsinger")
                self.assertEqual(inputs["settings"]["steps"], 20)
                self.assertEqual(inputs["source_session"], session_id)
                self.assertTrue(parsed["warnings"])
                self.assertEqual(path.read_text(encoding="utf-8"), original)
                with patch("app_server.render_session") as forbidden:
                    self.assertEqual(client.post(route, json={**payload, "version": True}).status_code, 400)
                    self.assertEqual(client.post(route, json={**payload, "settings": {"steps": False}}).status_code, 400)
                    render_lock.acquire()
                    try:
                        self.assertEqual(client.post(route, json=payload).status_code, 429)
                    finally:
                        render_lock.release()
                    forbidden.assert_not_called()


class PiperSetupTests(unittest.TestCase):
    def test_download_is_atomic_and_skips_an_installed_file(self):
        with tempfile.TemporaryDirectory() as tmp, patch("setup_voicebanks.ROOT", Path(tmp)):
            dest = Path(tmp) / "piper" / "voice.onnx"
            def retrieve(url, filename, hook):
                Path(filename).write_bytes(b"voice data")
            with patch("setup_voicebanks.urllib.request.urlretrieve", side_effect=retrieve) as get:
                setup_voicebanks.download("https://example.com/voice", dest)
                setup_voicebanks.download("https://example.com/voice", dest)
            self.assertEqual(get.call_count, 1)
            self.assertEqual(dest.read_bytes(), b"voice data")
            self.assertFalse(dest.with_suffix(".onnx.part").exists())

    def test_failed_or_empty_download_is_not_installed_and_returns_failure(self):
        for fail in (True, False):
            with self.subTest(fail=fail), tempfile.TemporaryDirectory() as tmp:
                dest = Path(tmp) / "voice.onnx"
                def retrieve(url, filename, hook):
                    Path(filename).write_bytes(b"partial" if fail else b"")
                    if fail:
                        raise OSError("injected network failure")
                with (patch("setup_voicebanks.DOWNLOADS", [("https://example.com/voice", dest)]),
                      patch("setup_voicebanks.urllib.request.urlretrieve", side_effect=retrieve),
                      patch("setup_voicebanks.sys.stderr", new_callable=io.StringIO) as errors):
                    self.assertEqual(setup_voicebanks.main([]), 1)
                self.assertIn("Piper download failed", errors.getvalue())
                self.assertFalse(dest.exists())
                self.assertFalse(dest.with_suffix(".onnx.part").exists())


@unittest.skipUnless(os.environ.get("VOCAL_TEST_URL"), "Set VOCAL_TEST_URL to run real CPU synthesis over HTTP.")
class LiveApiTests(unittest.TestCase):
    def test_default_four_line_piper_session(self):
        import soundfile as sf
        import pyloudnorm as pyln

        base = os.environ["VOCAL_TEST_URL"].rstrip("/")
        payload = {"lyrics": DEFAULT_LYRICS, "chords": DEFAULT_CHORDS, "bpm": 95,
                   "engine": "piper_tts", "vocal_octave": "tenor"}
        request = urllib.request.Request(base + "/api/generate", json.dumps(payload).encode(),
                                         headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=600) as response:
            manifest = json.load(response)
        self.assertEqual(manifest["status"], "ok", json.dumps([
            (v["id"], v["error"]) for v in manifest["variations"]]))
        self.assertEqual(len(manifest["variations"]), 5)
        self.assertEqual(manifest["tonality"]["name"], "E minor")
        self.assertEqual(manifest["tonality"]["relative_key"], "G major")
        meter = pyln.Meter(44100)
        for variation in manifest["variations"]:
            self.assertEqual(len(variation["syllables"]), 45)
            self.assertTrue(all(s["midi"] % 12 in {0, 2, 4, 6, 7, 9, 11} for s in variation["syllables"]))
            for kind in ("musicxml", "midi", "dry", "mix", "melody"):
                with urllib.request.urlopen(base + variation["files"][kind]) as response:
                    self.assertEqual(response.status, 200)
                    if kind in ("dry", "mix"):
                        self.assertEqual(response.headers.get_content_type(), "audio/wav")
            score = ET.parse(ROOT / variation["files"]["musicxml"].lstrip("/"))
            self.assertEqual(len(score.findall(".//lyric")), 45)
            self.assertEqual(score.findtext(".//key/fifths"), "1")
            self.assertEqual(score.findtext(".//key/mode"), "minor")
            midi = mido.MidiFile(ROOT / variation["files"]["midi"].lstrip("/"), charset="utf8")
            self.assertEqual(sum(m.type == "lyrics" for t in midi.tracks for m in t), 45)
            for kind in ("dry", "mix"):
                samples, sr = sf.read(ROOT / variation["files"][kind].lstrip("/"))
                self.assertEqual(sr, 44100)
                self.assertTrue(np.isfinite(samples).all())
                self.assertGreater(float(np.max(np.abs(samples))), .01)
                self.assertLessEqual(float(np.max(np.abs(samples))), 10 ** (-1 / 20) + .0001)
                loudness = meter.integrated_loudness(samples)
                recorded = variation["loudness"][kind]["output_lufs"]
                self.assertAlmostEqual(loudness, recorded, delta=.15)
            print(f"\n{variation['id']}: {variation['render_time_s']:.2f}s render, "
                  f"{variation['audio_duration_s']:.2f}s audio, "
                  f"{variation['loudness']['mix']['output_lufs']} LUFS mix")
        with urllib.request.urlopen(base + "/api/sessions/" + manifest["id"]) as response:
            self.assertEqual(json.load(response)["status"], "ok")
        print(f"\nSession: {base}/#{manifest['id']}\nManifest: {ROOT / 'output' / manifest['id'] / 'manifest.json'}")


if __name__ == "__main__":
    unittest.main()
