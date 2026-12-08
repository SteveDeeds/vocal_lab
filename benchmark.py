"""Benchmark Piper CPU vocal synthesis on the reference sung lyric line.

    python benchmark.py                       # Piper in a fresh subprocess
    python benchmark.py --repeats 3
    python benchmark.py --in-process          # no subprocesses (shares imports -> warmer load times)

Per engine: model load time (module import + model/session init) and render time (inference + any
pitch/time processing) are measured separately with time.perf_counter(). Output .wav files are
resampled to 44.1 kHz, loudness-normalized to -16 LUFS and written to ./output/; results go to results.json.
"""
from __future__ import annotations

import argparse
import datetime as dt
import importlib
import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUTPUT_DIR = ROOT / "output"
RESULTS_PATH = ROOT / "results.json"
DRY_PREROLL_S = 0.15  # every dry file has its first note onset at this time

ENGINES = [
    ("piper_tts", "engines.engine_phonon_tts"),
]


def _fmt_exc(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"


def run_engine(key: str, module_name: str, repeats: int = 1) -> dict:
    """Load + render one engine with isolated try/except per stage. Never raises."""
    result: dict = {"key": key, "module": module_name, "status": "error", "error": None, "traceback": None,
                    "load_time_s": None, "render_time_s": None, "total_time_s": None, "render_times_s": [],
                    "postprocess_time_s": None, "audio_duration_s": None, "realtime_factor": None,
                    "native_sample_rate": None, "files": {}, "notes": [], "loudness": {}}
    stage = "import/load"
    try:
        t0 = time.perf_counter()
        module = importlib.import_module(module_name)
        engine = module.create()
        result.update(name=engine.name, description=engine.description)
        engine.load()
        result["load_time_s"] = time.perf_counter() - t0

        stage = "render"
        from engines.common import load_melody

        melody = load_melody()
        render = None
        for _ in range(max(1, repeats)):
            t1 = time.perf_counter()
            render = engine.render(melody)
            result["render_times_s"].append(time.perf_counter() - t1)
        result["render_time_s"] = result["render_times_s"][0]
        if repeats > 1:
            result["render_time_warm_median_s"] = statistics.median(result["render_times_s"][1:])
        result["total_time_s"] = result["load_time_s"] + result["render_time_s"]

        stage = "postprocess"
        t2 = time.perf_counter()
        import numpy as np
        import soundfile as sf

        from audio_utils import TARGET_LUFS, TARGET_SR, normalize_lufs, resample
        from synth_backing import mix_with_backing, render_backing

        audio = np.asarray(render.audio, dtype=np.float32).squeeze()
        if audio.ndim != 1 or audio.size == 0 or not np.isfinite(audio).all():
            raise ValueError(f"Engine returned invalid audio (shape={audio.shape})")
        result["native_sample_rate"] = render.sample_rate
        audio = resample(audio, render.sample_rate, TARGET_SR)
        audio, loud_dry = normalize_lufs(audio, TARGET_SR, TARGET_LUFS)

        # Dry: align so the first note onset is at DRY_PREROLL_S.
        shift = int(round((render.onset_offset_s - DRY_PREROLL_S) * TARGET_SR))
        dry = audio[shift:] if shift >= 0 else np.concatenate([np.zeros(-shift, np.float32), audio])
        mix, loud_mix = mix_with_backing(audio, render.onset_offset_s, render_backing(melody), melody)

        OUTPUT_DIR.mkdir(exist_ok=True)
        dry_path, mix_path = OUTPUT_DIR / f"{key}_dry.wav", OUTPUT_DIR / f"{key}_mix.wav"
        sf.write(str(dry_path), dry, TARGET_SR, subtype="PCM_16")
        sf.write(str(mix_path), mix, TARGET_SR, subtype="PCM_16")
        result["files"] = {"dry": f"output/{dry_path.name}", "mix": f"output/{mix_path.name}",
                           **render.extra_files}
        result["loudness"] = {"dry": loud_dry, "mix": loud_mix}
        result["audio_duration_s"] = len(dry) / TARGET_SR
        result["realtime_factor"] = result["render_time_s"] / result["audio_duration_s"]
        result["postprocess_time_s"] = time.perf_counter() - t2
        result["notes"] = render.notes
        result["status"] = render.status
        result["error"] = render.error
    except BaseException as exc:  # noqa: BLE001 - isolate every engine failure
        result["error"] = f"[{stage}] {_fmt_exc(exc)}"
        result["traceback"] = traceback.format_exc()
        if isinstance(exc, KeyboardInterrupt):
            raise
    return result


def run_engine_subprocess(key: str, module_name: str, repeats: int, timeout_s: int) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        out_file = Path(tmp) / "result.json"
        cmd = [sys.executable, str(Path(__file__).resolve()), "--worker", key, "--result-file", str(out_file),
               "--repeats", str(repeats)]
        env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        try:
            proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=timeout_s, env=env,
                                  encoding="utf-8", errors="replace")
        except subprocess.TimeoutExpired:
            return {"key": key, "module": module_name, "status": "error",
                    "error": f"Timed out after {timeout_s}s", "files": {}}
        if out_file.exists():
            res = json.loads(out_file.read_text(encoding="utf-8"))
            if proc.stderr.strip():
                res["stderr_tail"] = proc.stderr.strip()[-2000:]
            return res
        return {"key": key, "module": module_name, "status": "error", "files": {},
                "error": f"Worker exited with code {proc.returncode} without a result",
                "traceback": (proc.stderr or proc.stdout)[-4000:]}


def machine_info() -> dict:
    info = {"platform": platform.platform(), "python": sys.version.split()[0], "processor": platform.processor(),
            "logical_cpus": os.cpu_count()}
    try:
        import onnxruntime

        info["onnxruntime"] = onnxruntime.__version__
    except Exception:
        pass
    if sys.platform == "win32":
        try:
            cpu = subprocess.run(["powershell", "-NoProfile", "-Command",
                                  "(Get-CimInstance Win32_Processor).Name"], capture_output=True, text=True,
                                 timeout=20).stdout.strip()
            if cpu:
                info["processor"] = cpu
        except Exception:
            pass
    return info


def _f(v, width=8) -> str:
    return f"{v:{width}.2f}" if isinstance(v, (int, float)) else f"{'-':>{width}}"


def print_table(results: list[dict]) -> None:
    header = f"{'Engine':<14} {'Load s':>8} {'Render s':>9} {'Total s':>8} {'RTF':>6}  Status"
    print("\n" + header + "\n" + "-" * len(header))
    for r in results:
        status = r.get("status", "error")
        print(f"{r['key']:<14} {_f(r.get('load_time_s'))} {_f(r.get('render_time_s'), 9)} "
              f"{_f(r.get('total_time_s'))} {_f(r.get('realtime_factor'), 6)}  {status}")
        if r.get("error"):
            print(f"{'':<14}   ! {r['error'][:160]}")
    print("RTF = render time / audio duration (lower is faster; < 1 is faster than real time).")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--engines", nargs="*", choices=[k for k, _ in ENGINES], help="subset of engines to run")
    ap.add_argument("--repeats", type=int, default=1, help="render repetitions (first = cold, rest = warm)")
    ap.add_argument("--in-process", action="store_true", help="run engines in this process (no isolation)")
    ap.add_argument("--timeout", type=int, default=1200, help="per-engine timeout in seconds (subprocess mode)")
    ap.add_argument("--worker", help=argparse.SUPPRESS)
    ap.add_argument("--result-file", help=argparse.SUPPRESS)
    args = ap.parse_args()
    modules = dict(ENGINES)

    if args.worker:
        res = run_engine(args.worker, modules[args.worker], args.repeats)
        Path(args.result_file).write_text(json.dumps(res, indent=2), encoding="utf-8")
        return 0

    OUTPUT_DIR.mkdir(exist_ok=True)
    selected = [(k, m) for k, m in ENGINES if not args.engines or k in args.engines]

    try:
        from synth_backing import write_backing

        backing = f"output/{write_backing().name}"
    except Exception as exc:
        backing = None
        print(f"Backing track failed: {_fmt_exc(exc)}")

    results = []
    for key, module_name in selected:
        print(f"\n=== {key} ({module_name}) ...", flush=True)
        res = (run_engine(key, module_name, args.repeats) if args.in_process
               else run_engine_subprocess(key, module_name, args.repeats, args.timeout))
        results.append(res)
        print(f"    status={res.get('status')} load={_f(res.get('load_time_s'), 0)}s "
              f"render={_f(res.get('render_time_s'), 0)}s" + (f"  error: {res['error']}" if res.get("error") else ""),
              flush=True)

    from engines.common import load_melody

    melody = load_melody()
    payload = {
        "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "mode": "in-process" if args.in_process else "subprocess-per-engine",
        "repeats": args.repeats,
        "machine": machine_info(),
        "melody": {"lyric_line": melody["lyric_line"], "tempo_bpm": melody["tempo_bpm"],
                   "syllables": [{k: s[k] for k in ("text", "note", "midi", "eighths", "chord")}
                                 for s in melody["syllables"]]},
        "backing": backing,
        "loudness_target_lufs": -16.0,
        "engines": results,
    }
    RESULTS_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print_table(results)
    print(f"\nWrote {RESULTS_PATH.name} and audio to {OUTPUT_DIR.name}/. "
          "View with:  python -m http.server 8000  ->  http://localhost:8000/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
