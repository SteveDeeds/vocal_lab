"""Render session variations with isolated errors and persistent score/audio manifests."""
from __future__ import annotations

import copy
import datetime as dt
import importlib
import json
import logging
import time
import traceback
import uuid
from pathlib import Path

import numpy as np
import soundfile as sf

from audio_utils import TARGET_SR, normalize_lufs, resample
from benchmark import ENGINES
from engines.common import OUTPUT_DIR, ROOT, VocalEngine, total_vocal_duration
from engines.score_export import export_midi, export_musicxml
from synth_backing import mix_with_backing, render_backing


def _url(path: Path) -> str:
    return "/" + path.relative_to(ROOT).as_posix()


def _write_manifest(directory: Path, manifest: dict) -> None:
    temporary = directory / "manifest.tmp"
    temporary.write_text(json.dumps(manifest, indent=2, ensure_ascii=True), encoding="utf-8")
    temporary.replace(directory / "manifest.json")


def _parts(melody: dict) -> list[tuple[int, list[dict]]]:
    parts: list[tuple[int, list[dict]]] = []
    for voice_index, voice in enumerate([melody, *melody.get("harmonies", [])]):
        current = None
        for syl in voice["syllables"]:
            if current is None or current[-1]["line_index"] != syl["line_index"]:
                current = []
                parts.append((voice_index, current))
            current.append(syl)
    return parts


def render_vocal(engine: VocalEngine, melody: dict) -> tuple[np.ndarray, float, list[str], list[str], list[np.ndarray]]:
    """Render each part once, retaining aligned stems and their combined vocal."""
    preroll = 0.6
    duration = total_vocal_duration(melody)
    out = np.zeros(round((duration + preroll + 1.0) * TARGET_SR), dtype=np.float32)
    stems = [np.zeros_like(out) for _ in [melody, *melody.get("harmonies", [])]]
    messages: list[str] = []
    errors: list[str] = []
    for voice_index, part in _parts(melody):
        local = copy.deepcopy(melody)
        local.pop("harmonies", None)
        base = part[0]["start_eighth"]
        local["syllables"] = [{**s, "start_eighth": s["start_eighth"] - base} for s in part]
        result = engine.render(local)
        audio = resample(np.asarray(result.audio, dtype=np.float32), result.sample_rate, TARGET_SR)
        if audio.ndim != 1 or not audio.size or not np.isfinite(audio).all():
            raise ValueError(f"{engine.key} returned invalid audio for line {part[0]['line_index'] + 1}.")
        start = round((preroll + base * melody["eighth_note_s"] - result.onset_offset_s) * TARGET_SR)
        if start < 0:
            audio, start = audio[-start:], 0
        # Do not let a phrase's tail leak across an explicitly notated rest.
        end = min(len(out), start + len(audio),
                  round((preroll + (part[-1]["start_eighth"] + part[-1]["eighths"]) * melody["eighth_note_s"]) * TARGET_SR))
        if end > start:
            out[start:end] += audio[:end - start]
            stems[voice_index][start:end] += audio[:end - start]
        messages.extend(f"Line {part[0]['line_index'] + 1}: {note}" for note in result.notes)
        if result.status != "ok":
            errors.append(result.error or f"{engine.key} returned {result.status}.")
    return out, preroll, list(dict.fromkeys(messages)), list(dict.fromkeys(errors)), stems


def _new_session(parsed: dict, request_data: dict, status: str) -> tuple[Path, dict]:
    session_id = "session_" + uuid.uuid4().hex
    directory = OUTPUT_DIR / session_id
    directory.mkdir(parents=True)
    manifest = {
        "id": session_id, "created_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "status": status, "input": request_data, "warnings": parsed["warnings"],
        "tonality": parsed["tonality"],
        "assumptions": [
            "Explicit | or - groups are 4/4 bars with equally shared chords; the final chord holds "
            "through any remaining template bars. Without separators, chords span whole bars. "
            "Extra chord bars remain melody rests.",
            "Melody priorities guide omissions (rests); crowded lyrics split longer notes on a sixteenth grid. "
            "Multi-syllable words repeat a pitch when harmonic constraints permit.",
            "One major/minor key is inferred from all chord lines; "
            "cadences favor the tonic and the relative key is shown as an alternative.",
            "Pronunciation and lexical stress are heuristic; unknown words are explicitly flagged.",
            ("This is a user-edited melody snapshot; the source session and idea are recorded in input."
             if request_data.get("source_session") else
             "These are deterministic musical templates, not a trained melody-composition model."),
        ],
        "variations": [], "model_load_time_s": None,
        "manifest_url": _url(directory / "manifest.json"),
    }
    return directory, manifest


def _variation_row(variation: dict) -> dict:
    melody = variation["melody"]
    row = {k: variation[k] for k in ("id", "name", "description", "lines")}
    row.update(status="error", error=None, files={}, notes=[], render_time_s=None,
               tonality=melody["tonality"],
               syllables=melody["syllables"], chords=melody["chords"],
               tempo_bpm=melody["tempo_bpm"], pickup_eighths=melody["pickup_eighths"])
    row["harmonies"] = melody.get("harmonies", [])
    if "template" in variation:
        row["template"] = copy.deepcopy(variation["template"])
    return row


def append_prepared_variation(directory: Path, manifest: dict, variation: dict) -> dict:
    row = _variation_row(variation)
    row["status"] = "not_rendered"
    manifest["variations"].append(row)
    _write_manifest(directory, manifest)
    return row


def prepare_session(parsed: dict, variations: list[dict], request_data: dict) -> dict:
    """Persist editable phrasing data without loading a voice or rendering files."""
    start = time.perf_counter()
    directory, manifest = _new_session(parsed, request_data, "ready")
    for variation in variations:
        row = _variation_row(variation)
        row["status"] = "not_rendered"
        manifest["variations"].append(row)
    manifest["total_time_s"] = time.perf_counter() - start
    _write_manifest(directory, manifest)
    return manifest


def render_session(parsed: dict, variations: list[dict], request_data: dict) -> dict:
    directory, manifest = _new_session(parsed, request_data, "rendering")
    _write_manifest(directory, manifest)
    engine, load_error = None, None
    t0 = time.perf_counter()
    try:
        if request_data["engine"] == "diffsinger":
            from engines.engine_diffsinger import DiffSingerEngine, resolve_profile

            engine = DiffSingerEngine(resolve_profile(request_data["profile_id"]), request_data["settings"])
        else:
            engine = importlib.import_module(dict(ENGINES)[request_data["engine"]]).create()
        engine.load()
    except Exception as exc:
        load_error = f"Model load failed: {type(exc).__name__}: {exc}"
        logging.getLogger(__name__).exception(load_error)
        manifest["load_error"] = load_error
    manifest["model_load_time_s"] = time.perf_counter() - t0
    for variation in variations:
        folder = directory / variation["id"]
        folder.mkdir()
        melody = variation["melody"]
        row = _variation_row(variation)
        start = time.perf_counter()
        try:
            melody_path = folder / "melody.json"
            melody_path.write_text(json.dumps(melody, indent=2), encoding="utf-8")
            row["files"]["melody"] = _url(melody_path)
            row["files"]["musicxml"] = _url(export_musicxml(melody, folder / "melody.musicxml"))
            row["files"]["midi"] = _url(export_midi(melody, folder / "melody.mid"))
            if load_error:
                raise RuntimeError(load_error)
            melody["output_dir"] = str(folder)
            render_start = time.perf_counter()
            vocal, onset, notes, errors, stems = render_vocal(engine, melody)
            row["render_time_s"] = time.perf_counter() - render_start
            audio, loudness = normalize_lufs(vocal, TARGET_SR)
            shift = round((onset - 0.15) * TARGET_SR)
            dry = audio[shift:] if shift >= 0 else np.pad(audio, (-shift, 0))
            mixed, mix_loudness = mix_with_backing(audio, onset, render_backing(melody), melody)
            for kind, samples in (("dry", dry), ("mix", mixed)):
                path = folder / f"{kind}.wav"
                sf.write(str(path), samples, TARGET_SR, subtype="PCM_16")
                row["files"][kind] = _url(path)
            # Share the combined vocal's gain so the stems retain their mix balance.
            peak = float(np.max(np.abs(vocal)))
            stem_gain = float(np.max(np.abs(audio))) / peak if peak else 1.0
            for index, stem in enumerate(stems):
                samples = stem * stem_gain
                samples = samples[shift:] if shift >= 0 else np.pad(samples, (-shift, 0))
                kind = "dry_melody" if index == 0 else f"dry_harmony_{index}"
                path = folder / f"{kind}.wav"
                sf.write(str(path), samples, TARGET_SR, subtype="FLOAT")
                row["files"][kind] = _url(path)
            row.update(status="fallback" if errors else "ok", error="; ".join(errors) or None,
                       notes=notes, loudness={"dry": loudness, "mix": mix_loudness},
                       audio_duration_s=len(dry) / TARGET_SR)
        except Exception as exc:
            row.update(error=f"{type(exc).__name__}: {exc}", traceback=traceback.format_exc())
            logging.getLogger(__name__).exception("Variation %s failed", variation["id"])
        row["total_time_s"] = time.perf_counter() - start
        manifest["variations"].append(row)
        _write_manifest(directory, manifest)
    statuses = {row["status"] for row in manifest["variations"]}
    manifest["status"] = "ok" if statuses == {"ok"} else "error" if statuses == {"error"} else "partial"
    manifest["total_time_s"] = time.perf_counter() - t0
    _write_manifest(directory, manifest)
    return manifest
