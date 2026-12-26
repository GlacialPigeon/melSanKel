"""User app lifecycle notifications: exact approved text, no unrelated alerts."""
from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import app_lifecycle_notifications as lifecycle
from app_manifest import registry_entry, validate_manifest
from cli import base as cli_base
from cli import main as cli_main
from cli import services as cli_services


def manifest(*, name="Website", slug="website", notifications=True):
    return validate_manifest({
        "schema_version": 1,
        "app": {"name": name, "slug": slug},
        "source": {"type": "compose", "file": "compose.yaml"},
        "web": {"enabled": True, "service": "app",
                "port": 8080, "subdomain": slug},
        "integrations": {"notifications": notifications},
    })


class LifecycleNotificationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "_lab").mkdir()
        self.records = []
        self.set_user_apps()

    def set_user_apps(self, *, deployment="deployed", enabled=True, name="Website"):
        doc = manifest(name=name, notifications=enabled)
        entry = registry_entry(doc, "example.org")
        entry["deployment"] = deployment
        self.records = [{"manifest": doc, "entry": entry}]
        (self.root / "_lab" / "user-apps.json").write_text(json.dumps(self.records))

    def run_action(self, operation, *, before=False, after=True, failure=None):
        states = iter((before, after))
        status = Mock(side_effect=lambda slug: next(states))
        if failure:
            action = Mock(side_effect=failure)
        else:
            action = Mock(return_value="original-result")
        sends = Mock()
        result = lifecycle.run_command(
            self.root, "website", operation, action, status, notifier=sends)
        return result, action, status, sends

    def test_started_notification_has_exact_approved_text(self):
        result, action, status, sends = self.run_action("start")
        self.assertEqual(result, "original-result")
        action.assert_called_once_with("website")
        self.assertEqual(status.call_count, 2)
        sends.assert_called_once_with(
            "info", "Started: Website", "Application started successfully.",
            strict=False)

    def test_stopped_notification_has_exact_approved_text(self):
        _, _, _, sends = self.run_action("stop", before=True, after=False)
        sends.assert_called_once_with(
            "info", "Stopped: Website", "Application stopped successfully.",
            strict=False)

    def test_restarted_notification_has_exact_approved_text(self):
        _, _, _, sends = self.run_action("restart", before=True, after=True)
        sends.assert_called_once_with(
            "info", "Restarted: Website", "Application restarted successfully.",
            strict=False)

    def test_repeated_start_does_not_notify(self):
        _, _, _, sends = self.run_action("start", before=True, after=True)
        sends.assert_not_called()

    def test_repeated_stop_does_not_notify(self):
        _, _, _, sends = self.run_action("stop", before=False, after=False)
        sends.assert_not_called()

    def test_failed_start_does_not_notify(self):
        sender = Mock()
        command = Mock(side_effect=RuntimeError("Docker operation failed"))
        with self.assertRaisesRegex(RuntimeError, "Docker operation failed"):
            lifecycle.run_command(self.root, "website", "start", command,
                                  Mock(return_value=False), notifier=sender)
        sender.assert_not_called()

    def test_failed_stop_does_not_notify(self):
        sender = Mock()
        command = Mock(side_effect=RuntimeError("Docker operation failed"))
        with self.assertRaises(RuntimeError):
            lifecycle.run_command(self.root, "website", "stop", command,
                                  Mock(return_value=True), notifier=sender)
        sender.assert_not_called()

    def test_failed_restart_does_not_notify(self):
        sender = Mock()
        command = Mock(side_effect=SystemExit(2))
        with self.assertRaises(SystemExit):
            lifecycle.run_command(self.root, "website", "restart", command,
                                  Mock(return_value=True), notifier=sender)
        sender.assert_not_called()

    def test_no_notification_for_saved_app(self):
        self.set_user_apps(deployment="saved")
        _, action, status, sender = self.run_action("start")
        action.assert_called_once()
        status.assert_not_called()
        sender.assert_not_called()

    def test_no_notification_for_prepared_app(self):
        self.set_user_apps(deployment="prepared")
        _, _, status, sender = self.run_action("start")
        status.assert_not_called()
        sender.assert_not_called()

    def test_disabled_notifications_do_not_emit(self):
        self.set_user_apps(enabled=False)
        _, _, status, sender = self.run_action("start")
        status.assert_not_called()
        sender.assert_not_called()

    def test_core_service_does_not_emit(self):
        status, sender, action = Mock(), Mock(), Mock(return_value=4)
        result = lifecycle.run_command(
            self.root, "pihole", "start", action, status, notifier=sender)
        self.assertEqual(result, 4)
        status.assert_not_called()
        sender.assert_not_called()

    def test_missing_registry_still_runs_original_command(self):
        (self.root / "_lab" / "user-apps.json").unlink()
        action = Mock(return_value="ok")
        status, sender = Mock(), Mock()
        self.assertEqual(
            lifecycle.run_command(self.root, "website", "stop",
                                  action, status, notifier=sender), "ok")
        action.assert_called_once_with("website")
        status.assert_not_called()
        sender.assert_not_called()

    def test_broken_registry_does_not_block_original_command(self):
        (self.root / "_lab" / "user-apps.json").write_text("{broken")
        action = Mock(return_value="done")
        status, sender = Mock(), Mock()
        self.assertEqual(lifecycle.run_command(
            self.root, "website", "start", action, status, notifier=sender),
            "done")
        status.assert_not_called()
        sender.assert_not_called()

    def test_sender_error_does_not_fail_successful_command(self):
        calls = iter((False, True))
        self.assertEqual(lifecycle.run_command(
            self.root, "website", "start", Mock(return_value="worked"),
            lambda slug: next(calls),
            notifier=Mock(side_effect=RuntimeError("ntfy unavailable"))),
            "worked")

    def test_status_probe_error_does_not_block_command(self):
        action, sender = Mock(return_value="done"), Mock()
        result = lifecycle.run_command(
            self.root, "website", "start", action,
            Mock(side_effect=RuntimeError("Docker unreachable")),
            notifier=sender)
        self.assertEqual(result, "done")
        sender.assert_not_called()

    def test_ambiguous_status_does_not_notify(self):
        status, sender = Mock(side_effect=[False, None]), Mock()
        lifecycle.run_command(self.root, "website", "start",
                              Mock(), status, notifier=sender)
        sender.assert_not_called()

    def test_restart_without_running_before_does_not_notify(self):
        _, _, _, sender = self.run_action("restart", before=False, after=True)
        sender.assert_not_called()

    def test_restart_without_running_after_does_not_notify(self):
        _, _, _, sender = self.run_action("restart", before=True, after=False)
        sender.assert_not_called()

    def test_start_without_running_after_does_not_notify(self):
        _, _, _, sender = self.run_action("start", before=False, after=False)
        sender.assert_not_called()

    def test_stop_still_running_does_not_notify(self):
        _, _, _, sender = self.run_action("stop", before=True, after=True)
        sender.assert_not_called()

    def test_uses_display_name_from_registry(self):
        self.set_user_apps(name="Customer Portal")
        _, _, _, sender = self.run_action("start")
        sender.assert_called_once_with(
            "info", "Started: Customer Portal", "Application started successfully.",
            strict=False)

    def test_unknown_operation_rejected_without_execution(self):
        command = Mock()
        with self.assertRaises(ValueError):
            lifecycle.run_command(self.root, "website", "deploy",
                                  command, Mock(), notifier=Mock())
        command.assert_not_called()

    def test_no_mutation_to_registry_or_monitor_state(self):
        state = self.root / "_lab" / "user-apps.json"
        content = state.read_bytes()
        sender = Mock()
        lifecycle.run_command(self.root, "website", "start",
                              Mock(), Mock(side_effect=[False, True]),
                              notifier=sender)
        self.assertEqual(state.read_bytes(), content)
        self.assertEqual(sorted(p.name for p in (self.root / "_lab").iterdir()),
                         ["user-apps.json"])

    def test_cli_start_routes_through_lifecycle_module(self):
        with patch.object(sys, "argv", ["mlsk", "start", "website"]), \
             patch.object(cli_base, "apply_runtime"), \
             patch.object(cli_base, "require_deployed"), \
             patch.object(cli_services, "start") as start, \
             patch.object(cli_services, "is_running") as running, \
             patch.object(lifecycle, "run_command") as execute, \
             contextlib.redirect_stdout(io.StringIO()):
            cli_main.main()
        execute.assert_called_once_with(cli_base.ROOT, "website", "start",
                                        start, running)

    def test_cli_stop_routes_through_lifecycle_module(self):
        with patch.object(sys, "argv", ["mlsk", "stop", "website"]), \
             patch.object(cli_base, "apply_runtime"), \
             patch.object(cli_base, "require_deployed"), \
             patch.object(cli_services, "stop") as stop, \
             patch.object(cli_services, "is_running") as running, \
             patch.object(lifecycle, "run_command") as execute, \
             contextlib.redirect_stdout(io.StringIO()):
            cli_main.main()
        execute.assert_called_once_with(cli_base.ROOT, "website", "stop",
                                        stop, running)

    def test_cli_restart_routes_through_lifecycle_module(self):
        with patch.object(sys, "argv", ["mlsk", "restart", "website"]), \
             patch.object(cli_base, "apply_runtime"), \
             patch.object(cli_base, "require_deployed"), \
             patch.object(cli_services, "restart") as restart, \
             patch.object(cli_services, "is_running") as running, \
             patch.object(lifecycle, "run_command") as execute, \
             contextlib.redirect_stdout(io.StringIO()):
            cli_main.main()
        execute.assert_called_once_with(cli_base.ROOT, "website", "restart",
                                        restart, running)


if __name__ == "__main__":
    unittest.main()
