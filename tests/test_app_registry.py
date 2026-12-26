"""Regression coverage for persistent user-app registration."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import app_registry
from app_manifest import ManifestError
from app_registry import read_user_apps, register, sync, user_dns_records, set_deployment, update_saved, restore_saved_after_failed_prepare


def manifest(slug="reader", subdomain=None):
    return {
        "schema_version": 1,
        "app": {"name": slug.title(), "slug": slug},
        "source": {"type": "compose", "file": "compose.yaml"},
        "web": {"enabled": True, "service": "app", "port": 8080, "subdomain": subdomain or slug},
    }


CORE = [{"slug": "vaultwarden", "name": "Vaultwarden",
         "hostname": "vault.example.duckdns.org", "url": "https://vault.example.duckdns.org"}]


class TestAppRegistry(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "_lab").mkdir()

    def combined(self):
        return json.loads((self.root / "_lab" / "apps.json").read_text())

    def test_register_and_regenerate_without_loss(self):
        entry = register(self.root, manifest(), "example.duckdns.org", CORE)
        self.assertEqual(entry["url"], "https://reader.example.duckdns.org")
        self.assertEqual(len(read_user_apps(self.root)), 1)
        self.assertEqual(len(self.combined()), 2)
        combined = sync(self.root, CORE)
        self.assertEqual([app["slug"] for app in combined],
                         ["vaultwarden", "reader"])
        self.assertEqual(len(read_user_apps(self.root)), 1)

    def test_register_multiple_and_regenerate(self):
        register(self.root, manifest(), "example.duckdns.org", CORE)
        register(self.root, manifest("books"), "example.duckdns.org")
        self.assertEqual([app["slug"] for app in sync(self.root, CORE)],
                         ["vaultwarden", "reader", "books"])

    def test_duplicate_does_not_modify_files(self):
        register(self.root, manifest(), "example.duckdns.org", CORE)
        before = (self.root / "_lab" / "user-apps.json").read_bytes()
        with self.assertRaises(ManifestError):
            register(self.root, manifest(), "example.duckdns.org", CORE)
        self.assertEqual(before, (self.root / "_lab" / "user-apps.json").read_bytes())

    def test_core_collision_does_not_write(self):
        before = json.dumps(CORE)
        with self.assertRaises(ManifestError):
            register(self.root, manifest("vaultwarden"), "example.duckdns.org", CORE)
        self.assertFalse((self.root / "_lab" / "user-apps.json").exists())
        self.assertEqual(json.dumps(CORE), before)

    def test_hostname_collision_does_not_write(self):
        with self.assertRaises(ManifestError):
            register(self.root, manifest("reader", "vault"), "example.duckdns.org", CORE)
        self.assertFalse((self.root / "_lab" / "user-apps.json").exists())

    def test_corrupt_user_registry_cannot_be_overwritten(self):
        path = self.root / "_lab" / "user-apps.json"
        path.write_text("{invalid json")
        with self.assertRaises(ValueError):
            sync(self.root, CORE)
        self.assertEqual(path.read_text(), "{invalid json")
        self.assertFalse((self.root / "_lab" / "apps.json").exists())

    def test_register_requires_existing_core_view(self):
        with self.assertRaises(ManifestError):
            register(self.root, manifest(), "example.duckdns.org")
        self.assertFalse((self.root / "_lab" / "user-apps.json").exists())

    def test_registry_symlink_is_rejected(self):
        target = self.root / "other.json"
        target.write_text("[]")
        (self.root / "_lab" / "user-apps.json").symlink_to(target)
        with self.assertRaises(ManifestError):
            sync(self.root, CORE)
        self.assertEqual(target.read_text(), "[]")

    def test_rebuild_after_partial_registry_write(self):
        original = app_registry._atomic_json
        writes = [0]
        def interrupted(path, data):
            writes[0] += 1
            if writes[0] == 2:
                raise OSError("simulated interruption")
            return original(path, data)
        with patch.object(app_registry, "_atomic_json", side_effect=interrupted):
            with self.assertRaises(OSError):
                register(self.root, manifest(), "example.duckdns.org", CORE)
        self.assertEqual(len(read_user_apps(self.root)), 1)
        self.assertEqual(len(sync(self.root, CORE)), 2)

    def test_duplicate_core_hostname_is_rejected(self):
        duplicated = CORE + [{"slug": "second", "hostname": CORE[0]["hostname"]}]
        with self.assertRaises(ManifestError):
            sync(self.root, duplicated)

    def test_registry_lock_is_created(self):
        sync(self.root, CORE)
        lock = self.root / "_lab" / ".app-registry.lock"
        self.assertTrue(lock.exists())
        self.assertEqual(lock.stat().st_mode & 0o777, 0o600)

    def test_user_dns_only_after_deploy(self):
        core = {"slug": "vaultwarden", "always": True, "hostname": "vault.example.org"}
        saved = {"slug": "reader", "always": False, "hostname": "reader.example.org",
                 "deployment": "saved", "integrations": {"dns": True}}
        self.assertEqual(user_dns_records([core, saved], "192.0.2.10"), [])
        deployed = {**saved, "deployment": "deployed"}
        self.assertEqual(user_dns_records([core, deployed], "192.0.2.10"),
                         ["192.0.2.10 reader.example.org"])
        disabled = {**deployed, "integrations": {"dns": False}}
        self.assertEqual(user_dns_records([disabled], "192.0.2.10"), [])

    def test_user_deployment_lifecycle(self):
        register(self.root, manifest(), "example.duckdns.org", CORE)
        with self.assertRaises(ManifestError):
            set_deployment(self.root, "reader", "deployed")
        self.assertEqual(set_deployment(self.root, "reader", "prepared")["deployment"], "prepared")
        self.assertEqual(set_deployment(self.root, "reader", "deployed")["deployment"], "deployed")
        self.assertEqual(self.combined()[1]["deployment"], "deployed")
        self.assertEqual(read_user_apps(self.root)[0]["entry"]["deployment"], "deployed")
        with self.assertRaises(ManifestError):
            set_deployment(self.root, "reader", "saved")

    def test_add_only_registers_saved_configuration(self):
        result = register(self.root, manifest("mealie"), "example.duckdns.org", CORE)
        self.assertEqual(result["deployment"], "saved")
        self.assertTrue(result["integrations"]["npm"])
        self.assertFalse((self.root / "mealie").exists())
        self.assertFalse((self.root / "autokuma").exists())
        self.assertEqual(len(self.combined()), 2)

    def test_edit_saved_draft_preserves_slug_and_updates_manifest(self):
        register(self.root, manifest(), "example.duckdns.org", CORE)
        revised = manifest()
        revised["app"]["name"] = "Updated Reader"
        updated = update_saved(self.root, "reader", revised, "example.duckdns.org")
        self.assertEqual(updated["name"], "Updated Reader")
        self.assertEqual(updated["deployment"], "saved")
        self.assertEqual(self.combined()[1]["name"], "Updated Reader")
        self.assertEqual(read_user_apps(self.root)[0]["manifest"]["app"]["name"],
                         "Updated Reader")

    def test_deployed_draft_cannot_be_edited(self):
        register(self.root, manifest(), "example.duckdns.org", CORE)
        set_deployment(self.root, "reader", "prepared")
        with self.assertRaises(ManifestError):
            update_saved(self.root, "reader", manifest(), "example.duckdns.org")

    def test_draft_cannot_change_slug(self):
        register(self.root, manifest(), "example.duckdns.org", CORE)
        with self.assertRaises(ManifestError):
            update_saved(self.root, "reader", manifest("other"), "example.duckdns.org")
        self.assertEqual(self.combined()[1]["slug"], "reader")

    def test_restore_saved_reconciles_stale_combined_view(self):
        register(self.root, manifest(), "example.duckdns.org", CORE)
        set_deployment(self.root, "reader", "prepared")
        combined_path = self.root / "_lab" / "apps.json"
        combined = json.loads(combined_path.read_text())
        combined[1]["deployment"] = "deployed"
        combined_path.write_text(json.dumps(combined))
        restored = restore_saved_after_failed_prepare(self.root, "reader")
        self.assertEqual(restored["deployment"], "saved")
        self.assertEqual(self.combined()[1]["deployment"], "saved")
        self.assertEqual(read_user_apps(self.root)[0]["entry"]["deployment"], "saved")

    def test_restore_saved_refuses_deployed_app(self):
        register(self.root, manifest(), "example.duckdns.org", CORE)
        set_deployment(self.root, "reader", "prepared")
        set_deployment(self.root, "reader", "deployed")
        with self.assertRaises(ManifestError):
            restore_saved_after_failed_prepare(self.root, "reader")

    def test_headless_app(self):
        doc = manifest("worker")
        doc["web"] = {"enabled": False}
        entry = register(self.root, doc, "example.duckdns.org", CORE)
        self.assertEqual(entry["url"], "")
        self.assertEqual(entry["internal_port"], None)

    def test_regeneration_refuses_new_core_slug_collision(self):
        register(self.root, manifest(), "example.duckdns.org", CORE)
        before = (self.root / "_lab" / "apps.json").read_bytes()
        with self.assertRaises(ManifestError):
            sync(self.root, CORE + [{"slug": "reader", "hostname": "other.example.org"}])
        self.assertEqual((self.root / "_lab" / "apps.json").read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
