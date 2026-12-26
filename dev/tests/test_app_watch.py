"""`mlsk watch`: applications without an Uptime Kuma monitor."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import app_intent
import watch
import watch_settings


class FakeHost(watch.Host):
    def __init__(self, root, ps="id1\n", inspect=("running|0|\n", 0), docker_code=0):
        super().__init__(root)
        self.ps, self.inspect, self.docker_code = ps, inspect, docker_code
        self.calls = []

    def run(self, args, timeout=20):
        self.calls.append(args)
        if args[:2] == ["docker", "ps"]:
            return self.docker_code, self.ps
        return self.inspect[1], self.inspect[0]


class AppsCheckTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "_lab").mkdir()
        self.write([self.app()])
        app_intent.set_running(self.root, "worker", True)

    def app(self, **kw):
        entry = {"slug": "worker", "name": "Worker", "url": "", "deployment": "deployed",
                 "integrations": {"kuma": False}}
        entry.update(kw)
        return entry

    def write(self, apps):
        (self.root / "_lab/apps.json").write_text(json.dumps(apps))

    def check(self, **kw):
        host = FakeHost(self.root, **kw)
        ctx = watch.Context(host, watch_settings.load(self.root), {}, 1000.0, readonly=True)
        return watch.check_apps(ctx)[0], host

    def test_a_healthy_headless_application_is_ok(self):
        reading, host = self.check()
        self.assertEqual((reading.state, reading.group), ("ok", "apps"))
        self.assertIn("label=com.docker.compose.project=mlsk-worker", host.calls[0])

    def test_problems_are_reported_with_the_application_name(self):
        for out, expected in (("restarting|0|\n", "Worker: restarting"), ("exited|1|\n", "Worker: exited"),
                              ("running|0|unhealthy\n", "Worker: unhealthy"), ("dead|0|\n", "Worker: dead")):
            reading, _ = self.check(inspect=(out, 0))
            self.assertEqual(reading.state, "warning")
            self.assertIn(expected, reading.detail)

    def test_a_job_that_finished_normally_is_not_a_problem(self):
        reading, _ = self.check(inspect=("running|0|\nexited|0|\n", 0))
        self.assertEqual(reading.state, "ok")

    def test_missing_containers_are_reported(self):
        reading, _ = self.check(ps="")
        self.assertEqual(reading.state, "warning")
        self.assertIn("containers are missing", reading.detail)

    def test_an_application_that_was_stopped_on_purpose_is_ignored(self):
        app_intent.set_running(self.root, "worker", False)
        reading, host = self.check()
        self.assertEqual(reading.state, "skipped")
        self.assertEqual(host.calls, [])

    def test_applications_with_a_monitor_are_left_to_uptime_kuma(self):
        self.write([self.app(url="https://worker.example.org", integrations={"kuma": True})])
        reading, host = self.check()
        self.assertEqual(reading.state, "skipped")
        self.assertEqual(host.calls, [])

    def test_a_web_application_without_kuma_is_watched_here(self):
        self.write([self.app(url="https://worker.example.org", integrations={"kuma": False})])
        self.assertEqual(self.check()[0].state, "ok")

    def test_core_and_undeployed_applications_are_ignored(self):
        self.write([{"slug": "pihole", "name": "Pi-hole", "always": True, "url": ""},
                    self.app(deployment="prepared")])
        self.assertEqual(self.check()[0].state, "skipped")

    def test_unreadable_docker_or_registry_is_skipped_not_an_alert(self):
        self.assertEqual(self.check(docker_code=1)[0].state, "skipped")
        (self.root / "_lab/apps.json").write_text("{broken")
        self.assertEqual(self.check()[0].state, "skipped")

    def test_the_alert_text_and_recovery_are_defined(self):
        reading = watch.Reading("apps", "apps", "Applications", "warning", "x")
        self.assertEqual(reading.title("warning"), "An application is not healthy")
        self.assertEqual(reading.title("recovery"), "Applications are healthy again")

    def test_the_check_is_part_of_every_run(self):
        self.assertIn(watch.check_apps, watch.CHECKS)


class IntentTests(unittest.TestCase):
    def test_intent_is_stored_privately_and_only_true_values_count(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.assertFalse(app_intent.wanted(root, "a"))
            app_intent.set_running(root, "a", True)
            self.assertTrue(app_intent.wanted(root, "a"))
            self.assertEqual((root / "_lab/app-intent.json").stat().st_mode & 0o777, 0o600)
            (root / "_lab/app-intent.json").write_text('{"a": "yes", "b": true}')
            self.assertEqual((app_intent.wanted(root, "a"), app_intent.wanted(root, "b")), (False, True))
            app_intent.set_running(root, "b", False)
            self.assertFalse(app_intent.wanted(root, "b"))
            (root / "_lab/app-intent.json").write_text("{broken")
            self.assertFalse(app_intent.wanted(root, "a"))


if __name__ == "__main__":
    unittest.main()
