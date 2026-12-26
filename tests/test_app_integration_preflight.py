"""Fail-closed integration preflight tests, no network or Docker."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from app_integration_preflight import check_integrations


def manifest():
    return {"schema_version": 1,
            "app": {"name": "Worker", "slug": "worker"},
            "source": {"type": "compose", "file": "compose.yaml"},
            "web": {"enabled": False}}


class TestIntegrationPreflight(unittest.TestCase):
    def test_missing_probes_block(self):
        result = check_integrations(manifest())
        self.assertFalse(result["ready"])
        self.assertEqual(result["checks"]["backup"], "NOT_CHECKED")
        self.assertTrue(result["read_only"])

    def test_enabled_probes_must_explicitly_return_true(self):
        probes = {"kuma": lambda: True, "notifications": lambda: None,
                  "wud": lambda: True, "backup": lambda: True}
        result = check_integrations(manifest(), probes)
        self.assertFalse(result["ready"])
        self.assertEqual(result["checks"]["notifications"], "FAIL")

    def test_disabled_integrations_require_no_probe(self):
        doc = manifest()
        doc["integrations"] = {"kuma": False, "notifications": False,
                               "wud": False, "backup": False}
        result = check_integrations(doc)
        self.assertTrue(result["ready"])
        self.assertEqual(result["checks"], {})

    def test_probe_exception_blocks_without_leaking_details(self):
        def crash():
            raise RuntimeError("secret detail")
        result = check_integrations(manifest(), {"backup": crash})
        self.assertFalse(result["ready"])
        self.assertNotIn("secret detail", str(result))


if __name__ == "__main__":
    unittest.main()
