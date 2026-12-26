"""Tests for the filesystem-only app installation phase."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from app_install import install_project, prepare_registered, _promote_no_replace
from app_registry import register, read_user_apps
from app_transaction import incomplete, read as read_transaction
from app_manifest import ManifestError


def stub_ready(folder):
    return {"ready": True, "slug": "demo"}


class TestAppInstall(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.stacks = self.root / "stacks"
        self.stage = self.root / "stage"
        self.stacks.mkdir()
        self.stage.mkdir()
        self.manifest = {
            "schema_version": 1, "app": {"name": "Demo", "slug": "demo"},
            "source": {"type": "compose", "file": "compose.yaml"},
            "web": {"enabled": False},
        }
        (self.stage / "manifest.json").write_text(json.dumps(self.manifest))
        (self.stage / "compose.yaml").write_text("services:\n  demo:\n    image: nginx:alpine\n")
        (self.stage / "dependencies.json").write_text("{}")
        (self.stage / "README.txt").write_text("Preparation only")

    def test_preparation_requires_registered_manifest(self):
        with self.assertRaises(ManifestError):
            prepare_registered(self.stage, self.stacks, check=stub_ready)
        self.assertFalse((self.stacks / "demo").exists())

    def test_preparation_updates_saved_registry_only(self):
        register(self.stacks, self.manifest, "example.org", core=[])
        result = prepare_registered(self.stage, self.stacks, check=stub_ready)
        self.assertEqual(result["state"], "prepared")
        self.assertEqual(read_user_apps(self.stacks)[0]["entry"]["deployment"], "prepared")
        self.assertTrue((self.stacks / "demo" / "compose.yaml").exists())
        self.assertFalse((self.stacks / "autokuma").exists())

    def test_failed_registry_update_rolls_back_only_new_project(self):
        register(self.stacks, self.manifest, "example.org", core=[])
        with patch("app_registry.set_deployment", side_effect=OSError("registry unavailable")):
            with self.assertRaises(OSError):
                prepare_registered(self.stage, self.stacks, check=stub_ready)
        self.assertFalse((self.stacks / "demo").exists())
        self.assertEqual(read_user_apps(self.stacks)[0]["entry"]["deployment"], "saved")
        self.assertEqual(read_transaction(self.stacks, "demo")["status"], "rolled-back")
        self.assertFalse(incomplete(self.stacks, "demo"))

    def test_manifest_changed_during_registered_preflight_is_blocked(self):
        register(self.stacks, self.manifest, "example.org", core=[])
        def mutated(_):
            changed = dict(self.manifest)
            changed["app"] = {"name": "Changed", "slug": "demo"}
            (self.stage / "manifest.json").write_text(json.dumps(changed))
            return {"ready": True, "slug": "demo"}
        with self.assertRaises(ManifestError):
            prepare_registered(self.stage, self.stacks, check=mutated)
        self.assertIsNone(read_transaction(self.stacks, "demo"))
        self.assertFalse((self.stacks / "demo").exists())
        self.assertEqual(read_user_apps(self.stacks)[0]["entry"]["deployment"], "saved")

    def test_secret_changed_during_preflight_blocks_transaction(self):
        register(self.stacks, self.manifest, "example.org", core=[])
        (self.stage / ".env").write_text("TOKEN=original")
        def modified(_):
            (self.stage / ".env").write_text("TOKEN=replaced")
            return {"ready": True, "slug": "demo"}
        with self.assertRaises(ManifestError):
            prepare_registered(self.stage, self.stacks, check=modified)
        self.assertIsNone(read_transaction(self.stacks, "demo"))
        self.assertFalse((self.stacks / "demo").exists())

    def test_preflight_rejection_does_not_start_transaction(self):
        register(self.stacks, self.manifest, "example.org", core=[])
        def blocked(_):
            return {"ready": False, "slug": "demo"}
        with self.assertRaises(ManifestError):
            prepare_registered(self.stage, self.stacks, check=blocked)
        self.assertIsNone(read_transaction(self.stacks, "demo"))
        self.assertFalse((self.stacks / "demo").exists())

    def test_registry_partial_write_rolls_back_both_views(self):
        import app_registry
        register(self.stacks, self.manifest, "example.org", core=[])
        original = app_registry._atomic_json
        calls = [0]

        def interrupted(path, value):
            calls[0] += 1
            if calls[0] == 2:
                raise OSError("simulated registry interruption")
            return original(path, value)

        with patch.object(app_registry, "_atomic_json", side_effect=interrupted):
            with self.assertRaises(OSError):
                prepare_registered(self.stage, self.stacks, check=stub_ready)
        self.assertFalse((self.stacks / "demo").exists())
        self.assertEqual(read_user_apps(self.stacks)[0]["entry"]["deployment"], "saved")
        combined = json.loads((self.stacks / "_lab" / "apps.json").read_text())
        self.assertEqual(combined[0]["deployment"], "saved")
        self.assertEqual(read_transaction(self.stacks, "demo")["status"], "rolled-back")

    def test_rollback_preserves_modified_compose_file(self):
        import app_registry
        register(self.stacks, self.manifest, "example.org", core=[])
        def fail_with_changes(root, slug, state):
            (self.stacks / "demo" / "compose.yaml").write_text("services: {}")
            raise OSError("registry unavailable")
        with patch.object(app_registry, "set_deployment",
                          side_effect=fail_with_changes):
            with self.assertRaises(OSError):
                prepare_registered(self.stage, self.stacks, check=stub_ready)
        self.assertEqual((self.stacks / "demo" / "compose.yaml").read_text(),
                         "services: {}")
        self.assertEqual(read_transaction(self.stacks, "demo")["status"],
                         "needs-recovery")

    def test_rollback_preserves_unexpected_project_file(self):
        import app_registry
        register(self.stacks, self.manifest, "example.org", core=[])
        def fail_after_injecting_data(root, slug, state):
            (self.stacks / "demo" / "user-data.txt").write_text("keep this")
            raise OSError("registry unavailable")
        with patch.object(app_registry, "set_deployment",
                          side_effect=fail_after_injecting_data):
            with self.assertRaises(OSError):
                prepare_registered(self.stage, self.stacks, check=stub_ready)
        self.assertEqual((self.stacks / "demo" / "user-data.txt").read_text(),
                         "keep this")
        self.assertEqual(read_transaction(self.stacks, "demo")["status"],
                         "needs-recovery")

    def test_failed_rollback_is_left_for_manual_verification(self):
        register(self.stacks, self.manifest, "example.org", core=[])
        with patch("app_registry.set_deployment", side_effect=OSError("write failed")):
            with patch("app_registry.restore_saved_after_failed_prepare",
                       side_effect=OSError("rollback write failed")):
                with self.assertRaises(OSError):
                    prepare_registered(self.stage, self.stacks, check=stub_ready)
        self.assertEqual(read_transaction(self.stacks, "demo")["status"],
                         "needs-recovery")
        self.assertTrue(incomplete(self.stacks, "demo"))

    def test_successful_prepare_records_completed_transaction(self):
        register(self.stacks, self.manifest, "example.org", core=[])
        prepare_registered(self.stage, self.stacks, check=stub_ready)
        self.assertEqual(read_transaction(self.stacks, "demo")["status"], "completed")

    def test_preparation_rejects_modified_staged_manifest(self):
        register(self.stacks, self.manifest, "example.org", core=[])
        altered = dict(self.manifest)
        altered["app"] = {"name": "Different", "slug": "demo"}
        (self.stage / "manifest.json").write_text(json.dumps(altered))
        with self.assertRaises(ManifestError):
            prepare_registered(self.stage, self.stacks, check=stub_ready)
        self.assertFalse((self.stacks / "demo").exists())

    def test_prepared_never_starts_docker(self):
        result = install_project(self.stage, self.stacks, check=stub_ready)
        self.assertEqual(result["state"], "prepared")
        self.assertFalse(result["docker_started"])
        self.assertFalse(result["integrated"])
        self.assertTrue((self.stacks / "demo" / ".env").exists())
        self.assertEqual((self.stacks / "demo" / ".env").stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.stacks / "demo" / "compose.yaml").read_bytes(),
                         (self.stage / "compose.yaml").read_bytes())

    def test_manifest_changed_by_preflight_is_not_published(self):
        def check_mutating_stage(_):
            modified = dict(self.manifest)
            modified["app"] = {"name": "Other name", "slug": "demo"}
            (self.stage / "manifest.json").write_text(json.dumps(modified))
            return {"ready": True, "slug": "demo"}
        with self.assertRaises(ManifestError):
            install_project(self.stage, self.stacks, check=check_mutating_stage)
        self.assertFalse((self.stacks / "demo").exists())

    def test_changed_staged_file_is_never_published(self):
        import app_install
        original_copy = app_install.shutil.copyfile
        def corrupt_copy(source, destination):
            result = original_copy(source, destination)
            if Path(source).name == "compose.yaml":
                Path(destination).write_text("tampered content")
            return result
        with patch.object(app_install.shutil, "copyfile", side_effect=corrupt_copy):
            with self.assertRaises(ManifestError):
                install_project(self.stage, self.stacks, check=stub_ready)
        self.assertFalse((self.stacks / "demo").exists())

    def test_staged_source_change_before_publish_is_rejected(self):
        import app_install
        # Replace the source just before the final check using the last
        # copy operation: publication must fail without touching destination.
        copy_original = app_install.shutil.copyfile
        def changed_source(source, destination):
            result = copy_original(source, destination)
            if Path(source).name == "README.txt":
                (self.stage / "compose.yaml").write_text("services: {}")
            return result
        with patch.object(app_install.shutil, "copyfile", side_effect=changed_source):
            with self.assertRaises(ManifestError):
                install_project(self.stage, self.stacks, check=stub_ready)
        self.assertFalse((self.stacks / "demo").exists())

    def test_staged_user_overrides_preserved_by_preparation(self):
        layers = {
            "compose.override.yaml": b"services:\n  demo:\n    environment:\n      FOO: bar\n",
            "compose.override.yml": b"services:\n  demo:\n    labels:\n      user.setting: yes\n",
            "compose.restore.yaml": b"services:\n  demo:\n    image: nginx:stable\n",
        }
        for name, data in layers.items():
            (self.stage / name).write_bytes(data)
        result = install_project(self.stage, self.stacks, check=stub_ready)
        self.assertFalse(result["docker_started"])
        for name, data in layers.items():
            self.assertEqual((self.stacks / "demo" / name).read_bytes(), data)
            self.assertEqual((self.stage / name).read_bytes(), data)

    def test_modified_override_during_preflight_blocks_preparation(self):
        path = self.stage / "compose.restore.yaml"
        path.write_text("services:\n  demo:\n    image: nginx:1\n")
        def changed(_):
            path.write_text("services:\n  demo:\n    image: nginx:2\n")
            return stub_ready(self.stage)
        with self.assertRaises(ManifestError):
            install_project(self.stage, self.stacks, check=changed)
        self.assertFalse((self.stacks / "demo").exists())

    def test_added_override_during_preflight_blocks_preparation(self):
        def changed(_):
            (self.stage / "compose.override.yaml").write_text(
                "services:\n  demo:\n    image: nginx:2\n")
            return stub_ready(self.stage)
        with self.assertRaises(ManifestError):
            install_project(self.stage, self.stacks, check=changed)
        self.assertFalse((self.stacks / "demo").exists())

    def test_symlinked_staged_override_is_rejected(self):
        (self.stage / "compose.override.yml").symlink_to(self.stage / "README.txt")
        with self.assertRaises(ManifestError):
            install_project(self.stage, self.stacks, check=stub_ready)
        self.assertFalse((self.stacks / "demo").exists())

    def test_registry_failure_rolls_back_unchanged_user_overrides(self):
        register(self.stacks, self.manifest, "example.org", core=[])
        (self.stage / "compose.override.yaml").write_text(
            "services:\n  demo:\n    image: nginx:stable\n")
        with patch("app_registry.set_deployment", side_effect=OSError("registry unavailable")):
            with self.assertRaises(OSError):
                prepare_registered(self.stage, self.stacks, check=stub_ready)
        self.assertFalse((self.stacks / "demo").exists())
        self.assertEqual(read_transaction(self.stacks, "demo")["status"], "rolled-back")

    def test_rollback_preserves_user_modified_override(self):
        import app_registry
        register(self.stacks, self.manifest, "example.org", core=[])
        (self.stage / "compose.override.yaml").write_text(
            "services:\n  demo:\n    image: nginx:stable\n")
        def changed(root, slug, state):
            (root / slug / "compose.override.yaml").write_text(
                "services:\n  demo:\n    image: nginx:changed\n")
            raise OSError("registry unavailable")
        with patch.object(app_registry, "set_deployment", side_effect=changed):
            with self.assertRaises(OSError):
                prepare_registered(self.stage, self.stacks, check=stub_ready)
        self.assertTrue((self.stacks / "demo" / "compose.override.yaml").exists())
        self.assertEqual(read_transaction(self.stacks, "demo")["status"], "needs-recovery")

    def test_wud_is_opt_in_and_registered_prepare_does_not_generate(self):
        with patch("app_install.prepare_wud_layer",
                   side_effect=AssertionError("must remain disabled")):
            register(self.stacks, self.manifest, "example.org", core=[])
            prepared = prepare_registered(self.stage, self.stacks, check=stub_ready)
        self.assertEqual(prepared["state"], "prepared")
        self.assertFalse((self.stacks / "demo" / "compose.melsankel.yaml").exists())

    def test_registered_wud_opt_in_publishes_managed_layer_as_prepared(self):
        register(self.stacks, self.manifest, "example.org", core=[])
        layer = ("services:\n  demo:\n    labels:\n"
                 "      wud.watch: 'true'\n"
                 "      wud.watch.digest: 'true'\n")
        original = (self.stage / "compose.yaml").read_bytes()
        def render(folder, **_kw):
            target = folder / "compose.melsankel.yaml"
            target.write_text(layer)
            return target
        with patch("app_install.prepare_wud_layer", side_effect=render) as generator:
            result = prepare_registered(self.stage, self.stacks,
                                        check=stub_ready, with_wud=True)
        generator.assert_called_once()
        self.assertEqual(result["state"], "prepared")
        self.assertFalse(result["docker_started"])
        self.assertFalse(result["integrated"])
        self.assertNotIn("_rollback_file_hashes", result)
        self.assertEqual((self.stacks / "demo" / "compose.melsankel.yaml").read_text(), layer)
        self.assertEqual((self.stacks / "demo" / "compose.yaml").read_bytes(), original)
        self.assertEqual((self.stage / "compose.yaml").read_bytes(), original)
        self.assertFalse((self.stage / "compose.melsankel.yaml").exists())
        self.assertEqual(read_user_apps(self.stacks)[0]["entry"]["deployment"], "prepared")
        self.assertEqual(read_transaction(self.stacks, "demo")["status"], "completed")

    def test_registered_wud_generator_failure_does_not_publish(self):
        register(self.stacks, self.manifest, "example.org", core=[])
        with patch("app_install.prepare_wud_layer",
                   side_effect=ManifestError("WUD labels or image references require review")):
            with self.assertRaises(ManifestError):
                prepare_registered(self.stage, self.stacks,
                                   check=stub_ready, with_wud=True)
        self.assertFalse((self.stacks / "demo").exists())
        self.assertEqual(read_user_apps(self.stacks)[0]["entry"]["deployment"], "saved")
        self.assertEqual(read_transaction(self.stacks, "demo")["status"], "rolled-back")

    def test_registered_wud_existing_cleanup_verifies_new_file_digest(self):
        register(self.stacks, self.manifest, "example.org", core=[])
        def render(folder, **_kw):
            target = folder / "compose.melsankel.yaml"
            target.write_text("services:\n  demo:\n    labels: {}\n")
            return target
        with patch("app_install.prepare_wud_layer", side_effect=render), \
             patch("app_registry.set_deployment", side_effect=OSError("registry unavailable")):
            with self.assertRaises(OSError):
                prepare_registered(self.stage, self.stacks,
                                   check=stub_ready, with_wud=True)
        self.assertFalse((self.stacks / "demo").exists())
        self.assertEqual(read_transaction(self.stacks, "demo")["status"], "rolled-back")
        self.assertEqual(read_user_apps(self.stacks)[0]["entry"]["deployment"], "saved")

    def test_registered_wud_existing_cleanup_preserves_modified_managed_file(self):
        register(self.stacks, self.manifest, "example.org", core=[])
        def render(folder, **_kw):
            target = folder / "compose.melsankel.yaml"
            target.write_text("services:\n  demo:\n    labels: {}\n")
            return target
        def modified(*_args, **_kwargs):
            (self.stacks / "demo" / "compose.melsankel.yaml").write_text(
                "foreign change")
            raise OSError("registry unavailable")
        with patch("app_install.prepare_wud_layer", side_effect=render), \
             patch("app_registry.set_deployment", side_effect=modified):
            with self.assertRaises(OSError):
                prepare_registered(self.stage, self.stacks,
                                   check=stub_ready, with_wud=True)
        self.assertEqual((self.stacks / "demo" / "compose.melsankel.yaml").read_text(),
                         "foreign change")
        self.assertEqual(read_transaction(self.stacks, "demo")["status"], "needs-recovery")

    def test_registered_wud_disabled_manifest_rejects_before_transaction(self):
        disabled = dict(self.manifest)
        disabled["integrations"] = {"wud": False}
        (self.stage / "manifest.json").write_text(json.dumps(disabled))
        register(self.stacks, disabled, "example.org", core=[])
        with self.assertRaises(ManifestError):
            prepare_registered(self.stage, self.stacks, check=stub_ready, with_wud=True)
        self.assertFalse((self.stacks / "demo").exists())
        self.assertIsNone(read_transaction(self.stacks, "demo"))
    def test_explicit_wud_preparation_uses_existing_generator_helper(self):
        wud_text = ("services:\n  demo:\n    labels:\n"
                    "      wud.watch: 'true'\n"
                    "      wud.watch.digest: 'true'\n")
        original = (self.stage / "compose.yaml").read_bytes()
        def generate(folder, **_kw):
            target = folder / "compose.melsankel.yaml"
            target.write_text(wud_text)
            self.assertTrue((folder / ".env").is_file())
            return target
        with patch("app_install.prepare_wud_layer", side_effect=generate) as called:
            result = install_project(self.stage, self.stacks, check=stub_ready,
                                     with_wud=True)
        called.assert_called_once()
        target = self.stacks / "demo" / "compose.melsankel.yaml"
        self.assertEqual(target.read_text(), wud_text)
        self.assertEqual((self.stacks / "demo" / "compose.yaml").read_bytes(), original)
        self.assertEqual((self.stage / "compose.yaml").read_bytes(), original)
        self.assertFalse((self.stage / "compose.melsankel.yaml").exists())
        self.assertIn("compose.melsankel.yaml", result["_rollback_file_hashes"])
        self.assertFalse(result["docker_started"])

    def test_wud_validation_failure_never_publishes_partial_project(self):
        with patch("app_install.prepare_wud_layer",
                   side_effect=ManifestError("WUD labels or image references require review")):
            with self.assertRaises(ManifestError):
                install_project(self.stage, self.stacks, check=stub_ready,
                                with_wud=True)
        self.assertFalse((self.stacks / "demo").exists())
        self.assertFalse(any(self.stacks.glob(".mlsk-install-*")))

    def test_wud_opt_in_refuses_preexisting_source_managed_file(self):
        target = self.stage / "compose.melsankel.yaml"
        target.write_text("foreign data")
        with patch("app_install.prepare_wud_layer",
                   side_effect=AssertionError("must not run")):
            with self.assertRaises(ManifestError):
                install_project(self.stage, self.stacks, check=stub_ready,
                                with_wud=True)
        self.assertEqual(target.read_text(), "foreign data")
        self.assertFalse((self.stacks / "demo").exists())

    def test_wud_opt_in_requires_enabled_manifest_integration(self):
        data = dict(self.manifest)
        data["integrations"] = {"wud": False}
        (self.stage / "manifest.json").write_text(json.dumps(data))
        with patch("app_install.prepare_wud_layer",
                   side_effect=AssertionError("must not run")):
            with self.assertRaises(ManifestError):
                install_project(self.stage, self.stacks, check=stub_ready,
                                with_wud=True)
        self.assertFalse((self.stacks / "demo").exists())

    def test_wud_opt_in_rejects_changed_stage_during_generation(self):
        def generate(folder, **_kw):
            (self.stage / "compose.override.yaml").write_text(
                "services:\n  demo:\n    image: busybox:1\n")
            target = folder / "compose.melsankel.yaml"
            target.write_text("services:\n  demo:\n    labels: {}\n")
            return target
        with patch("app_install.prepare_wud_layer", side_effect=generate):
            with self.assertRaises(ManifestError):
                install_project(self.stage, self.stacks, check=stub_ready,
                                with_wud=True)
        self.assertFalse((self.stacks / "demo").exists())

    def test_existing_staged_env_is_preserved_privately(self):
        (self.stage / ".env").write_text("DATABASE_PASSWORD=private-value\n")
        result = install_project(self.stage, self.stacks, check=stub_ready)
        self.assertEqual(result["state"], "prepared")
        env = self.stacks / "demo" / ".env"
        self.assertEqual(env.read_text(), "DATABASE_PASSWORD=private-value\n")
        self.assertEqual(env.stat().st_mode & 0o777, 0o600)

    def test_symlinked_staged_env_is_rejected(self):
        (self.stage / ".env").symlink_to(self.stage / "README.txt")
        with self.assertRaises(ManifestError):
            install_project(self.stage, self.stacks, check=stub_ready)
        self.assertFalse((self.stacks / "demo").exists())

    def test_existing_app_cannot_be_overwritten(self):
        target = self.stacks / "demo"
        target.mkdir()
        (target / "data").write_text("important")
        with self.assertRaises(ManifestError):
            install_project(self.stage, self.stacks, check=stub_ready)
        self.assertEqual((target / "data").read_text(), "important")

    def test_atomic_publish_never_replaces_concurrently_created_directory(self):
        source = self.root / "ready"
        destination = self.stacks / "already-created"
        source.mkdir()
        destination.mkdir()
        (destination / "important").write_text("keep")
        with self.assertRaises(FileExistsError):
            _promote_no_replace(source, destination)
        self.assertEqual((destination / "important").read_text(), "keep")
        self.assertTrue(source.is_dir())

    def test_unready_app_never_creates_project(self):
        def rejected(_):
            return {"ready": False, "slug": "demo", "reason": "Missing dependency"}
        with self.assertRaises(ManifestError):
            install_project(self.stage, self.stacks, check=rejected)
        self.assertEqual(list(self.stacks.iterdir()), [])

    def test_missing_stage_file_does_not_create_project(self):
        (self.stage / "dependencies.json").unlink()
        with self.assertRaises(ManifestError):
            install_project(self.stage, self.stacks, check=stub_ready)
        self.assertEqual(list(self.stacks.iterdir()), [])

    def test_symlinked_compose_is_rejected(self):
        path = self.stage / "compose.yaml"
        path.unlink()
        path.symlink_to(self.stage / "README.txt")
        with self.assertRaises(ManifestError):
            install_project(self.stage, self.stacks, check=stub_ready)


if __name__ == "__main__":
    unittest.main()
