"""Local OpenUtau-format DiffSinger ONNX voicebanks; no speech-engine fallback."""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path

import numpy as np

from engines.common import MODELS_DIR, RenderResult, VocalEngine
from parser import VOWELS

VOICE_DIR = MODELS_DIR / "diffsinger"
PROFILE_PATH = VOICE_DIR / "profiles.json"
DEFAULTS = {
    "steps": 30, "pitch_steps": 20, "pitch_mode": "predicted",
    "expression": 1.0, "timbre": 0.0, "velocity": 1.0,
    "vibrato_depth": 20.0, "vibrato_rate": 5.5,
}
VARIANCES = ("energy", "breathiness", "voicing", "tension")
ARPABET = VOWELS | set("B CH D DH F G HH JH K L M N NG P R S SH T TH V W Y Z ZH".split())


def _yaml(path: Path) -> dict:
    import yaml

    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8-sig"))
    except yaml.YAMLError as exc:
        raise ValueError(f"Invalid YAML in {path.name}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{path.name} must contain a YAML mapping.")
    return data


def _asset(root: Path, base: Path, name: str) -> Path:
    if not isinstance(name, str) or not name:
        raise ValueError(f"Missing model/asset path in {base}.")
    path = (base / name).resolve()
    root = root.resolve()
    core = root.parent / "0_CORE"
    # Packaged singers may share weights in 0_CORE, but not arbitrary sibling folders.
    inside_core = core.is_dir() and core.resolve() == core and path.is_relative_to(core)
    if not (path.is_relative_to(root) or inside_core) or not path.is_file():
        raise ValueError(f"Missing asset or path outside voicebank: {name}")
    return path


def _phones(root: Path, base: Path, config: dict) -> dict[str, int]:
    path = _asset(root, base, config.get("phonemes"))
    if path.suffix == ".json":
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if isinstance(data, list):
            data = {phone: i for i, phone in enumerate(data)}
    else:
        data = {phone: i for i, phone in enumerate(path.read_text(encoding="utf-8-sig").splitlines())}
    if not isinstance(data, dict) or not data or any(
        not isinstance(k, str) or type(v) is not int or v < 0 for k, v in data.items()
    ):
        raise ValueError("Invalid DiffSinger phoneme vocabulary.")
    return data


def _english_replacements(root: Path) -> dict[str, str]:
    for path in (root / "dsdict-en.yaml", root / "dsdur" / "dsdict-en.yaml"):
        if not path.is_file():
            continue
        replacements = _yaml(path).get("replacements", [])
        if not isinstance(replacements, list) or any(
            not isinstance(item, dict) or
            any(not isinstance(item.get(key), str) or not item[key] or
                len(item[key].split()) != 1 for key in ("from", "to"))
            for item in replacements
        ):
            raise ValueError("English dictionary replacements must map single phoneme symbols.")
        return {item["from"]: item["to"] for item in replacements}
    return {}


def _tokens(phones: list[str], vocabulary: dict[str, int]) -> np.ndarray:
    return np.array([[vocabulary[p] for p in phones]], dtype=np.int64)


def _languages(root: Path, base: Path, config: dict, phones: dict[str, int]) -> dict[str, int]:
    if not config.get("use_lang_id"):
        return {}
    path = _asset(root, base, config.get("languages"))
    languages = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(languages, dict) or not languages or any(
        not isinstance(k, str) or not k or type(v) is not int or v < 0
        for k, v in languages.items()
    ):
        raise ValueError("Invalid DiffSinger language-ID vocabulary.")
    missing = {p.split("/", 1)[0] for p in phones if "/" in p} - languages.keys()
    if missing:
        raise ValueError("Missing language IDs for phoneme prefixes: " + ", ".join(sorted(missing)))
    return languages


def _language_inputs(phones: list[str], languages: dict[str, int]) -> dict:
    if not languages:
        return {}
    return {"languages": np.array([
        [languages[p.split("/", 1)[0]] if "/" in p else 0 for p in phones]
    ], dtype=np.int64)}


def _profile_paths(folder: Path) -> list[Path]:
    if (folder / "dsconfig.yaml").is_file():
        return [folder]
    return [p.parent for p in folder.glob("*/character.yaml")
            if (p.parent / "dsconfig.yaml").is_file()]


def _profile_id(path: Path) -> str:
    return hashlib.sha256(os.path.normcase(str(path.resolve())).encode()).hexdigest()[:16]


def read_profile(path: Path) -> dict:
    path = path.resolve()
    candidates = _profile_paths(path)
    if len(candidates) != 1:
        raise ValueError("Choose one voicebank folder containing dsconfig.yaml, or a package with one singer.")
    path = candidates[0].resolve()
    config = _yaml(path / "dsconfig.yaml")
    _asset(path, path, config.get("acoustic"))
    phones = _phones(path, path, config)
    _languages(path, path, config, phones)
    if "SP" not in phones or not all(p in phones or f"en/{p}" in phones for p in ("aa", "iy", "s")):
        raise ValueError("This tab requires an English ARPABET-compatible DiffSinger voicebank.")
    replacements = _english_replacements(path)
    if any(phone not in phones and f"en/{phone}" not in phones for phone in replacements.values()):
        raise ValueError("English dictionary replacements reference unsupported phonemes.")
    english_phones = {"SP"} | {
        p for p in phones if p.startswith("en/") or p.upper() in ARPABET
    } | {p if p in phones else f"en/{p}" for p in replacements.values()}
    required_variances = [name for name in VARIANCES if config.get(f"use_{name}_embed")]
    if required_variances and not (path / "dsvariance" / "dsconfig.yaml").is_file():
        raise ValueError("This voicebank requires a dsvariance predictor for: "
                         + ", ".join(required_variances))
    vocoder = _yaml(path / "dsvocoder" / "vocoder.yaml")
    _asset(path, path / "dsvocoder", vocoder.get("model"))
    for key in ("sample_rate", "hop_size", "num_mel_bins"):
        value = vocoder.get(key)
        if type(value) is not int or value <= 0 or value > 192000:
            raise ValueError(f"Invalid vocoder {key}.")
        if key in config and config[key] != value:
            raise ValueError(f"Acoustic/vocoder {key} mismatch.")
    for key in ("mel_base", "mel_scale", "mel_fmin", "mel_fmax"):
        if key in config and key in vocoder and str(config[key]) != str(vocoder[key]):
            raise ValueError(f"Acoustic/vocoder {key} mismatch.")
    character = _yaml(path / "character.yaml") if (path / "character.yaml").is_file() else {}
    character_name = character.get("name", path.name)
    if not isinstance(character_name, str) or not character_name.strip():
        raise ValueError("Invalid voicebank character name.")
    colors = {s.get("suffix"): s.get("color") for s in character.get("subbanks", [])}
    speakers = config.get("speakers") or []
    if not isinstance(speakers, list) or not all(isinstance(s, str) for s in speakers):
        raise ValueError("Invalid speaker list.")
    modes = []
    for speaker in speakers:
        embedding = _asset(path, path, speaker + ".emb")
        if embedding.stat().st_size != 1024:
            raise ValueError("Only 256-dimensional float32 speaker embeddings are supported.")
        modes.append({"id": speaker, "name": colors.get(speaker) or Path(speaker).name})
    if not modes:
        modes = [{"id": "", "name": "Default voice"}]
    has_pitch = (path / "dspitch" / "dsconfig.yaml").is_file()
    has_duration = (path / "dsdur" / "dsconfig.yaml").is_file()
    predictors = [("dspitch", "pitch"), ("dsdur", "dur")]
    if required_variances:
        predictors.append(("dsvariance", "variance"))
    for folder, model in predictors:
        if (path / folder / "dsconfig.yaml").is_file():
            sub = _yaml(path / folder / "dsconfig.yaml")
            for key in ("linguistic", model):
                _asset(path, path / folder, sub.get(key))
            sub_phones = _phones(path, path / folder, sub)
            if not english_phones <= sub_phones.keys():
                raise ValueError(f"{folder} is missing voicebank phonemes.")
            _languages(path, path / folder, sub, sub_phones)
            if model == "variance" and any(not sub.get(f"predict_{name}") for name in required_variances):
                raise ValueError("The variance predictor does not predict every required acoustic control.")
            if sub.get("speakers") and len(sub["speakers"]) != len(speakers):
                raise ValueError(f"Unsupported speaker layout in {folder}.")
            if sub.get("sample_rate", vocoder["sample_rate"]) != vocoder["sample_rate"] or sub.get(
                "hop_size", vocoder["hop_size"]
            ) != vocoder["hop_size"]:
                raise ValueError(f"{folder} timing does not match the vocoder.")
    limits = config.get("augmentation_args", {})
    timbre = limits.get("random_pitch_shifting", {}).get("range", [-5, 5])
    velocity = limits.get("random_time_stretching", {}).get("range", [0.5, 2])
    for name, bounds in (("timbre", timbre), ("velocity", velocity)):
        if (not isinstance(bounds, list) or len(bounds) != 2 or
                any(type(v) not in (int, float) or not math.isfinite(v) for v in bounds) or
                bounds[0] >= bounds[1]):
            raise ValueError(f"Invalid {name} training range.")
    readme = path / "readme.txt"
    if not readme.is_file():
        readme = path / "TOS.txt"
    if not readme.is_file():
        readme = path / "extra" / "LICENSE.md"
    notice = ("Voicebank and vocoder have separate licences. Read the included terms before publishing. "
              "Only load models from creators you trust.")
    vocoder_licenses = (path / "__license" / "LICENSE_vocoder.txt", path / "dsvocoder" / "NOTICE.txt")
    if any(p.is_file() and "NonCommercial" in p.read_text(encoding="utf-8-sig") for p in vocoder_licenses):
        notice += " The bundled vocoder is labelled NonCommercial; do not assume commercial clearance."
    return {
        "id": _profile_id(path), "name": character_name, "path": str(path), "available": True,
        "modes": modes, "pitch": has_pitch, "duration": has_duration, "variance": bool(required_variances),
        "expression": has_pitch and bool(_yaml(path / "dspitch" / "dsconfig.yaml").get("use_expr")),
        "timbre": bool(config.get("use_key_shift_embed")), "velocity": bool(config.get("use_speed_embed")),
        "velocity_range": [max(0.5, velocity[0]), min(2, velocity[1])],
        "timbre_range": timbre, "sample_rate": vocoder["sample_rate"],
        "notice": notice, "readme": readme.read_text(encoding="utf-8-sig")[:12000] if readme.is_file() else "",
    }


def profiles() -> list[dict]:
    paths = []
    if VOICE_DIR.is_dir():
        for folder in VOICE_DIR.iterdir():
            if folder.is_dir():
                paths.extend(_profile_paths(folder))
    if PROFILE_PATH.is_file():
        saved = json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
        if not isinstance(saved, list) or not all(isinstance(p, str) for p in saved):
            raise ValueError("Invalid saved DiffSinger profile registry.")
        paths.extend(Path(p) for p in saved)
    rows = []
    seen = set()
    for path in paths:
        key = _profile_id(path)
        if key in seen:
            continue
        seen.add(key)
        try:
            rows.append(read_profile(path))
        except (ValueError, OSError) as exc:
            rows.append({"id": key, "name": path.name, "path": str(path),
                         "available": False, "error": str(exc)})
    return rows


def register_profile(folder: str) -> dict:
    if not isinstance(folder, str) or not folder.strip() or len(folder) > 1024:
        raise ValueError("Enter the full path of an extracted DiffSinger voicebank folder.")
    path = Path(folder.strip()).expanduser()
    if not path.is_absolute():
        raise ValueError("Use an absolute local voicebank folder path.")
    row = read_profile(path)
    saved = [p["path"] for p in profiles() if p["id"] != row["id"]]
    saved.append(row["path"])
    VOICE_DIR.mkdir(parents=True, exist_ok=True)
    temporary = PROFILE_PATH.with_suffix(".tmp")
    temporary.write_text(json.dumps(saved, indent=2), encoding="utf-8")
    temporary.replace(PROFILE_PATH)
    return row


def resolve_profile(profile_id: str) -> dict:
    row = next((p for p in profiles() if p["id"] == profile_id), None)
    if row is None:
        raise ValueError("Load a DiffSinger voicebank before rendering.")
    if not row["available"]:
        raise ValueError(row["error"])
    return row


def validate_options(data: dict, profile: dict) -> dict:
    if not isinstance(data, dict) or set(data) - (set(DEFAULTS) | {"mode"}):
        raise ValueError("Unknown DiffSinger render settings.")
    settings = {**DEFAULTS, "mode": profile["modes"][0]["id"], **data}
    if settings["mode"] not in [m["id"] for m in profile["modes"]]:
        raise ValueError("Choose a vocal mode belonging to the selected voicebank.")
    for name, low, high in (
        ("steps", 5, 100), ("pitch_steps", 5, 100), ("expression", 0, 1),
        ("timbre", -1, 1), ("velocity", *profile["velocity_range"]),
        ("vibrato_depth", 0, 80), ("vibrato_rate", 3, 9),
    ):
        v = settings[name]
        if type(v) not in (int, float) or not math.isfinite(v) or not low <= v <= high:
            raise ValueError(f"{name} must be a finite number between {low} and {high}.")
        if name in ("steps", "pitch_steps") and type(v) is not int:
            raise ValueError(f"{name} must be an integer.")
    if settings["pitch_mode"] not in ("predicted", "score"):
        raise ValueError("Pitch mode must be predicted or score.")
    if settings["pitch_mode"] == "predicted" and not profile["pitch"]:
        raise ValueError("This voicebank has no pitch predictor. Choose score pitch.")
    for flag, name, default in (("timbre", "timbre", 0), ("velocity", "velocity", 1),
                                ("expression", "expression", 1)):
        if not profile[flag] and settings[name] != default:
            raise ValueError(f"This voicebank does not support {name}.")
    return settings


def _session(path: Path):
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = min(4, os.cpu_count() or 1)
    options.inter_op_num_threads = 1
    return ort.InferenceSession(str(path), sess_options=options, providers=["CPUExecutionProvider"])


def _run(session, values: dict) -> list:
    feeds = {}
    dtypes = {"tensor(float)": np.float32, "tensor(int64)": np.int64, "tensor(bool)": np.bool_}
    for spec in session.get_inputs():
        if spec.name not in values or spec.type not in dtypes:
            raise ValueError(f"Unsupported DiffSinger model input: {spec.name} ({spec.type}).")
        value = np.asarray(values[spec.name], dtype=dtypes[spec.type])
        if not spec.shape:
            value = value.reshape(())
        feeds[spec.name] = value
    return session.run(None, feeds)


def _sampling(config: dict, steps: int, session) -> dict:
    names = {s.name: s for s in session.get_inputs()}
    if "steps" in names:
        values = {"steps": steps}
        if "depth" in names:
            values["depth"] = config.get("max_depth", 1.0)
        return values
    depth = config.get("max_depth", 1000)
    if type(depth) not in (int, float) or not math.isfinite(depth) or depth <= 0:
        raise ValueError("Invalid diffusion depth.")
    depth = round(depth * 1000) if depth <= 1 else round(depth)
    speedup = max(1, depth // steps)
    while depth % speedup:
        speedup -= 1
    return {"speedup": speedup, "depth": depth}


def _allocate(weights: np.ndarray, length: int) -> np.ndarray:
    if length < len(weights):
        raise ValueError("A syllable is too short for its phonemes at this tempo.")
    if not np.isfinite(weights).all() or np.any(weights < 0) or not np.any(weights > 0):
        raise ValueError("Duration predictor returned invalid phoneme lengths.")
    raw = weights / weights.sum() * (length - len(weights))
    result = np.floor(raw).astype(np.int64) + 1
    remaining = length - int(result.sum())
    result[np.argsort(-(raw - np.floor(raw)))[:remaining]] += 1
    return result


class DiffSingerEngine(VocalEngine):
    key = "diffsinger"
    name = "DiffSinger (ONNX CPU)"

    def __init__(self, profile: dict, settings: dict):
        self.profile = profile
        self.settings = validate_options(settings, profile)
        self.root = Path(profile["path"])

    def load(self) -> None:
        self.config = _yaml(self.root / "dsconfig.yaml")
        self.vocoder_config = _yaml(self.root / "dsvocoder" / "vocoder.yaml")
        self.phones = _phones(self.root, self.root, self.config)
        self.languages = _languages(self.root, self.root, self.config, self.phones)
        self.replacements = _english_replacements(self.root)
        self.sr = self.vocoder_config["sample_rate"]
        self.hop = self.vocoder_config["hop_size"]
        self.acoustic = _session(_asset(self.root, self.root, self.config["acoustic"]))
        self.vocoder = _session(_asset(self.root, self.root / "dsvocoder", self.vocoder_config["model"]))
        self.predictors = {}
        for folder, key, flag in (("dsdur", "dur", "duration"), ("dspitch", "pitch", "pitch"),
                                  ("dsvariance", "variance", "variance")):
            if not self.profile.get(flag):
                continue
            config = _yaml(self.root / folder / "dsconfig.yaml")
            phones = _phones(self.root, self.root / folder, config)
            self.predictors[key] = (config,
                _session(_asset(self.root, self.root / folder, config["linguistic"])),
                _session(_asset(self.root, self.root / folder, config[key])),
                phones, _languages(self.root, self.root / folder, config, phones))
        self.embedding = None
        if self.settings["mode"]:
            self.embedding = np.fromfile(
                _asset(self.root, self.root, self.settings["mode"] + ".emb"), dtype="<f4")
            if self.embedding.size != 256 or not np.isfinite(self.embedding).all():
                raise ValueError("Invalid speaker embedding.")

    def _speaker(self, config: dict, base: Path, count: int) -> dict:
        speakers = config.get("speakers")
        if not speakers:
            return {}
        index = [m["id"] for m in self.profile["modes"]].index(self.settings["mode"])
        matches = [i for i, speaker in enumerate(speakers)
                   if Path(speaker).name == Path(self.settings["mode"]).name]
        if len(matches) == 1:
            index = matches[0]
        embedding = np.fromfile(_asset(self.root, base, speakers[index] + ".emb"), dtype="<f4")
        if embedding.size != 256 or not np.isfinite(embedding).all():
            raise ValueError("Invalid predictor speaker embedding.")
        return {"spk_embed": np.tile(embedding, (1, count, 1))}

    def render(self, melody: dict) -> RenderResult:
        dt = self.hop / self.sr
        head, tail = 12, 20
        groups = [(["SP"], head, 60, True)]
        cursor = 0
        for note in melody["syllables"]:
            start = round(note["start_eighth"] * melody["eighth_note_s"] / dt)
            end = round((note["start_eighth"] + note["eighths"]) * melody["eighth_note_s"] / dt)
            if start > cursor:
                groups.append((["SP"], start - cursor, note["midi"], True))
            phones = []
            for phone in note["arpabet"]:
                key = self.replacements.get(phone.lower(), phone.lower())
                if key not in self.phones:
                    key = "en/" + key
                if key not in self.phones:
                    raise ValueError(f"Voicebank does not support phoneme {phone!r} in {note['word']!r}.")
                phones.append(key)
            if not phones:
                raise ValueError(f"No pronunciation for {note['word']!r}.")
            groups.append((phones, end - start, note["midi"], False))
            cursor = end
        groups.append((["SP"], tail, groups[-1][2], True))
        phone_sequence = [p for g in groups for p in g[0]]
        tokens = _tokens(phone_sequence, self.phones)
        divisions = np.array([[len(g[0]) for g in groups]], dtype=np.int64)
        lengths = np.array([[g[1] for g in groups]], dtype=np.int64)
        frames = int(lengths.sum())
        ph_midi = np.array([[g[2] for g in groups for _ in g[0]]], dtype=np.int64)
        weights = np.array([4.0 if p.split("/")[-1].upper() in VOWELS else 1.0
                            for g in groups for p in g[0]])
        if "dur" in self.predictors:
            config, linguistic, model, vocabulary, languages = self.predictors["dur"]
            encoded = _run(linguistic, {"tokens": _tokens(phone_sequence, vocabulary),
                                      "word_div": divisions, "word_dur": lengths,
                                      **_language_inputs(phone_sequence, languages)})
            weights = _run(model, {"encoder_out": encoded[0], "x_masks": encoded[1], "ph_midi": ph_midi,
                                  **self._speaker(config, self.root / "dsdur", tokens.size)})[0].reshape(-1)
        durations = []
        offset = 0
        for phones, length, _, rest in groups:
            group_weights = weights[offset:offset + len(phones)]
            durations.extend([length] if rest else _allocate(np.maximum(group_weights, 0), length).tolist())
            offset += len(phones)
        durations = np.array([durations], dtype=np.int64)
        midi = np.repeat([g[2] for g in groups], lengths[0]).astype(np.float32)
        rests = np.repeat([g[3] for g in groups], lengths[0])
        if self.settings["pitch_mode"] == "predicted":
            config, linguistic, model, vocabulary, languages = self.predictors["pitch"]
            encoded = _run(linguistic, {"tokens": _tokens(phone_sequence, vocabulary), "ph_dur": durations,
                                      "word_div": divisions, "word_dur": lengths,
                                      **_language_inputs(phone_sequence, languages)})
            midi = _run(model, {
                "encoder_out": encoded[0], "x_masks": encoded[1], "ph_dur": durations,
                "note_midi": np.array([[g[2] for g in groups]], dtype=np.float32),
                "note_rest": np.array([[g[3] for g in groups]]), "note_dur": lengths,
                "pitch": np.full((1, frames), 60), "retake": np.ones((1, frames), dtype=bool),
                "expr": np.full((1, frames), self.settings["expression"]),
                **self._speaker(config, self.root / "dspitch", frames),
                **_sampling(config, self.settings["pitch_steps"], model),
            })[0].reshape(-1)
        else:
            offset = 0
            for _, length, _, rest in groups:
                t = np.arange(length) * dt
                if not rest:
                    midi[offset:offset + length] += (
                        self.settings["vibrato_depth"] / 100 *
                        np.clip((t - 0.2) / 0.15, 0, 1) *
                        np.sin(2 * np.pi * self.settings["vibrato_rate"] * t))
                offset += length
        if len(midi) != frames or not np.isfinite(midi).all():
            raise ValueError("Pitch predictor returned invalid pitch data.")
        variance_values = {}
        if "variance" in self.predictors:
            config, linguistic, model, vocabulary, languages = self.predictors["variance"]
            encoded = _run(linguistic, {
                "tokens": _tokens(phone_sequence, vocabulary), "ph_dur": durations,
                "word_div": divisions, "word_dur": lengths,
                **_language_inputs(phone_sequence, languages),
            })
            predicted = [name for name in VARIANCES if config.get(f"predict_{name}")]
            outputs = _run(model, {
                "encoder_out": encoded[0], "x_masks": encoded[1], "ph_dur": durations,
                "pitch": midi[None],
                **{name: np.zeros((1, frames), dtype=np.float32) for name in predicted},
                "retake": np.ones((1, frames, len(predicted)), dtype=bool),
                **self._speaker(config, self.root / "dsvariance", frames),
                **_sampling(config, self.settings["pitch_steps"], model),
            })
            by_name = {spec.name: value for spec, value in zip(model.get_outputs(), outputs)}
            for name in VARIANCES:
                if not self.config.get(f"use_{name}_embed"):
                    continue
                value = by_name.get(f"{name}_pred")
                if value is None or value.shape != (1, frames) or not np.isfinite(value).all():
                    raise ValueError(f"Variance predictor returned invalid {name} data.")
                variance_values[name] = value
        f0 = (440 * 2 ** ((np.clip(midi, 0, 127) - 69) / 12)).astype(np.float32)
        f0[rests] = 0
        timbre = self.settings["timbre"]
        low, high = self.profile["timbre_range"]
        values = {
            "tokens": tokens, "durations": durations, "f0": f0[None],
            "gender": np.full((1, frames), timbre * (high if timbre >= 0 else abs(low))),
            "velocity": np.full((1, frames), self.settings["velocity"]),
            **_language_inputs(phone_sequence, self.languages),
            **variance_values,
            **_sampling(self.config, self.settings["steps"], self.acoustic),
        }
        if self.embedding is not None:
            values["spk_embed"] = np.tile(self.embedding, (1, frames, 1))
        mel = _run(self.acoustic, values)[0]
        wave = np.asarray(_run(self.vocoder, {"mel": mel, "f0": f0[None]})[0], dtype=np.float32).reshape(-1)
        if not wave.size or not np.isfinite(wave).all() or not np.any(np.abs(wave) > 1e-6):
            raise ValueError("DiffSinger returned empty, silent, or invalid audio.")
        return RenderResult(wave, self.sr, onset_offset_s=head * dt,
                            notes=[f"{self.profile['name']} / {self.settings['mode'] or 'default'}; "
                                   f"acoustic step target {self.settings['steps']}; CPU ONNX.",
                                   self.profile["notice"]])
