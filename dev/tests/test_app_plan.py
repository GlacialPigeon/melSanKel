"""Read-only app integration plan regression tests."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from app_plan import plan


def web():
    return {
        "schema_version": 1,
        "app": {"name": "Demo", "slug": "demo"},
        "source": {"type": "compose", "file": "compose.yaml"},
        "web": {"enabled": True, "service": "web", "port": 8080, "subdomain": "demo"},
    }


class TestPlan(unittest.TestCase):
    def test_web_infrastructure(self):
        result = plan(web(), "example.duckdns.org")
        actions = {a["component"]: a for a in result["actions"]}
        self.assertEqual(result["mode"], "plan_only")
        self.assertEqual(result["url"], "https://demo.example.duckdns.org")
        self.assertEqual(actions["npm"]["upstream_port"], 8080)
        self.assertEqual(actions["npm"]["access"], "private")
        self.assertFalse(actions["certificate"]["request_new_certificate"])
        self.assertFalse(actions["autokuma"]["active"])
        self.assertFalse(actions["wud"]["automatic_updates"])
        self.assertFalse(actions["backup"]["include_unverified_paths"])

    def test_headless_has_no_proxy_or_cert(self):
        doc = web()
        doc["web"] = {"enabled": False}
        result = plan(doc, "example.duckdns.org")
        actions = {a["component"]: a for a in result["actions"]}
        self.assertNotIn("npm", actions)
        self.assertNotIn("pihole", actions)
        self.assertNotIn("certificate", actions)
        self.assertEqual(actions["autokuma"]["action"], "container_monitor")

    def test_opt_out_does_not_create_disabled_integrations(self):
        doc = web()
        doc["integrations"] = {"homepage": False, "kuma": False, "backup": False,
                               "wud": False, "notifications": False}
        actions = {a["component"] for a in plan(doc, "example.duckdns.org")["actions"]}
        for disabled in ("homepage", "autokuma", "backup", "wud", "notifications"):
            self.assertNotIn(disabled, actions)

    def test_plan_does_not_mutate_manifest(self):
        original = web()
        plan(original, "example.duckdns.org")
        self.assertNotIn("integrations", original)


if __name__ == "__main__":
    unittest.main()
