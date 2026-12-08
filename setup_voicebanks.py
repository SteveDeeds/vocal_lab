"""Download only the Piper Ryan medium voice and its configuration into ./models/.

Existing nonempty files are skipped, so this is safe to re-run.
"""
from __future__ import annotations

import argparse
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MODELS = ROOT / "models"
VOICE_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/ryan/medium"
DOWNLOADS = [
    (f"{VOICE_URL}/{name}", MODELS / "piper" / name)
    for name in ("en_US-ryan-medium.onnx", "en_US-ryan-medium.onnx.json")
]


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


def main(argv: list[str]) -> int:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("voice", nargs="?", choices=["piper"], help="Piper is the only supported engine")
    cli.parse_args(argv)
    try:
        for url, dest in DOWNLOADS:
            download(url, dest)
    except (OSError, urllib.error.URLError) as exc:
        print(f"\nPiper download failed: {exc}", file=sys.stderr)
        return 1
    print("Piper voice ready.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
