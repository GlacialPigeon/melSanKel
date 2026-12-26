"""Offline image import tests - no Docker daemon or network required."""
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from app_image import prepare_image, validate_image_ref
from app_manifest import ManifestError


class TestAppImage(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_image_with_internal_web_port(self):
        stage = self.root / "stage"
        manifest = prepare_image("ghcr.io/example/web:v1.2.3", stage,
                                 "Example", "example", port=8080)
        compose = yaml.safe_load((stage / "compose.yaml").read_text())
        self.assertEqual(compose["services"]["app"]["image"],
                         "ghcr.io/example/web:v1.2.3")
        # The managed layer, not the saved Compose, joins the lab network.
        self.assertNotIn("networks", compose["services"]["app"])
        self.assertNotIn("networks", compose)
        self.assertNotIn("ports", compose["services"]["app"])
        self.assertTrue(manifest["web"]["enabled"])
        self.assertEqual(manifest["web"]["port"], 8080)

    def test_headless_image_does_not_get_proxy_network(self):
        stage = self.root / "stage"
        manifest = prepare_image("busybox:1.36.1", stage, "Worker", "worker")
        compose = yaml.safe_load((stage / "compose.yaml").read_text())
        self.assertNotIn("networks", compose)
        self.assertFalse(manifest["web"]["enabled"])

    def test_bad_or_floating_refs_are_rejected(self):
        for image in ("redis", "redis:latest", "x/../y:v1", "a b:v1",
                      "foo:tag;rm", "https://example.org/app:1", ""):
            with self.subTest(image=image), self.assertRaises(ManifestError):
                validate_image_ref(image)

    def test_invalid_web_port_does_not_create_stage(self):
        stage = self.root / "stage"
        with self.assertRaises(ManifestError):
            prepare_image("nginx:1.27", stage, "Nginx", "nginx", port=True)
        self.assertFalse(stage.exists())

    def test_sha256_digest_accepted(self):
        ref = "ghcr.io/example/app@sha256:" + "a" * 64
        self.assertEqual(validate_image_ref(ref), ref)


if __name__ == "__main__":
    unittest.main()
