"""Install Piper by default, or an optional female/male DiffSinger bank in ./models/.

Existing Piper files are skipped; existing DiffSinger banks are validated and reused.
"""
from __future__ import annotations

import argparse
import hashlib
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from zipfile import BadZipFile, ZipFile

ROOT = Path(__file__).resolve().parent
MODELS = ROOT / "models"
VOICE_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/ryan/medium"
DOWNLOADS = [
    (f"{VOICE_URL}/{name}", MODELS / "piper" / name)
    for name in ("en_US-ryan-medium.onnx", "en_US-ryan-medium.onnx.json")
]
DIFFSINGER_BANKS = {
    "diffsinger-female": {
        "folder": "LEONA -Ubasti- AI for DiffSinger [BETA]",
        "url": ("https://github.com/lottev1991/LotteV-Voicebank-Update-Repo/releases/download/"
                "v0.0.1b-leona/LEONA.-Ubasti-.AI.for.DiffSinger.BETA.zip"),
        "sha256": "29cf0dd46164c7e71785af1cccad5bef2dea3d4a8003fe751f342aa652ff6446",
    },
    "diffsinger-male": {
        "folder": "A.I.CHI DIFFSINGER MM VER 1.1",
        "url": ("https://drive.usercontent.google.com/download?"
                "id=1cMNHst5T6ctnfwMOyzM0Knplt2EzDwKC&export=download&confirm=t"),
        "sha256": "349269513431db9a1e33c8e899bc1b74d055098c68bf81763ea4be2d1109a6e7",
    },
}
VOCODER_URL = (
    "https://github.com/openvpi/vocoders/releases/download/"
    "nsf-hifigan-44.1k-hop512-128bin-2024.02/"
    "nsf_hifigan_44.1k_hop512_128bin_2024.02_logE.oudep"
)
VOCODER_SHA256 = "6e99b33f220fdef5338b8f6f31788e13b5187d0a4ffc11f901de8f9f400b4845"


def _progress(name: str):
    def hook(blocks: int, block_size: int, total: int) -> None:
        if total > 0:
            pct = min(100.0, blocks * block_size * 100.0 / total)
            print(f"\r  {name}: {pct:5.1f}% of {total / 1e6:.0f} MB", end="", flush=True)
    return hook


def download(url: str, dest: Path) -> None:
    if dest.exists() and dest.stat().st_size > 0:
        print(f"  [skip] {dest.relative_to(ROOT)} already present")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    print(f"  [get ] {url}")
    try:
        urllib.request.urlretrieve(url, tmp, _progress(dest.name))
        if not tmp.stat().st_size:
            raise OSError(f"Empty download: {dest.name}")
        tmp.replace(dest)
    finally:
        tmp.unlink(missing_ok=True)
    print()


def _extract_verified(archive: Path, sha256: str, dest: Path) -> None:
    with archive.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    if actual != sha256:
        raise ValueError(f"Checksum mismatch for {archive.name}; the download is not the expected release.")
    root = dest.resolve()
    with ZipFile(archive) as bundle:
        for entry in bundle.infolist():
            if not (root / entry.filename).resolve().is_relative_to(root):
                raise ValueError(f"Unsafe archive path: {entry.filename}")
        bundle.extractall(root)


def install_diffsinger(voice: str) -> None:
    from engines.engine_diffsinger import read_profile

    bank = DIFFSINGER_BANKS[voice]
    target = MODELS / "diffsinger" / bank["folder"]
    if target.exists():
        profile = read_profile(target)
        print(f"  [skip] {target.relative_to(ROOT)} already installed and validated.")
    else:
        MODELS.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".diffsinger-", dir=MODELS) as temporary:
            staging = Path(temporary)
            archive = staging / "voicebank.zip"
            download(bank["url"], archive)
            extracted = staging / "extracted"
            _extract_verified(archive, bank["sha256"], extracted)
            singer = extracted / bank["folder"]
            if voice == "diffsinger-male":
                vocoder = staging / "vocoder.oudep"
                download(VOCODER_URL, vocoder)
                _extract_verified(vocoder, VOCODER_SHA256, singer / "dsvocoder")
            profile = read_profile(singer)
            target.parent.mkdir(parents=True, exist_ok=True)
            singer.rename(target)
    print(f"DiffSinger voice ready: {profile['name']}")
    print(f"Installed at: {target}")
    print(profile["notice"])
    print("Read the included readme and licence notices before publishing. Both vocoders are non-commercial.")
    print("Refresh the app, then select this voice on Vocal render. File checks do not test synthesis.")


def main(argv: list[str]) -> int:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("voice", nargs="?", default="piper",
                     choices=["piper", *DIFFSINGER_BANKS], help="Defaults to Piper; DiffSinger is optional")
    voice = cli.parse_args(argv).voice
    label = "Piper" if voice == "piper" else "DiffSinger"
    try:
        if voice == "piper":
            for url, dest in DOWNLOADS:
                download(url, dest)
        else:
            install_diffsinger(voice)
    except (OSError, urllib.error.URLError, ValueError, BadZipFile, ImportError) as exc:
        print(f"\n{label} download failed: {exc}", file=sys.stderr)
        return 1
    if voice == "piper":
        print("Piper voice ready.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
