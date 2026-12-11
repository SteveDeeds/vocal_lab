"""Loopback-only Flask server for the benchmark and phrasing generator."""
from __future__ import annotations

import argparse
import importlib.util
import json
import logging
import re
import threading
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from flask import Flask, abort, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException

from benchmark import ENGINES, RESULTS_PATH, ROOT
from engines.score_export import export_ustx
from generator import build_custom_variation, build_harmonies, build_song_render, generate_variations
from melody_templates import load_templates, save_template
from parser import DEFAULT_CHORDS, DEFAULT_LYRICS, parse_inputs
from session_render import append_prepared_variation, prepare_session, render_session

app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024
render_lock = threading.Lock()
profile_lock = threading.Lock()
session_lock = threading.Lock()
ENGINE_REQUIREMENTS = {
    "piper_tts": (["piper", "pyworld", "onnx"], ["piper/en_US-ryan-medium.onnx", "piper/en_US-ryan-medium.onnx.json"]),
}


@app.before_request
def local_only() -> None:
    if request.host.split(":")[0].lower() not in ("127.0.0.1", "localhost"):
        abort(403, "Use the local loopback URL.")
    if request.method == "POST":
        origin = request.headers.get("Origin")
        if origin and urlsplit(origin).netloc.lower() != request.host.lower():
            abort(403, "Cross-origin generation is not allowed.")


@app.errorhandler(HTTPException)
def http_error(exc: HTTPException):
    return jsonify(error=exc.description), exc.code


@app.errorhandler(Exception)
def server_error(exc: Exception):
    app.logger.exception("Request failed")
    return jsonify(error=f"{type(exc).__name__}: {exc}"), 500


@app.get("/")
def index():
    return send_from_directory(ROOT, "index.html")


@app.get("/<filename>")
def static_asset(filename: str):
    if filename not in {"app.js", "templates.js", "styles.css", "results.json"}:
        abort(404)
    return send_from_directory(ROOT, filename, max_age=0)


@app.get("/output/<path:filename>")
def output_file(filename: str):
    return send_from_directory(ROOT / "output", filename,
                               mimetype="audio/wav" if filename.endswith(".wav") else None)


@app.get("/api/engines")
def engines():
    benchmark = json.loads(RESULTS_PATH.read_text(encoding="utf-8")) if RESULTS_PATH.exists() else None
    if benchmark:
        benchmark["engines"] = [row for row in benchmark["engines"] if row["key"] in dict(ENGINES)]
    rows = {r["key"]: r for r in benchmark["engines"]} if benchmark else {}
    available = []
    for key, module in ENGINES:
        packages, files = ENGINE_REQUIREMENTS[key]
        missing = [p for p in packages if importlib.util.find_spec(p) is None]
        missing += [f for f in files if not (ROOT / "models" / Path(f)).exists()]
        available.append({"key": key, "name": rows.get(key, {}).get("name", key), "module": module,
                          "available": not missing, "missing": missing,
                          "fallback_available": False, "benchmark": rows.get(key)})
    return jsonify(engines=available, benchmark=benchmark,
                   defaults={"lyrics": DEFAULT_LYRICS, "chords": DEFAULT_CHORDS, "bpm": 95,
                             "engine": "piper_tts", "vocal_octave": "tenor"})


@app.get("/api/sessions/<session_id>")
def session(session_id: str):
    if not re.fullmatch(r"session_[0-9a-f]{32}", session_id):
        abort(404)
    return send_from_directory(ROOT / "output" / session_id, "manifest.json", max_age=0)


@app.post("/api/generate")
@app.post("/api/prepare")
def generate():
    data = request.get_json()
    if not isinstance(data, dict):
        abort(400, "Request JSON must be an object.")
    engine = data.get("engine", "piper_tts")
    if not isinstance(engine, str) or engine not in dict(ENGINES):
        abort(400, "Unknown vocal engine.")
    try:
        parsed = parse_inputs(data.get("lyrics"), data.get("chords"))
        bpm, octave = data.get("bpm", 95), data.get("vocal_octave", "tenor")
        if not isinstance(octave, str):
            raise ValueError("vocal_octave must be 'tenor' or 'alto'.")
        variations = generate_variations(parsed, bpm, octave)
    except ValueError as exc:
        abort(400, str(exc))
    inputs = {k: data[k] for k in ("lyrics", "chords")}
    inputs.update(bpm=bpm, vocal_octave=octave, engine=engine)
    if request.path == "/api/prepare":
        return jsonify(prepare_session(parsed, variations, inputs))
    if not render_lock.acquire(blocking=False):
        abort(429, "A session is already rendering. Wait for it to finish before generating again.")
    try:
        return jsonify(render_session(parsed, variations, inputs))
    finally:
        render_lock.release()


@app.get("/api/melody-templates")
def melody_templates():
    return jsonify(templates=load_templates())


@app.post("/api/melody-templates")
def store_melody_template():
    try:
        row = save_template(request.get_json())
    except ValueError as exc:
        abort(400, str(exc))
    return jsonify(row), 201


@app.post("/api/sessions/<session_id>/apply-template")
def apply_melody_template(session_id: str):
    if not re.fullmatch(r"session_[0-9a-f]{32}", session_id):
        abort(404)
    path = ROOT / "output" / session_id / "manifest.json"
    if not path.is_file():
        abort(404, "Source session not found.")
    data = request.get_json()
    if not isinstance(data, dict) or not isinstance(data.get("template_id"), str):
        abort(400, "Choose a saved melody template.")
    template = next((row for row in load_templates() if row["id"] == data["template_id"]), None)
    if template is None:
        abort(404, "Melody template not found. Reload the library.")
    with session_lock:
        manifest = json.loads(path.read_text(encoding="utf-8"))
        try:
            inputs = manifest["input"]
            parsed = parse_inputs(inputs["lyrics"], inputs["chords"])
            variation = generate_variations(parsed, inputs["bpm"], inputs["vocal_octave"], [template])[0]
        except ValueError as exc:
            abort(400, str(exc))
        variation["id"] += "_" + uuid.uuid4().hex
        row = append_prepared_variation(path.parent, manifest, variation)
    return jsonify(row)


@app.post("/api/sessions/<session_id>/render-custom")
def render_custom(session_id: str):
    if not re.fullmatch(r"session_[0-9a-f]{32}", session_id):
        abort(404)
    path = ROOT / "output" / session_id / "manifest.json"
    if not path.is_file():
        abort(404, "Source session not found.")
    data = request.get_json()
    if (not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] != 1 or
            data.get("session_id") != session_id):
        abort(400, "Provide a version 1 Custom draft for this session.")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    source = next((v for v in manifest["variations"] if v["id"] == data.get("source_id")), None)
    if source is None:
        abort(400, "Source idea not found in this session.")
    engine = data.get("engine", "piper_tts")
    if not isinstance(engine, str) or engine not in dict(ENGINES):
        abort(400, "Unknown vocal engine.")
    try:
        inputs = {**manifest["input"], "engine": engine,
                  "source_session": session_id, "source_id": source["id"]}
        parsed = parse_inputs(inputs["lyrics"], inputs["chords"])
        index = data.get("line_index")
        if "line_index" in data and (type(index) is not int or not 0 <= index < len(source["lines"])):
            raise ValueError("line_index must identify a line in this session.")
        variation, warnings = build_custom_variation(
            {**source, "tonality": source.get("tonality", parsed["tonality"])},
            data.get("syllables"), inputs["vocal_octave"], line_index=index)
        if "line_index" in data:
            line = variation["lines"][index]
            end = line["end_eighth"]
            melody = variation["melody"]
            notes = [s for s in melody["syllables"] if s["line_index"] == index]
            start = min(line["start_eighth"], notes[0]["start_eighth"])
            if any(s["start_eighth"] < line["start_eighth"] - 8 or s["start_eighth"] + s["eighths"] > end for s in notes):
                raise ValueError("Edited notes must fit within the selected line.")
            melody["syllables"] = [{**s, "start_eighth": s["start_eighth"] - start} for s in notes]
            melody["chords"] = [
                {**c, "start_eighth": max(start, c["start_eighth"]) - start,
                 "eighths": min(end, c["start_eighth"] + c["eighths"]) - max(start, c["start_eighth"])}
                for c in melody["chords"]
                if c["start_eighth"] < end and c["start_eighth"] + c["eighths"] > start
            ]
            if melody["chords"] and melody["chords"][0]["start_eighth"] > 0:
                melody["chords"][0]["eighths"] += melody["chords"][0]["start_eighth"]
                melody["chords"][0]["start_eighth"] = 0
            pickup = line["start_eighth"] - start
            melody["pickup_eighths"] = pickup
            melody["accompaniment"]["lead_in_eighths"] = 8 - pickup if pickup else 8
            melody["lyric_line"] = line["lyrics"]
            melody["title"] = variation["name"] = f"Line {index + 1} vocals"
            variation["lines"] = [{**line, "start_eighth": pickup, "end_eighth": end - start}]
            inputs["line_index"] = index
            inputs["chords"] = line["chords"]
        variation["melody"]["harmonies"] = build_harmonies(
            variation["melody"]["syllables"], data.get("harmonies", []))
        inputs["lyrics"] = variation["melody"]["lyric_line"]
        parsed["warnings"] = list(dict.fromkeys(parsed["warnings"] + warnings))
    except ValueError as exc:
        abort(400, str(exc))
    if not render_lock.acquire(blocking=False):
        abort(429, "A session is already rendering. Wait for it to finish before rendering again.")
    try:
        return jsonify(render_session(parsed, [variation], inputs))
    finally:
        render_lock.release()


@app.get("/api/diffsinger")
def diffsinger_profiles():
    from engines.engine_diffsinger import DEFAULTS, profiles

    return jsonify(profiles=profiles(), defaults=DEFAULTS,
                   downloads_url="https://lottev.moe/category/vocal-synth/diffsinger/")


@app.post("/api/diffsinger/profiles")
def load_diffsinger_profile():
    from engines.engine_diffsinger import register_profile

    data = request.get_json()
    if not isinstance(data, dict):
        abort(400, "Provide a local voicebank folder.")
    try:
        with profile_lock:
            row = register_profile(data.get("path"))
    except (ValueError, OSError) as exc:
        abort(400, str(exc))
    return jsonify(row), 201


@app.post("/api/sessions/<session_id>/render-diffsinger")
def render_diffsinger(session_id: str):
    from engines.engine_diffsinger import resolve_profile, validate_options

    if not re.fullmatch(r"session_[0-9a-f]{32}", session_id):
        abort(404)
    path = ROOT / "output" / session_id / "manifest.json"
    if not path.is_file():
        abort(404, "Source session not found.")
    data = request.get_json()
    if (not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] != 1
            or data.get("session_id") != session_id):
        abort(400, "Provide a version 1 render snapshot for this session.")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    try:
        profile = resolve_profile(data.get("profile_id"))
        settings = validate_options(data.get("settings", {}), profile)
        variation, warnings = build_song_render(manifest, data.get("lines"), data.get("line_index"))
    except (ValueError, OSError) as exc:
        abort(400, str(exc))
    inputs = {**manifest["input"], "engine": "diffsinger", "source_session": session_id,
              "profile_id": profile["id"], "voicebank": profile["name"],
              "voicebank_notice": profile["notice"], "settings": settings,
              "lyrics": variation["melody"]["lyric_line"], "edited_lines": data["lines"]}
    if data.get("line_index") is not None:
        inputs["line_index"] = data["line_index"]
    parsed = {"tonality": variation["melody"]["tonality"],
              "warnings": list(dict.fromkeys(manifest.get("warnings", []) + warnings + [profile["notice"]]))}
    if not render_lock.acquire(blocking=False):
        abort(429, "A session is already rendering. Wait for it to finish before rendering again.")
    try:
        return jsonify(render_session(parsed, [variation], inputs))
    finally:
        render_lock.release()


@app.post("/api/sessions/<session_id>/export-openutau")
def export_openutau(session_id: str):
    if not re.fullmatch(r"session_[0-9a-f]{32}", session_id):
        abort(404)
    path = ROOT / "output" / session_id / "manifest.json"
    if not path.is_file():
        abort(404, "Source session not found.")
    data = request.get_json()
    if (not isinstance(data, dict) or type(data.get("version")) is not int or data["version"] != 1
            or data.get("session_id") != session_id):
        abort(400, "Provide a version 1 score snapshot for this session.")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    try:
        variation, warnings = build_song_render(manifest, data.get("lines"), data.get("line_index"))
        content = export_ustx(variation["melody"])
    except ValueError as exc:
        abort(400, str(exc))
    scope = "song" if data.get("line_index") is None else f"line_{data['line_index'] + 1}"
    return jsonify(filename=f"{session_id}_{scope}.ustx", content=content, warnings=warnings)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--port", type=int, default=8766)
    args = cli.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    app.run(host="127.0.0.1", port=args.port, debug=False, use_reloader=False, threaded=True)
