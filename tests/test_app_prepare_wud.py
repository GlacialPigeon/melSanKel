"""Isolated WUD layer preparation: no live Docker or deployed resources."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from app_prepare_wud import prepare_wud_layer
from app_manifest import ManifestError

WUD_LAYER = ("services:\n  app:\n    labels:\n"
             "      wud.watch: 'true'\n"
             "      wud.watch.digest: 'true'\n")


class PrepareWudLayerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.manifest = {
            "schema_version": 1,
            "app": {"name": "Example", "slug": "example"},
            "source": {"type": "compose", "file": "compose.yaml"},
            "web": {"enabled": False},
            "integrations": {"wud": True},
        }
        (self.folder / "manifest.json").write_text(json.dumps(self.manifest))
        (self.folder / "compose.yaml").write_text(
            "services:\n  app:\n    image: nginx:1.28\n")

    def verified(self, _, **kwargs):
        self.assertTrue(kwargs["verify_wud"])
        self.assertTrue(kwargs["_capture_wud"])
        return {"ready": True, "slug": "example",
                "_managed_wud_yaml": WUD_LAYER}

    def test_prepares_exact_generated_document_without_altering_sources(self):
        original = (self.folder / "compose.yaml").read_bytes()
        (self.folder / "compose.restore.yaml").write_text(
            "services:\n  app:\n    image: nginx:1.29\n")
        restore = (self.folder / "compose.restore.yaml").read_bytes()
        target = prepare_wud_layer(self.folder, check=self.verified)
        self.assertEqual(target.name, "compose.melsankel.yaml")
        self.assertEqual(target.read_text(), WUD_LAYER)
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.folder / "compose.yaml").read_bytes(), original)
        self.assertEqual((self.folder / "compose.restore.yaml").read_bytes(), restore)

    def test_never_overwrites_existing_managed_file(self):
        target = self.folder / "compose.melsankel.yaml"
        target.write_text("third party data")
        with self.assertRaises(ManifestError):
            prepare_wud_layer(self.folder, check=lambda *_args, **_kw: self.fail(
                "preflight must not run with an existing managed file"))
        self.assertEqual(target.read_text(), "third party data")

    def test_rejected_wud_preview_does_not_write_file(self):
        with self.assertRaises(ManifestError):
            prepare_wud_layer(self.folder, check=lambda *_args, **_kw: {
                "ready": False, "reason": "WUD labels or image references require review"})
        self.assertFalse((self.folder / "compose.melsankel.yaml").exists())

    def test_missing_verified_document_is_rejected(self):
        with self.assertRaises(ManifestError):
            prepare_wud_layer(self.folder, check=lambda *_args, **_kw: {
                "ready": True, "slug": "example"})
        self.assertFalse((self.folder / "compose.melsankel.yaml").exists())

    def test_source_changed_during_preflight_blocks_publication(self):
        def changed(folder, **kwargs):
            (folder / "compose.yaml").write_text(
                "services:\n  app:\n    image: nginx:tampered\n")
            return self.verified(folder, **kwargs)
        with self.assertRaises(ManifestError):
            prepare_wud_layer(self.folder, check=changed)
        self.assertFalse((self.folder / "compose.melsankel.yaml").exists())

    def test_override_added_during_preflight_blocks_publication(self):
        def changed(folder, **kwargs):
            (folder / "compose.override.yaml").write_text(
                "services:\n  app:\n    image: nginx:tampered\n")
            return self.verified(folder, **kwargs)
        with self.assertRaises(ManifestError):
            prepare_wud_layer(self.folder, check=changed)
        self.assertFalse((self.folder / "compose.melsankel.yaml").exists())

    def test_symlinked_input_is_refused_without_touching_target(self):
        (self.folder / "compose.override.yml").symlink_to(self.folder / "compose.yaml")
        with self.assertRaises(ManifestError):
            prepare_wud_layer(self.folder, check=self.verified)
        self.assertFalse((self.folder / "compose.melsankel.yaml").exists())

    def test_existing_symlink_target_is_never_followed(self):
        foreign = self.folder / "foreign.txt"
        foreign.write_text("do not touch")
        target = self.folder / "compose.melsankel.yaml"
        target.symlink_to(foreign)
        with self.assertRaises(ManifestError):
            prepare_wud_layer(self.folder, check=self.verified)
        self.assertEqual(foreign.read_text(), "do not touch")
        self.assertTrue(target.is_symlink())

    def test_atomic_no_replace_preserves_concurrent_file(self):
        target = self.folder / "compose.melsankel.yaml"
        def race(source, destination, **kwargs):
            self.assertEqual(destination, target)
            target.write_text("foreign content")
            raise FileExistsError("already exists")
        with patch("app_prepare_wud.os.link", side_effect=race):
            with self.assertRaises(FileExistsError):
                prepare_wud_layer(self.folder, check=self.verified)
        self.assertEqual(target.read_text(), "foreign content")
        self.assertEqual(list(self.folder.glob(".mlsk-wud-*")), [])

    def test_no_docker_or_update_operations_in_unit_test(self):
        with patch("subprocess.run", side_effect=AssertionError("unexpected Docker call")):
            target = prepare_wud_layer(self.folder, check=self.verified)
        self.assertTrue(target.is_file())


if __name__ == "__main__":
    unittest.main()
