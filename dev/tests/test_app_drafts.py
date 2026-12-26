"""Persistent draft storage tests without Docker or external services."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from app_drafts import create_image, create_compose, draft_directory, update_manifest
from app_registry import read_user_apps
from app_manifest import ManifestError


class TestDraftStore(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "stacks"
        self.root.mkdir()
        # A saved draft requires the existing, initialized core registry.
        from app_registry import sync
        sync(self.root, [])
        self.source = Path(temporary.name) / "source"
        self.source.mkdir()
        (self.source / "compose.yaml").write_text(
            "services:\n  app:\n    image: nginx:1.27\n")

    def test_image_draft_persists_and_registers(self):
        result = create_image(self.root, "nginx:1.27", "Website",
                              "website", "example.org", port=80)
        self.assertEqual(result["deployment"], "saved")
        self.assertEqual(result["path"], str(draft_directory(self.root, "website")))
        self.assertTrue((self.root / "_lab/app-drafts/website/compose.yaml").is_file())
        self.assertFalse((self.root / "website").exists())
        self.assertEqual(read_user_apps(self.root)[0]["entry"]["slug"], "website")

    def test_compose_draft_is_a_copy(self):
        original = (self.source / "compose.yaml").read_bytes()
        create_compose(self.root, self.source / "compose.yaml",
                       "Service", "service", "example.org")
        self.assertEqual((draft_directory(self.root, "service") /
                          "compose.yaml").read_bytes(), original)

    def test_duplicate_slug_cannot_overwrite(self):
        create_image(self.root, "nginx:1.27", "Website",
                     "website", "example.org")
        original = (draft_directory(self.root, "website") / "compose.yaml").read_bytes()
        with self.assertRaises(ManifestError):
            create_image(self.root, "nginx:1.28", "Different",
                         "website", "example.org")
        self.assertEqual((draft_directory(self.root, "website") /
                          "compose.yaml").read_bytes(), original)

    def test_edit_updates_canonical_stage_and_both_registries(self):
        import app_transaction
        create_image(self.root, "nginx:1.27", "Website",
                     "website", "example.org")
        changed = read_user_apps(self.root)[0]["manifest"]
        changed = json.loads(json.dumps(changed))
        changed["app"]["name"] = "Updated Website"
        result = update_manifest(self.root, "website", changed, "example.org")
        self.assertEqual(result["name"], "Updated Website")
        stage = draft_directory(self.root, "website") / "manifest.json"
        self.assertEqual(json.loads(stage.read_text())["app"]["name"],
                         "Updated Website")
        self.assertEqual(read_user_apps(self.root)[0]["manifest"]["app"]["name"],
                         "Updated Website")
        self.assertEqual(app_transaction.read(self.root, "website")["status"],
                         "completed")

    def test_failed_draft_edit_reconciles_both_views(self):
        import app_registry, app_transaction
        create_image(self.root, "nginx:1.27", "Website",
                     "website", "example.org")
        changed = json.loads(json.dumps(read_user_apps(self.root)[0]["manifest"]))
        changed["app"]["name"] = "Updated Website"
        actual = app_registry._atomic_json
        count = [0]
        def fail_second(path, content):
            count[0] += 1
            if count[0] == 2:
                raise OSError("simulated interrupted edit")
            return actual(path, content)
        with patch.object(app_registry, "_atomic_json", side_effect=fail_second):
            with self.assertRaises(OSError):
                update_manifest(self.root, "website", changed, "example.org")
        self.assertEqual(read_user_apps(self.root)[0]["manifest"]["app"]["name"],
                         "Website")
        self.assertEqual(json.loads((draft_directory(self.root, "website") /
                         "manifest.json").read_text())["app"]["name"], "Website")
        self.assertEqual(app_transaction.read(self.root, "website")["status"],
                         "rolled-back")

    def test_partial_registration_retains_draft_for_recovery(self):
        import app_registry
        actual = app_registry._atomic_json
        count = [0]
        def fail_view_write(path, content):
            count[0] += 1
            if count[0] == 2:
                raise OSError("simulated combined view write failure")
            return actual(path, content)
        with patch.object(app_registry, "_atomic_json", side_effect=fail_view_write):
            with self.assertRaises(OSError):
                create_image(self.root, "nginx:1.27", "Website",
                             "website", "example.org")
        self.assertTrue(draft_directory(self.root, "website").is_dir())
        self.assertEqual(read_user_apps(self.root)[0]["entry"]["slug"], "website")


if __name__ == "__main__":
    unittest.main()
