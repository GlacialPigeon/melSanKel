"""Tests for offline Compose inspection and staging."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from app_import import dependency_report, deployment_preflight, inspect_compose, prepare
from app_manifest import ManifestError


class TestAppImport(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "source").mkdir()
        (self.root / "stage").mkdir()
        self.source = self.root / "source" / "compose.yaml"
        self.source.write_text(
            "services:\n  web:\n    image: example/web:1\n"
            "  database:\n    image: postgres:17\n",
            encoding="utf-8")

    def test_inspection_only_reads(self):
        original = self.source.read_bytes()
        doc = inspect_compose(self.source)
        self.assertEqual(set(doc["services"]), {"web", "database"})
        self.assertEqual(self.source.read_bytes(), original)

    def test_prepare_web_app(self):
        target = self.root / "stage" / "my-app"
        manifest = prepare(self.source, target, "My App", "my-app",
                           service="web", port=8080)
        self.assertTrue(manifest["web"]["enabled"])
        self.assertEqual(manifest["web"]["subdomain"], "my-app")
        self.assertEqual((target / "compose.yaml").read_bytes(), self.source.read_bytes())
        self.assertTrue((target / "manifest.json").exists())
        self.assertEqual(len(list(target.iterdir())), 4)

    def test_prepare_preserves_user_overrides_byte_for_byte(self):
        layers = {
            "compose.override.yaml": b"services:\n  web:\n    environment:\n      LANG: C\n",
            "compose.override.yml": b"services:\n  database:\n    image: postgres:16\n",
            "compose.restore.yaml": b"services:\n  web:\n    image: example/web:2\n",
        }
        for name, data in layers.items():
            (self.source.parent / name).write_bytes(data)
        target = self.root / "stage" / "with-overrides"
        prepare(self.source, target, "With Overrides", "with-overrides")
        for name, data in layers.items():
            self.assertEqual((target / name).read_bytes(), data)
            self.assertEqual((self.source.parent / name).read_bytes(), data)
        self.assertEqual((target / "compose.yaml").read_bytes(),
                         self.source.read_bytes())
        self.assertEqual(len(list(target.iterdir())), 7)

    def test_managed_override_is_not_imported(self):
        (self.source.parent / "compose.melsankel.yaml").write_text(
            "services:\n  web:\n    labels:\n      wud.watch: 'false'\n")
        target = self.root / "stage" / "without-managed"
        prepare(self.source, target, "Without Managed", "without-managed")
        self.assertFalse((target / "compose.melsankel.yaml").exists())

    def test_symlinked_override_blocks_preparation_without_stage(self):
        (self.source.parent / "compose.override.yaml").symlink_to(self.source)
        target = self.root / "stage" / "unsafe-override"
        with self.assertRaises(ManifestError):
            prepare(self.source, target, "Unsafe", "unsafe-override")
        self.assertFalse(target.exists())

    def test_oversized_override_blocks_preparation(self):
        (self.source.parent / "compose.restore.yaml").write_bytes(b"X" * (2 * 1024 * 1024 + 1))
        target = self.root / "stage" / "oversized-override"
        with self.assertRaises(ManifestError):
            prepare(self.source, target, "Oversized", "oversized-override")
        self.assertFalse(target.exists())

    def test_dependency_inventory(self):
        self.source.write_text(
            "services:\n  web:\n    image: example/web:1\n"
            "    env_file: .env\n    volumes:\n      - ./data:/data\n"
        )
        findings = dependency_report(inspect_compose(self.source))
        self.assertIn("web: uses env_file", findings)
        self.assertIn("web: uses volumes", findings)
        target = self.root / "stage" / "requires-review"
        prepare(self.source, target, "Review", "review")
        import json
        report = json.loads((target / "dependencies.json").read_text())
        self.assertTrue(report["requires_review"])

    def test_override_dependency_inventory_is_recorded(self):
        (self.source.parent / "compose.override.yaml").write_text(
            "services:\n  web:\n    volumes:\n      - ./data:/data\n")
        target = self.root / "stage" / "override-dependencies"
        prepare(self.source, target, "Dependency", "dependency")
        import json
        report = json.loads((target / "dependencies.json").read_text())
        self.assertTrue(report["requires_review"])
        self.assertIn("web: uses volumes", report["findings"])

    def test_preflight_missing_override_env_file_blocks(self):
        (self.source.parent / "compose.override.yml").write_text(
            "services:\n  web:\n    env_file: missing-override.env\n")
        result = deployment_preflight(self.source)
        self.assertFalse(result["ready_for_deployment"])
        self.assertTrue(any("missing file" in x for x in result["blockers"]))
        self.assertTrue(result["requires_review"])

    def test_preflight_override_partial_document_without_services_allowed(self):
        (self.source.parent / "compose.override.yml").write_text(
            "networks:\n  shared:\n    external: true\n")
        result = deployment_preflight(self.source)
        self.assertEqual(result["blockers"], [])
        self.assertFalse(result["requires_review"])

    def test_import_rejects_invalid_override_yaml(self):
        (self.source.parent / "compose.restore.yaml").write_text("services: [\n")
        target = self.root / "stage" / "bad-override"
        with self.assertRaises(ManifestError):
            prepare(self.source, target, "Bad", "bad")
        self.assertFalse(target.exists())

    def test_import_rejects_nonmapping_override_services(self):
        (self.source.parent / "compose.override.yaml").write_text(
            "services:\n  - not-a-mapping\n")
        target = self.root / "stage" / "invalid-override"
        with self.assertRaises(ManifestError):
            prepare(self.source, target, "Invalid", "invalid")
        self.assertFalse(target.exists())

    def test_preflight_simple_compose(self):
        result = deployment_preflight(self.source)
        self.assertEqual(result["blockers"], [])
        self.assertFalse(result["requires_review"])
        self.assertEqual(result["docker_compose_validation"], "NOT_RUN")

    def test_preflight_missing_env_file(self):
        self.source.write_text(
            "services:\n  web:\n    image: example/web:1\n    env_file: missing.env\n"
        )
        result = deployment_preflight(self.source)
        self.assertFalse(result["ready_for_deployment"])
        self.assertTrue(any("missing file" in x for x in result["blockers"]))

    def test_preflight_existing_env_file_still_requires_review(self):
        (self.source.parent / ".env").write_text("EXAMPLE=1\n")
        self.source.write_text(
            "services:\n  web:\n    image: example/web:1\n    env_file: .env\n"
        )
        result = deployment_preflight(self.source)
        self.assertEqual(result["blockers"], [])
        self.assertTrue(result["requires_review"])
        self.assertFalse(result["ready_for_deployment"])

    def test_preflight_missing_build_context(self):
        self.source.write_text(
            "services:\n  web:\n    build: ./does-not-exist\n"
        )
        result = deployment_preflight(self.source)
        self.assertTrue(any("missing build context" in x for x in result["blockers"]))

    def test_prepare_headless(self):
        target = self.root / "stage" / "worker"
        manifest = prepare(self.source, target, "Worker", "worker")
        self.assertFalse(manifest["web"]["enabled"])

    def test_existing_destination_is_never_overwritten(self):
        target = self.root / "stage" / "existing"
        target.mkdir()
        (target / "important.txt").write_text("unchanged")
        with self.assertRaises(ManifestError):
            prepare(self.source, target, "App", "app")
        self.assertEqual((target / "important.txt").read_text(), "unchanged")

    def test_unknown_service_leaves_no_stage(self):
        target = self.root / "stage" / "invalid"
        with self.assertRaises(ManifestError):
            prepare(self.source, target, "Invalid", "invalid", "missing", 8080)
        self.assertFalse(target.exists())

    def test_bad_port_leaves_no_stage(self):
        target = self.root / "stage" / "invalid"
        with self.assertRaises(ManifestError):
            prepare(self.source, target, "Invalid", "invalid", "web", 99999)
        self.assertFalse(target.exists())

    def test_invalid_yaml(self):
        self.source.write_text("services: [\n")
        with self.assertRaises(ManifestError):
            inspect_compose(self.source)

    def test_missing_services(self):
        self.source.write_text("name: unused\n")
        with self.assertRaises(ManifestError):
            inspect_compose(self.source)

    def test_symlink_source(self):
        link = self.root / "source" / "linked.yaml"
        link.symlink_to(self.source)
        with self.assertRaises(ManifestError):
            inspect_compose(link)


if __name__ == "__main__":
    unittest.main()
