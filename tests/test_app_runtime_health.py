"""User-app health checks reuse notifications.health_snapshot.

The fixtures deliberately omit container_name, as Docker Compose allows.
No Docker daemon, network service or real notification is contacted.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import notifications


class TestAppNotificationHealth(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "_lab").mkdir()
        (self.root / "app-demo").mkdir()
        self.set_apps("deployed")

    def set_apps(self, deployment, always=False):
        (self.root / "_lab" / "apps.json").write_text(json.dumps([
            {"slug": "app-demo", "always": always, "deployment": deployment},
        ]))

    def snapshot(self, runs, items=()):
        with patch.object(notifications, "root", return_value=self.root), \
             patch.object(notifications.shutil, "disk_usage", return_value=SimpleNamespace(free=80, total=100)), \
             patch.object(notifications.subprocess, "run", side_effect=runs), \
             patch.object(notifications, "_docker_json", return_value=list(items)) as inspect:
            return notifications.health_snapshot(), inspect

    def effective(self, **service):
        body = {"image": "nginx:alpine", **service}
        return SimpleNamespace(stdout=json.dumps({"services": {"web": body}}))

    def want(self, running=True):
        import app_intent
        app_intent.set_running(self.root, "app-demo", running)

    def item(self, running=True, health=None, project="mlsk-app-demo"):
        return {"Name": "/mlsk-app-demo-web-1",
                "Config": {"Labels": {"com.docker.compose.project": project,
                                      "com.docker.compose.service": "web"}},
                "State": {"Running": running, "Status": "running" if running else "exited", "Health": health},
                "RestartCount": 2}

    def test_an_application_nobody_started_is_not_expected_to_run(self):
        result, inspect = self.snapshot([SimpleNamespace(stdout="")])
        self.assertNotIn("service-app-demo/web", result)
        inspect.assert_not_called()

    def test_an_application_stopped_on_purpose_is_not_reported(self):
        self.want(True)
        self.want(False)
        result, _ = self.snapshot([SimpleNamespace(stdout="")])
        self.assertNotIn("service-app-demo/web", result)

    def test_a_prepared_application_is_never_expected_to_run(self):
        self.set_apps("prepared")
        self.want(True)
        result, _ = self.snapshot([SimpleNamespace(stdout="")])
        self.assertNotIn("service-app-demo/web", result)

    def test_compose_labels_identify_user_service_without_container_name(self):
        self.want(True)
        result, _ = self.snapshot([SimpleNamespace(stdout=""), SimpleNamespace(stdout="container-id\n"),
                                   self.effective()], [self.item()])
        self.assertEqual(result["service-app-demo/web"][0], "ok")
        self.assertEqual(result["restarts-app-demo/web"], ("counter", "2"))

    def test_the_project_is_looked_up_by_its_melsankel_name(self):
        self.want(True)
        runs = [SimpleNamespace(stdout=""), SimpleNamespace(stdout="id\n"), self.effective()]
        calls = []
        with patch.object(notifications, "root", return_value=self.root), \
             patch.object(notifications.shutil, "disk_usage", return_value=SimpleNamespace(free=80, total=100)), \
             patch.object(notifications.subprocess, "run", side_effect=lambda argv, **kw: calls.append(argv) or runs.pop(0)), \
             patch.object(notifications, "_docker_json", return_value=[self.item()]):
            notifications.health_snapshot()
        self.assertIn("label=com.docker.compose.project=mlsk-app-demo", calls[1])
        self.assertEqual(calls[2][calls[2].index("--project-name") + 1], "mlsk-app-demo")

    def test_a_wanted_application_that_is_down_or_missing_is_a_warning(self):
        self.want(True)
        down, _ = self.snapshot([SimpleNamespace(stdout=""), SimpleNamespace(stdout="id\n"),
                                 self.effective()], [self.item(running=False)])
        self.assertEqual(down["service-app-demo/web"][0], "warning")
        gone, _ = self.snapshot([SimpleNamespace(stdout=""), SimpleNamespace(stdout=""), self.effective()])
        self.assertEqual(gone["service-app-demo/web"], ("warning", "container is missing"))

    def test_headless_application_without_any_monitor_is_still_watched(self):
        self.want(True)
        self.assertFalse((self.root / "autokuma").exists())
        result, _ = self.snapshot([SimpleNamespace(stdout=""), SimpleNamespace(stdout="id\n"),
                                   self.effective()], [self.item(health={"Status": "unhealthy"})])
        self.assertEqual(result["service-app-demo/web"][0], "warning")

    def test_profile_services_are_not_expected(self):
        self.want(True)
        result, _ = self.snapshot([SimpleNamespace(stdout=""), SimpleNamespace(stdout=""),
                                   self.effective(profiles=["debug"])])
        self.assertNotIn("service-app-demo/web", result)


if __name__ == "__main__":
    unittest.main()
