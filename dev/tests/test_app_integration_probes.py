"""Integration wiring for the existing App Manager batch-check JSON contract."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import app_batch
import app_integration_probes
import app_registry
from cli import base as cli_base
from cli import main as cli_main


def web_manifest(slug: str) -> dict:
    return {
        "schema_version": 1,
        "app": {"slug": slug, "name": slug},
        "source": {"type": "compose", "file": "compose.yaml"},
        "web": {"enabled": True, "service": "app", "port": 8080,
                "subdomain": slug},
    }


class TestIntegrationProbeFactory(unittest.TestCase):
    def test_default_dns_probe_checks_saved_app_readiness(self):
        import app_integration_dns
        self.assertIs(
            app_integration_probes.make_probes.__kwdefaults__["dns_checker"],
            app_integration_dns.pihole_dns_ready_for_saved)

    def test_lazily_checks_npm_once_for_both_probes(self):
        calls = []
        manifest = web_manifest("website")

        def npm_checker(manifest_arg, domain):
            calls.append(("npm", manifest_arg["app"]["slug"], domain))
            return {"npm": True, "https": True}

        def dns_checker(manifest_arg, domain, host, expected):
            calls.append(("dns", manifest_arg["app"]["slug"], domain, host, expected))
            return True

        probes = app_integration_probes.make_probes(
            manifest, "example.org", "192.168.1.9",
            npm_checker=npm_checker, dns_checker=dns_checker)
        self.assertEqual(set(probes), {"npm", "dns", "https"})
        self.assertTrue(probes["npm"]())
        self.assertTrue(probes["https"]())
        self.assertTrue(probes["dns"]())
        self.assertEqual(calls, [
            ("npm", "website", "example.org"),
            ("dns", "website", "example.org", "192.168.1.9", "192.168.1.9"),
        ])

    def test_lookups_are_isolated_per_application(self):
        seen = []
        def check(manifest, domain):
            seen.append(manifest["app"]["slug"])
            return {"npm": manifest["app"]["slug"] == "first", "https": True}
        first = app_integration_probes.make_probes(
            web_manifest("first"), "example.org", "192.168.1.9", npm_checker=check)
        second = app_integration_probes.make_probes(
            web_manifest("second"), "example.org", "192.168.1.9", npm_checker=check)
        self.assertTrue(first["npm"]())
        self.assertFalse(second["npm"]())
        self.assertEqual(seen, ["first", "second"])

    def test_failures_do_not_leak_messages(self):
        def fail(*args):
            raise RuntimeError("private credentials")
        probes = app_integration_probes.make_probes(
            web_manifest("first"), "example.org", "192.168.1.9",
            npm_checker=fail, dns_checker=fail)
        self.assertEqual({key: probe() for key, probe in probes.items()},
                         {"npm": False, "dns": False, "https": False})

    def test_only_exact_true_counts_as_success(self):
        probes = app_integration_probes.make_probes(
            web_manifest("first"), "example.org", "192.168.1.9",
            npm_checker=lambda *args: {"npm": 1, "https": "yes"},
            dns_checker=lambda *args: 1)
        self.assertEqual({key: probe() for key, probe in probes.items()},
                         {"npm": False, "dns": False, "https": False})


class TestBatchProbeWiring(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "_lab").mkdir()
        self.stages = []

    def add(self, slug):
        manifest = web_manifest(slug)
        app_registry.register(self.root, manifest, "example.org",
                              core=[] if not self.stages else None)
        stage = self.root / ("stage-" + slug)
        stage.mkdir()
        (stage / "manifest.json").write_text(json.dumps(manifest))
        (stage / "compose.yaml").write_text("services:\n  app:\n    image: nginx:1.27\n")
        (stage / "dependencies.json").write_text("{}")
        (stage / "README.txt").write_text("No Docker deployment.")
        self.stages.append(stage)

    def ready(self, stage):
        return {"ready": True,
                "slug": stage.name.removeprefix("stage-"),
                "ports": {"ports": [], "available_now": True}}

    def test_approved_three_results_and_existing_json_fields(self):
        self.add("first")
        seen = []
        def make(manifest):
            seen.append(manifest["app"]["slug"])
            return {
                "npm": lambda: True,
                "dns": lambda: False,
                "https": lambda: True,
            }
        report = app_batch.check_batch_infrastructure(
            self.root, self.stages, check=self.ready, probe_factory=make)
        self.assertEqual(seen, ["first"])
        self.assertEqual(list(report), [
            "ready", "applications", "count", "order", "batch_port_conflicts",
            "blockers", "scope", "execution_mode", "rollback_scope",
            "successful_apps_remain_deployed", "integrations_verified",
            "execution_enabled", "integration_checks",
        ])
        self.assertEqual(report["integration_checks"]["first"]["checks"]["npm"], "PASS")
        self.assertEqual(report["integration_checks"]["first"]["checks"]["dns"], "FAIL")
        self.assertEqual(report["integration_checks"]["first"]["checks"]["https"], "PASS")
        for name in ("homepage", "kuma", "notifications", "wud", "backup"):
            self.assertEqual(report["integration_checks"]["first"]["checks"][name],
                             "NOT_CHECKED")
        self.assertIn(
            {"slug": "first", "reason": "dns: integration preflight not verified"},
            report["blockers"])
        self.assertFalse(report["ready"])
        self.assertFalse(report["integrations_verified"])
        self.assertFalse(report["execution_enabled"])
        self.assertFalse((self.root / "first").exists())

    def test_two_apps_get_independent_manifest_specific_probes(self):
        self.add("first")
        self.add("second")
        def make(manifest):
            slug = manifest["app"]["slug"]
            return {"npm": lambda: slug == "first",
                    "dns": lambda: True,
                    "https": lambda: True}
        report = app_batch.check_batch_infrastructure(
            self.root, self.stages, check=self.ready, probe_factory=make)
        self.assertEqual(report["order"], ["first", "second"])
        self.assertEqual(report["integration_checks"]["first"]["checks"]["npm"], "PASS")
        self.assertEqual(report["integration_checks"]["second"]["checks"]["npm"], "FAIL")
        self.assertFalse(report["execution_enabled"])
        self.assertFalse((self.root / "first").exists())
        self.assertFalse((self.root / "second").exists())

    def test_factory_failure_is_fail_closed_and_redacted(self):
        self.add("first")
        def fail(manifest):
            raise RuntimeError("secret credentials")
        report = app_batch.check_batch_infrastructure(
            self.root, self.stages, check=self.ready, probe_factory=fail)
        checks = report["integration_checks"]["first"]["checks"]
        self.assertEqual({x: checks[x] for x in ("npm", "dns", "https")},
                         {"npm": "FAIL", "dns": "FAIL", "https": "FAIL"})
        self.assertNotIn("secret credentials", str(report))
        self.assertFalse(report["execution_enabled"])


class TestCliBatchCheckWiring(unittest.TestCase):
    def test_cli_uses_per_manifest_probes_without_changing_json(self):
        with patch.object(sys, "argv",
                          ["mlsk", "internal", "app-tools", "batch-check", "--stage", "/tmp/example"]), \
             patch.object(cli_base, "apply_runtime") as runtime, \
             patch.object(cli_base, "ROOT", Path("/tmp/stacks")), \
             patch.object(cli_base, "DOMAIN", "example.org"), \
             patch.object(cli_base, "HOST", "192.168.1.9"), \
             patch.object(app_batch, "check_batch_infrastructure") as checker, \
             contextlib.redirect_stdout(io.StringIO()) as output:
            checker.return_value = {
                "ready": False, "integrations_verified": False,
                "execution_enabled": False, "integration_checks": {},
            }
            with self.assertRaises(SystemExit) as stopped:
                cli_main.main()
        self.assertEqual(stopped.exception.code, 2)
        runtime.assert_called_once_with()
        args, kwargs = checker.call_args
        self.assertEqual(args, (Path("/tmp/stacks"), [Path("/tmp/example")]))
        self.assertEqual(set(kwargs), {"probe_factory_with_stage"})
        manifest = web_manifest("website")
        with patch.object(cli_base, "DOMAIN", "example.org"), \
             patch.object(cli_base, "HOST", "192.168.1.9"), \
             patch.object(app_integration_probes, "make_probes") as factory:
            kwargs["probe_factory_with_stage"](manifest, Path("/tmp/example"))
            factory.assert_called_once_with(
                manifest, "example.org", "192.168.1.9",
                stacks=Path("/tmp/stacks"),
                staged_compose=Path("/tmp/example/compose.yaml"))
        self.assertEqual(json.loads(output.getvalue()), checker.return_value)


if __name__ == "__main__":
    unittest.main()
