"""Pure static AutoKuma monitor generation tests."""
import copy
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from app_generate_autokuma import build_autokuma_monitor, render_autokuma_monitor
from app_manifest import ManifestError


def manifest(enabled=True, web=True, name="Website"):
    return {
        "schema_version": 1,
        "app": {"name": name, "slug": "website"},
        "source": {"type": "compose", "file": "compose.yaml"},
        "web": ({"enabled": True, "service": "app", "port": 8080,
                 "subdomain": "website"} if web else {"enabled": False}),
        "integrations": {"kuma": enabled},
    }


class AutoKumaGeneratorTests(unittest.TestCase):
    def test_exact_approved_http_monitor(self):
        self.assertEqual(build_autokuma_monitor(manifest(), "example.org"), {
            "type": "http",
            "name": "Website",
            "url": "https://website.example.org",
            "interval": 60,
            "max_retries": 2,
            "maxredirects": 0,
            "active": False,
            "accepted_statuscodes": ["200-399", "401", "403"],
            "description": "melSanKel: HTTPS domain.",
        })

    def test_json_roundtrip(self):
        content = render_autokuma_monitor(manifest(), "example.org")
        self.assertEqual(json.loads(content),
                         build_autokuma_monitor(manifest(), "example.org"))
        self.assertTrue(content.endswith("\n"))

    def test_deterministic_output(self):
        self.assertEqual(render_autokuma_monitor(manifest(), "example.org"),
                         render_autokuma_monitor(manifest(), "example.org"))

    def test_display_name_and_domain(self):
        m = build_autokuma_monitor(manifest(name="Portal"), "lab.duckdns.org")
        self.assertEqual(m["name"], "Portal")
        self.assertEqual(m["url"], "https://website.lab.duckdns.org")

    def test_unicode_name(self):
        self.assertIn("Živa aplikacija",
                      render_autokuma_monitor(
                          manifest(name="Živa aplikacija"), "example.org"))

    def test_monitor_is_inactive(self):
        self.assertIs(build_autokuma_monitor(manifest(), "example.org")["active"], False)

    def test_no_input_mutation(self):
        m = manifest()
        before = copy.deepcopy(m)
        build_autokuma_monitor(m, "example.org")
        self.assertEqual(m, before)

    def test_returns_independent_status_arrays(self):
        first = build_autokuma_monitor(manifest(), "example.org")
        first["accepted_statuscodes"].clear()
        other = build_autokuma_monitor(manifest(), "example.org")
        self.assertEqual(other["accepted_statuscodes"], ["200-399", "401", "403"])

    def test_disabled_kuma_rejected(self):
        with self.assertRaises(ManifestError):
            build_autokuma_monitor(manifest(False), "example.org")

    def test_headless_not_assumed_to_be_http(self):
        with self.assertRaises(ManifestError):
            build_autokuma_monitor(manifest(web=False), "example.org")

    def test_invalid_manifest_rejected(self):
        with self.assertRaises(ManifestError):
            build_autokuma_monitor({}, "example.org")

    def test_bad_domain_rejected(self):
        with self.assertRaises(ManifestError):
            build_autokuma_monitor(manifest(), "not a domain")

    def test_empty_domain_rejected(self):
        with self.assertRaises(ManifestError):
            build_autokuma_monitor(manifest(), "")

    def test_no_file_or_docker_calls(self):
        with patch("builtins.open", side_effect=AssertionError("opened file")), \
             patch("os.open", side_effect=AssertionError("opened file")), \
             patch("subprocess.run", side_effect=AssertionError("called Docker")):
            self.assertIn('"active": false',
                          render_autokuma_monitor(manifest(), "example.org"))


if __name__ == "__main__":
    unittest.main()
