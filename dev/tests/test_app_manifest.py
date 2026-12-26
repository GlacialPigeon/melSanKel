"""Regression tests for the generic, application-independent manifest."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from app_manifest import ManifestError, registry_entry, validate_manifest


def sample():
    return {
        "schema_version": 1,
        "app": {"name": "Sample", "slug": "sample"},
        "source": {"type": "compose", "file": "compose.yaml"},
        "web": {"enabled": True, "service": "server", "port": 8080, "subdomain": "sample"},
    }


class TestManifest(unittest.TestCase):
    def test_web_defaults(self):
        result = validate_manifest(sample())
        self.assertTrue(all(result["integrations"].values()))
        self.assertEqual(registry_entry(result, "example.duckdns.org")["url"],
                         "https://sample.example.duckdns.org")

    def test_headless_defaults(self):
        doc = sample()
        doc["web"] = {"enabled": False}
        result = validate_manifest(doc)
        self.assertFalse(result["integrations"]["npm"])
        self.assertFalse(result["integrations"]["homepage"])
        self.assertTrue(result["integrations"]["wud"])
        self.assertEqual(registry_entry(result, "example.duckdns.org")["url"], "")

    def test_no_app_specific_rules(self):
        for slug in ("gitea", "mealie", "miniflux", "paperless-ngx", "my-custom-app"):
            doc = sample()
            doc["app"]["slug"] = slug
            self.assertEqual(validate_manifest(doc)["app"]["slug"], slug)

    def test_reject_unsafe_slugs(self):
        for slug in ("../bad", "Bad", "a--b", "x/y", "bad ", "a.b"):
            doc = sample()
            doc["app"]["slug"] = slug
            with self.subTest(slug=slug), self.assertRaises(ManifestError):
                validate_manifest(doc)

    def test_reject_unsafe_source_paths(self):
        for path in ("/etc/passwd", "../compose.yaml", ".hidden.yaml", "dir/../compose.yaml", "compose.txt", "dir\\compose.yaml"):
            doc = sample()
            doc["source"]["file"] = path
            with self.subTest(path=path), self.assertRaises(ManifestError):
                validate_manifest(doc)

    def test_reject_invalid_ports(self):
        for port in (0, 65536, "8080", True, -1):
            doc = sample()
            doc["web"]["port"] = port
            with self.subTest(port=port), self.assertRaises(ManifestError):
                validate_manifest(doc)

    def test_reject_inconsistent_integrations(self):
        doc = sample()
        doc["integrations"] = {"npm": False, "https": True}
        with self.assertRaises(ManifestError):
            validate_manifest(doc)

    def test_explicit_headless_web_integration_rejected(self):
        doc = sample()
        doc["web"] = {"enabled": False}
        doc["integrations"] = {"homepage": True}
        with self.assertRaises(ManifestError):
            validate_manifest(doc)

    def test_reject_unknown_fields(self):
        doc = sample()
        doc["mystery"] = True
        with self.assertRaises(ManifestError):
            validate_manifest(doc)

    def test_optional_dependencies_preserve_legacy_manifest_shape(self):
        original = sample()
        self.assertNotIn("dependencies", validate_manifest(original))
        original["dependencies"] = ["database", "cache"]
        self.assertEqual(validate_manifest(original)["dependencies"],
                         ["database", "cache"])

    def test_invalid_cross_project_dependencies_are_refused(self):
        for dependencies in (["sample"], ["cache", "cache"],
                             ["Bad"], ["../unsafe"], "database",
                             [123], [""], list(range(65))):
            doc = sample()
            doc["dependencies"] = dependencies
            with self.subTest(dependencies=dependencies), self.assertRaises(ManifestError):
                validate_manifest(doc)

    def test_no_mutation(self):
        doc = sample()
        validate_manifest(doc)
        self.assertNotIn("integrations", doc)
        self.assertNotIn("group", doc["app"])


if __name__ == "__main__":
    unittest.main()
