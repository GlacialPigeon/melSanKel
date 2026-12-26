"""User applications behave like core services in lists, states and the Telegram bot."""
from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(Path(__file__).parent)]
import app_registry
import catalogue
import final_summary
from cli import base as cli_base
from cli import kuma as cli_kuma
from cli import services as cli_services
from cli import telegram as cli_telegram
from cli import watching as cli_watching
from _sample_config import sample_config

IMAGE = "ghcr.io/example/app:1.2.3"


def manifest(slug):
    return {"schema_version": 1, "app": {"name": slug.title(), "slug": slug},
            "source": {"type": "compose", "file": "compose.yaml"},
            "web": {"enabled": True, "service": "app", "port": 8080, "subdomain": slug}}


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="melsankel-parity-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        catalogue.render(self.root, permissions=False, config=sample_config())
        self.domain = sample_config()["domain"]["name"]
        for slug, state in (("saved", "saved"), ("prepared", "prepared"), ("live", "deployed")):
            app_registry.register(self.root, manifest(slug), self.domain)
            if state != "saved":
                (self.root / slug).mkdir()
                (self.root / slug / "compose.yaml").write_text("services:\n  app:\n    image: " + IMAGE + "\n")
                app_registry.set_deployment(self.root, slug, "prepared")
            if state == "deployed":
                app_registry.set_deployment(self.root, slug, "deployed")
        patcher = patch.object(cli_base, "ROOT", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)


class ListTests(Base):
    def test_list_shows_user_applications_with_their_stage(self):
        out = io.StringIO()
        with patch.object(cli_base, "run", return_value=type("R", (), {"stdout": ""})()), \
                patch.object(final_summary, "service_state", return_value="RUNNING"), \
                contextlib.redirect_stdout(out):
            cli_services.list_services()
        text = out.getvalue()
        self.assertIn("Live", text)
        self.assertRegex(text, r"SAVED\s+Saved")
        self.assertRegex(text, r"PREPARED\s+Prepared")
        self.assertRegex(text, r"RUNNING\s+Live")


class StateTests(Base):
    def entry(self, slug):
        return [a for a in json.loads((self.root / "_lab/apps.json").read_text()) if a["slug"] == slug][0]

    def state_with(self, ps_rows, as_lines=False):
        def run(argv, **kw):
            if "config" in argv:
                out = json.dumps({"services": {"app": {"image": IMAGE}, "job": {"image": IMAGE, "profiles": ["x"]}}})
            else:
                out = "\n".join(json.dumps(r) for r in ps_rows) if as_lines else json.dumps(ps_rows)
            return subprocess.CompletedProcess(argv, 0, stdout=out, stderr="")
        with patch.object(final_summary.subprocess, "run", side_effect=run) as call:
            result = final_summary.service_state(self.root, self.entry("live"), set())
        return result, call

    def test_user_application_state_follows_the_compose_project(self):
        result, call = self.state_with([{"Service": "app", "State": "running", "Health": ""}])
        self.assertEqual(result, "RUNNING")
        argv = call.call_args_list[0].args[0]
        self.assertEqual(argv[argv.index("--project-name") + 1], "mlsk-live")

    def test_states_stopped_unhealthy_and_starting(self):
        self.assertEqual(self.state_with([])[0], "STOPPED")
        self.assertEqual(self.state_with([{"Service": "app", "State": "exited"}])[0], "STOPPED")
        self.assertEqual(self.state_with([{"Service": "app", "State": "running", "Health": "unhealthy"}])[0], "UNHEALTHY")
        self.assertEqual(self.state_with([{"Service": "app", "State": "running", "Health": "starting"}])[0], "NOT READY")

    def test_line_delimited_ps_output_is_understood(self):
        self.assertEqual(self.state_with([{"Service": "app", "State": "running"}], as_lines=True)[0], "RUNNING")


class BotTests(Base):
    def test_bot_lists_and_restarts_only_deployed_user_applications(self):
        with patch.object(cli_watching, "WatchHost"):
            bot = cli_telegram.BotSystem()
        slugs = [slug for slug, _ in bot.core_services()]
        self.assertIn("live", slugs)
        self.assertIn("pihole", slugs)
        self.assertNotIn("saved", slugs)
        self.assertNotIn("prepared", slugs)
        calls = []
        with patch.object(bot, "_mlsk", side_effect=lambda args, timeout: calls.append(args) or (True, "ok")):
            self.assertEqual(bot.run_restart("live")[0], True)
            self.assertEqual(bot.run_restart("prepared"), (False, "There is no such service."))
        self.assertEqual(calls, [["restart", "live"]])

    def test_bot_service_rows_include_deployed_user_applications(self):
        with patch.object(cli_watching, "WatchHost"):
            bot = cli_telegram.BotSystem()
        with patch.object(cli_base, "run", return_value=type("R", (), {"stdout": ""})()), \
                patch.object(final_summary, "service_state", return_value="RUNNING"):
            names = [name for name, _ in bot.services()]
        self.assertIn("Live", names)
        self.assertNotIn("Saved", names)


class IntentTests(Base):
    def test_start_and_stop_record_the_intent_of_user_applications_only(self):
        import app_intent
        entry = [a for a in json.loads((self.root / "_lab/apps.json").read_text()) if a["slug"] == "live"][0]
        cli_services._remember_intent(entry, True)
        self.assertTrue(app_intent.wanted(self.root, "live"))
        cli_services._remember_intent(entry, False)
        self.assertFalse(app_intent.wanted(self.root, "live"))
        core = [a for a in json.loads((self.root / "_lab/apps.json").read_text()) if a["slug"] == "pihole"][0]
        cli_services._remember_intent(core, True)
        self.assertFalse(app_intent.wanted(self.root, "pihole"))
        self.assertFalse((self.root / "_lab/app-intent.json").read_text().count("pihole"))

    def test_start_and_stop_still_take_the_maintenance_lock(self):
        self.assertTrue(hasattr(cli_services.start, "__wrapped__"))
        self.assertTrue(hasattr(cli_services.stop, "__wrapped__"))
        self.assertFalse(hasattr(cli_services._remember_intent, "__wrapped__"))

    def test_stop_forgets_the_intent(self):
        import app_intent
        app_intent.set_running(self.root, "live", True)
        with patch.object(cli_base, "compose"), patch.object(cli_kuma, "monitor"):
            cli_services.stop.__wrapped__("live")
        self.assertFalse(app_intent.wanted(self.root, "live"))


if __name__ == "__main__":
    unittest.main()
