"""Offline installer checks; no voice models or audio dependencies are required."""
from __future__ import annotations

import hashlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from zipfile import ZipFile

import setup_voicebanks as setup


def archive_bytes(files: dict[str, bytes]) -> bytes:
    output = io.BytesIO()
    with ZipFile(output, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return output.getvalue()


class DiffSingerSetupTests(unittest.TestCase):
    def test_both_banks_install_with_notices_and_skip_valid_existing_bank(self):
        for voice, original in setup.DIFFSINGER_BANKS.items():
            with self.subTest(voice=voice), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                folder = original["folder"]
                payload = archive_bytes({
                    f"{folder}/dsconfig.yaml": b"acoustic: acoustic.onnx",
                    f"{folder}/readme.txt": b"Creator terms",
                    f"{folder}/__license/LICENSE_voicebank.txt": b"Original licence",
                })
                vocoder = archive_bytes({"vocoder.yaml": b"model: vocoder.onnx", "NOTICE.txt": b"Vocoder terms"})
                bank = {**original, "sha256": hashlib.sha256(payload).hexdigest()}
                def retrieve(url, filename, hook):
                    Path(filename).write_bytes(vocoder if url == setup.VOCODER_URL else payload)
                def read_profile(path):
                    self.assertTrue((path / "dsconfig.yaml").is_file())
                    self.assertEqual((path / "dsvocoder" / "NOTICE.txt").exists(), voice == "diffsinger-male")
                    return {"name": folder, "notice": "Separate licences"}
                validator = Mock(side_effect=read_profile)
                module = SimpleNamespace(read_profile=validator)
                with (patch.object(setup, "ROOT", root), patch.object(setup, "MODELS", root / "models"),
                      patch.object(setup, "DIFFSINGER_BANKS", {voice: bank}),
                      patch.object(setup, "VOCODER_SHA256", hashlib.sha256(vocoder).hexdigest()),
                      patch.dict(sys.modules, {"engines.engine_diffsinger": module}),
                      patch("setup_voicebanks.urllib.request.urlretrieve", side_effect=retrieve) as get,
                      patch("sys.stdout", new_callable=io.StringIO)):
                    self.assertEqual(setup.main([voice]), 0)
                    target = root / "models" / "diffsinger" / folder
                    (target / "user-file.txt").write_text("Keep me", encoding="utf-8")
                    self.assertEqual(setup.main([voice]), 0)
                self.assertEqual(get.call_count, 2 if voice == "diffsinger-male" else 1)
                self.assertEqual(validator.call_count, 2)
                self.assertEqual((target / "readme.txt").read_bytes(), b"Creator terms")
                self.assertEqual((target / "__license" / "LICENSE_voicebank.txt").read_bytes(), b"Original licence")
                self.assertEqual((target / "user-file.txt").read_text(encoding="utf-8"), "Keep me")
                self.assertFalse((target.parent / "profiles.json").exists())
                self.assertEqual(list((root / "models").glob(".diffsinger-*")), [])

    def test_bad_checksum_archive_or_path_fails_without_installing(self):
        unsafe = archive_bytes({"../outside.txt": b"Do not extract"})
        cases = [
            (b"partial download", "0" * 64, "Checksum mismatch"),
            (b"not a zip", hashlib.sha256(b"not a zip").hexdigest(), "not a zip"),
            (unsafe, hashlib.sha256(unsafe).hexdigest(), "Unsafe archive path"),
        ]
        for payload, checksum, message in cases:
            with self.subTest(message=message), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                bank = {**setup.DIFFSINGER_BANKS["diffsinger-female"], "sha256": checksum}
                def retrieve(url, filename, hook):
                    Path(filename).write_bytes(payload)
                validator = Mock()
                with (patch.object(setup, "ROOT", root), patch.object(setup, "MODELS", root / "models"),
                      patch.object(setup, "DIFFSINGER_BANKS", {"diffsinger-female": bank}),
                      patch.dict(sys.modules, {"engines.engine_diffsinger": SimpleNamespace(read_profile=validator)}),
                      patch("setup_voicebanks.urllib.request.urlretrieve", side_effect=retrieve),
                      patch("sys.stderr", new_callable=io.StringIO) as errors,
                      patch("sys.stdout", new_callable=io.StringIO)):
                    self.assertEqual(setup.main(["diffsinger-female"]), 1)
                self.assertIn(message, errors.getvalue())
                validator.assert_not_called()
                self.assertEqual(list((root / "models").iterdir()), [])
                self.assertFalse((root / "outside.txt").exists())

    def test_invalid_profiles_are_not_installed_or_overwritten(self):
        for existing in (False, True):
            with self.subTest(existing=existing), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                original = setup.DIFFSINGER_BANKS["diffsinger-female"]
                target = root / "models" / "diffsinger" / original["folder"]
                payload = archive_bytes({f"{original['folder']}/dsconfig.yaml": b"invalid model"})
                bank = {**original, "sha256": hashlib.sha256(payload).hexdigest()}
                if existing:
                    target.mkdir(parents=True)
                    (target / "user-file.txt").write_bytes(b"Keep me")
                def retrieve(url, filename, hook):
                    Path(filename).write_bytes(payload)
                validator = Mock(side_effect=ValueError("Missing vocoder"))
                with (patch.object(setup, "ROOT", root), patch.object(setup, "MODELS", root / "models"),
                      patch.object(setup, "DIFFSINGER_BANKS", {"diffsinger-female": bank}),
                      patch.dict(sys.modules, {"engines.engine_diffsinger": SimpleNamespace(read_profile=validator)}),
                      patch("setup_voicebanks.urllib.request.urlretrieve", side_effect=retrieve) as get,
                      patch("sys.stderr", new_callable=io.StringIO) as errors,
                      patch("sys.stdout", new_callable=io.StringIO)):
                    self.assertEqual(setup.main(["diffsinger-female"]), 1)
                self.assertIn("Missing vocoder", errors.getvalue())
                self.assertEqual(target.exists(), existing)
                self.assertEqual(get.call_count, 0 if existing else 1)
                self.assertEqual(list((root / "models").glob(".diffsinger-*")), [])
                if existing:
                    self.assertEqual((target / "user-file.txt").read_bytes(), b"Keep me")

    def test_failed_vocoder_download_leaves_other_voices_untouched(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            models = root / "models"
            original = setup.DIFFSINGER_BANKS["diffsinger-male"]
            payload = archive_bytes({f"{original['folder']}/dsconfig.yaml": b"acoustic: acoustic.onnx"})
            bank = {**original, "sha256": hashlib.sha256(payload).hexdigest()}
            existing = models / "diffsinger" / "other-voice" / "keep.txt"
            existing.parent.mkdir(parents=True)
            existing.write_bytes(b"Keep me")
            def retrieve(url, filename, hook):
                Path(filename).write_bytes(payload if url == bank["url"] else b"partial")
                if url == setup.VOCODER_URL:
                    raise OSError("Vocoder download interrupted")
            validator = Mock()
            with (patch.object(setup, "ROOT", root), patch.object(setup, "MODELS", models),
                  patch.object(setup, "DIFFSINGER_BANKS", {"diffsinger-male": bank}),
                  patch.dict(sys.modules, {"engines.engine_diffsinger": SimpleNamespace(read_profile=validator)}),
                  patch("setup_voicebanks.urllib.request.urlretrieve", side_effect=retrieve),
                  patch("sys.stderr", new_callable=io.StringIO) as errors,
                  patch("sys.stdout", new_callable=io.StringIO)):
                self.assertEqual(setup.main(["diffsinger-male"]), 1)
            self.assertIn("Vocoder download interrupted", errors.getvalue())
            validator.assert_not_called()
            self.assertFalse((existing.parent.parent / bank["folder"]).exists())
            self.assertEqual(existing.read_bytes(), b"Keep me")
            self.assertEqual(list(models.glob(".diffsinger-*")), [])

    def test_piper_remains_the_default(self):
        for args in ([], ["piper"]):
            with self.subTest(args=args), patch.object(setup, "download") as get:
                with patch("sys.stdout", new_callable=io.StringIO) as output:
                    self.assertEqual(setup.main(args), 0)
                self.assertEqual(get.call_args_list, [unittest.mock.call(url, dest) for url, dest in setup.DOWNLOADS])
                self.assertIn("Piper voice ready.", output.getvalue())


if __name__ == "__main__":
    unittest.main()
