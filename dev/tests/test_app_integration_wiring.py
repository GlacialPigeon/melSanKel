"""Wiring of the four pre-existing read-only probes into batch-check."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import app_batch
import app_integration_probes
import app_registry


def manifest(slug, *, web=True):
    return {
        "schema_version": 1,
        "app": {"slug": slug, "name": slug},
        "source": {"type": "compose", "file": "compose.yaml"},
        "web": ({"enabled": True, "service": "app", "port": 8080,
                 "subdomain": slug} if web else {"enabled": False}),
    }


class TestPreexistingWiring(unittest.TestCase):
    def test_four_existing_probes_are_lazy_and_use_existing_arguments(self):
        m = manifest("portal")
        root = Path("/opt/stacks")
        source = Path("/test/portal/compose.yaml")
        calls = []
        def checked(name, *expected):
            def callback(*received):
                calls.append((name, received))
                self.assertEqual(received, expected)
                return True
            return callback

        probes = app_integration_probes.make_probes(
            m, "example.org", "192.168.1.9",
            stacks=root, staged_compose=source,
            homepage_checker=checked("homepage", m, "example.org", root),
            kuma_checker=checked("kuma", m, "example.org", root),
            notifications_checker=checked("notifications", m, root),
            wud_checker=checked("wud", m, root, source),
        )
        self.assertEqual(calls, [])
        self.assertEqual(
            list(probes),
            ["npm", "dns", "https", "homepage", "kuma", "notifications", "wud"])
        for name in ("homepage", "kuma", "notifications", "wud"):
            self.assertTrue(probes[name]())
        self.assertEqual([x[0] for x in calls],
                         ["homepage", "kuma", "notifications", "wud"])
        self.assertNotIn("backup", probes)

    def test_missing_staged_compose_blocks_wud_without_calling_checker(self):
        checker = Mock(return_value=True)
        probes = app_integration_probes.make_probes(
            manifest("portal"), "example.org", "192.168.1.9",
            stacks=Path("/opt/stacks"), wud_checker=checker)
        self.assertFalse(probes["wud"]())
        checker.assert_not_called()

    def test_nonboolean_and_error_results_fail_closed(self):
        m = manifest("portal")
        def failure(*args):
            raise RuntimeError("private token")
        probes = app_integration_probes.make_probes(
            m, "example.org", "192.168.1.9",
            stacks=Path("/opt/stacks"),
            staged_compose=Path("/example/compose.yaml"),
            homepage_checker=lambda *args: 1,
            kuma_checker=failure,
            notifications_checker=lambda *args: "yes",
            wud_checker=failure)
        result = {key: probes[key]() for key in
                  ("homepage", "kuma", "notifications", "wud")}
        self.assertEqual(result, dict.fromkeys(result, False))
        self.assertNotIn("private token", str(result))

    def test_other_probes_remain_compatible_without_stack_context(self):
        probes = app_integration_probes.make_probes(
            manifest("portal"), "example.org", "192.168.1.9",
            npm_checker=lambda *args: {"npm": True, "https": False},
            dns_checker=lambda *args: True)
        self.assertEqual(list(probes), ["npm", "dns", "https"])
        self.assertTrue(probes["npm"]())
        self.assertFalse(probes["https"]())
        self.assertTrue(probes["dns"]())


class TestStagedBatchConnection(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "_lab").mkdir()
        self.stages = []

    def add(self, slug):
        m = manifest(slug)
        app_registry.register(self.root, m, "example.org",
                              core=[] if not self.stages else None)
        stage = self.root / ("stage-" + slug)
        stage.mkdir()
        (stage / "manifest.json").write_text(json.dumps(m))
        (stage / "compose.yaml").write_text(
            "services:\n  app:\n    image: nginx:1.28\n")
        (stage / "dependencies.json").write_text("{}")
        (stage / "README.txt").write_text("No Docker deployment")
        self.stages.append(stage)
        return stage

    def ready(self, stage):
        return {"ready": True, "slug": stage.name.removeprefix("stage-"),
                "ports": {"ports": [], "available_now": True}}

    def test_each_staged_compose_is_passed_to_its_own_app(self):
        first = self.add("first")
        second = self.add("second")
        seen = []
        def factory(m, stage):
            seen.append((m["app"]["slug"], stage))
            return {
                "npm": lambda: True, "dns": lambda: True,
                "https": lambda: True, "homepage": lambda: True,
                "kuma": lambda: True, "notifications": lambda: True,
                "wud": lambda: True,
            }
        report = app_batch.check_batch_infrastructure(
            self.root, [second, first], check=self.ready,
            probe_factory_with_stage=factory)
        self.assertEqual(seen, [("second", second), ("first", first)])
        self.assertEqual(report["order"], ["second", "first"])
        self.assertEqual(report["integration_checks"]["second"]["checks"]["wud"],
                         "PASS")
        self.assertEqual(report["integration_checks"]["first"]["checks"]["homepage"],
                         "PASS")
        self.assertEqual(report["integration_checks"]["first"]["checks"]["backup"],
                         "NOT_CHECKED")
        self.assertFalse(report["integrations_verified"])
        self.assertFalse(report["ready"])
        self.assertFalse(report["execution_enabled"])
        self.assertFalse((self.root / "first").exists())
        self.assertFalse((self.root / "second").exists())
        self.assertEqual(list(report), [
            "ready", "applications", "count", "order", "batch_port_conflicts",
            "blockers", "scope", "execution_mode", "rollback_scope",
            "successful_apps_remain_deployed", "integrations_verified",
            "execution_enabled", "integration_checks",
        ])

    def test_factory_failure_is_fail_closed_and_redacted(self):
        self.add("first")
        def fail(m, stage):
            raise RuntimeError("PRIVATE CREDENTIALS")
        report = app_batch.check_batch_infrastructure(
            self.root, self.stages, check=self.ready,
            probe_factory_with_stage=fail)
        checks = report["integration_checks"]["first"]["checks"]
        for name in ("npm", "dns", "https", "homepage",
                     "kuma", "notifications", "wud"):
            self.assertEqual(checks[name], "FAIL")
        self.assertEqual(checks["backup"], "NOT_CHECKED")
        self.assertFalse(report["execution_enabled"])
        self.assertNotIn("PRIVATE CREDENTIALS", str(report))

    def test_disabled_integrations_are_not_probed(self):
        self.add("first")
        def factory(m, stage):
            for key in ("npm", "dns", "https", "homepage", "kuma",
                        "notifications", "wud"):
                self.assertTrue(m["integrations"][key])
            return {key: (lambda: True) for key in
                    ("npm", "dns", "https", "homepage", "kuma",
                     "notifications", "wud")}
        report = app_batch.check_batch_infrastructure(
            self.root, self.stages, check=self.ready,
            probe_factory_with_stage=factory)
        self.assertEqual(report["integration_checks"]["first"]["checks"]["backup"],
                         "NOT_CHECKED")


if __name__ == "__main__":
    unittest.main()
