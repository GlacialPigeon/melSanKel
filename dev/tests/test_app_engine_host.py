"""The real machine adapter and the `mlsk app deploy/remove/recover` commands, with Docker and NPM faked."""
from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(Path(__file__).parent)]
import app_engine
from cli import apps as cli_apps
from cli import base as cli_base
from cli import main as cli_main
from cli import proxy as cli_proxy
from cli import services as cli_services
import backup_manager


class Result:
    def __init__(self, stdout=""):
        self.stdout = stdout


class HostTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for target, value in (("ROOT", self.root), ("HOST", "192.168.1.5")):
            patcher = patch.object(cli_base, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.host = cli_services.LabHost()

    def test_containers_are_found_by_the_compose_project_label(self):
        calls = []
        with patch.object(cli_base, "run", side_effect=lambda argv, **kw: calls.append(argv) or Result("a b\n")):
            self.assertEqual(self.host.containers("demo"), ["a", "b"])
        self.assertIn("label=com.docker.compose.project=mlsk-demo", calls[0])
        self.assertIn("-aq", calls[0])

    def test_down_never_removes_volumes_unless_asked(self):
        seen = []
        with patch.object(cli_base, "compose", side_effect=lambda slug, *args, **kw: seen.append(args)):
            self.host.down("demo")
            self.host.down("demo", volumes=True)
        self.assertNotIn("--volumes", seen[0])
        self.assertIn("--volumes", seen[1])

    def test_start_runs_without_taking_the_maintenance_lock_again(self):
        self.assertTrue(hasattr(cli_services.start, "__wrapped__"))
        with patch.object(cli_services.start, "__wrapped__") as inner:
            self.host.start("demo")
        inner.assert_called_once_with("demo", show_address=False)

    def test_dns_resolves_only_to_this_server(self):
        import selftest
        with patch.object(selftest, "dns_query", return_value=["192.168.1.5"]):
            self.assertTrue(self.host.dns_resolves("demo.example.org"))
        with patch.object(selftest, "dns_query", return_value=["10.0.0.1"]):
            self.assertFalse(self.host.dns_resolves("demo.example.org"))
        with patch.object(selftest, "dns_query", side_effect=OSError):
            self.assertFalse(self.host.dns_resolves("demo.example.org"))

    def test_proxy_host_lookup_and_delete(self):
        client = MagicMock()
        client.request.return_value = [{"id": 4, "domain_names": ["demo.example.org"]}]
        with patch.object(cli_services, "is_running", return_value=True), patch.object(cli_proxy, "Npm", return_value=client):
            self.assertEqual(self.host.proxy_host("demo.example.org")["id"], 4)
            self.assertIsNone(self.host.proxy_host("other.example.org"))
            self.host.delete_proxy_host("4")
        client.request.assert_called_with("/nginx/proxy-hosts/4", method="DELETE")

    def test_proxy_lookup_needs_a_running_proxy(self):
        with patch.object(cli_services, "is_running", return_value=False), self.assertRaises(RuntimeError):
            self.host.proxy_host("demo.example.org")

    def test_homepage_state_is_read_from_the_generated_file(self):
        config = self.root / "homepage/config"
        config.mkdir(parents=True)
        self.assertFalse(self.host.homepage_has("demo"))
        (config / ".melsankel-generated.json").write_text(json.dumps({"entries": {"demo": {}}}))
        self.assertTrue(self.host.homepage_has("demo"))


class LastLines(unittest.TestCase):
    """What an application said since its last start: in a restart loop the end of the earlier try stood above the reason (found on the device)."""

    def lines(self, answers):
        asked = []

        def run(args, **options):
            asked.append(args)
            key = "inspect" if args[1] == "inspect" else "since" if "--since" in args else "all"
            return subprocess.CompletedProcess(args, 0, stdout=answers[args[-1]][key])
        with patch.object(cli_base, "run", side_effect=run), patch.object(cli_services.LabHost, "container_names", return_value=list(answers)):
            return cli_services.LabHost().last_lines("demo"), asked

    def test_only_the_last_try(self):
        found, asked = self.lines({"demo-app-1": {"inspect": "2026-12-26T09:18:40.5Z\n", "since": "2026-12-26T09:18:40.6Z Error: no password\n2026-12-26T09:18:40.7Z   POSTGRES_PASSWORD=abc is wrong\n",
                                                  "all": "older"}})
        self.assertEqual(found, ["Error: no password", "  POSTGRES_PASSWORD=<redacted> is wrong"])
        self.assertIn("2026-12-26T09:18:40.5Z", asked[-1])

    def test_a_try_that_has_said_nothing_yet(self):
        found, _ = self.lines({"demo-app-1": {"inspect": "2026-12-26T09:18:40.5Z\n", "since": "", "all": "2026-12-26T09:18:30.1Z Error: the try before\n"}})
        self.assertEqual(found, ["Error: the try before"])

    def test_several_containers_are_named(self):
        found, _ = self.lines({"demo-db-1": {"inspect": "2026-12-26T09:18:40Z", "since": "2026-12-26T09:18:42Z ready\n", "all": ""},
                               "demo-web-1": {"inspect": "2026-12-26T09:18:41Z", "since": "2026-12-26T09:18:41Z no DB_HOST\n", "all": ""}})
        self.assertEqual(found, ["demo-web-1: no DB_HOST", "demo-db-1: ready"])


class CliTests(unittest.TestCase):
    def run_cli(self, *argv):
        out = io.StringIO()
        with patch.object(sys, "argv", ["mlsk", "app", *argv]), patch.object(cli_base, "apply_runtime"), \
                patch.object(cli_base, "require_root"), patch.object(backup_manager, "operation_lock",
                                                                    contextlib.nullcontext), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            cli_main.main()
        return out.getvalue()

    def test_deploy_calls_the_engine_and_prints_the_address(self):
        with patch.object(app_engine, "deploy", return_value={"warnings": ["note"], "address": "https://demo.x"}) as d:
            text = self.run_cli("deploy", "demo")
        self.assertEqual(d.call_args.args[1], "demo")
        self.assertIn("  Open it in the browser:\n\n    https://demo.x\n", text)
        self.assertIn("note", text)

    def test_remove_keeps_data_unless_delete_data_is_given(self):
        entry = {"entry": {"name": "Demo"}}
        with patch.object(app_engine, "_record", return_value=entry), \
                patch.object(app_engine, "remove", return_value={"warnings": [], "deleted": False}) as r:
            text = self.run_cli("remove", "demo")
            self.assertFalse(r.call_args.kwargs["delete_data"])
            self.assertIn("Demo was removed, its folder and data are still there", text)
        with patch.object(app_engine, "_record", return_value=entry), \
                patch.object(app_engine, "remove", return_value={"warnings": [], "deleted": True}) as r:
            text = self.run_cli("remove", "demo", "--delete-data")
            self.assertTrue(r.call_args.kwargs["delete_data"])
            self.assertIn("Demo and all its data are deleted", text)

    def test_the_typed_name_comes_from_a_prompt(self):
        entry = {"entry": {"name": "Demo"}}
        asked = []

        def remove(root, slug, host, *, delete_data, confirm):
            asked.append(confirm())
            return {"warnings": [], "deleted": True}
        with patch.object(app_engine, "_record", return_value=entry), patch.object(app_engine, "remove", side_effect=remove), \
                patch.object(cli_apps, "ask", return_value="Demo") as ask:
            self.run_cli("remove", "demo", "--delete-data")
        self.assertEqual(asked, ["Demo"])
        self.assertIn("Demo", ask.call_args.args[0])

    def test_recover_reports_what_was_undone(self):
        with patch.object(app_engine, "_record", return_value={"entry": {"name": "Demo"}}), \
                patch.object(app_engine, "recover", return_value=["npm", "registry", "started"]):
            text = self.run_cli("recover", "demo")
        self.assertIn("The interrupted start of Demo is undone: its address, its containers\n", text)
        self.assertIn("    sudo mlsk app deploy demo\n", text)

    def test_engine_errors_become_a_clean_error(self):
        with patch.object(app_engine, "deploy", side_effect=app_engine.EngineError("Demo is not prepared yet.")), \
                self.assertRaises(SystemExit):
            self.run_cli("deploy", "demo")

    def test_an_identifier_is_required(self):
        with self.assertRaises(SystemExit):
            self.run_cli("deploy")

    def test_an_unknown_name_shows_the_near_one(self):
        records = [{"entry": {"slug": "whoami", "name": "Whoami"}, "manifest": {}}]
        with patch.object(app_engine.app_registry, "read_user_apps", return_value=records):
            for typed, command in (("whoam", "whoami"), ("nothing-like-it", "mlsk app list")):
                with self.assertRaises(app_engine.EngineError) as stop:
                    app_engine._record(Path("/x"), typed)
                self.assertEqual(stop.exception.commands, (command,))


class HiddenCommands(unittest.TestCase):
    """The building blocks moved under `mlsk internal app-tools` (4.7); the short help keeps eight commands."""

    def test_the_visible_actions_are_the_short_list(self):
        from cli import apps as visible
        self.assertEqual(set(visible.ACTIONS), {"wizard", "list", "deploy", "remove", "recover", "inspect", "apply", "adopt"})

    def test_the_old_actions_are_not_in_mlsk_app(self):
        for action in ("image", "draft-image", "draft-compose", "check", "ready", "add", "edit", "plan", "prepare",
                       "start-plan", "batch-check", "batch-prepare", "install"):
            with self.subTest(action), patch.object(sys, "argv", ["mlsk", "app", action]), \
                    contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                cli_main.main()

    def test_they_run_under_internal(self):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp:
            compose = Path(tmp) / "compose.yaml"
            compose.write_text("services:\n  web:\n    image: nginx:1.27\n")
            with patch.object(sys, "argv", ["mlsk", "internal", "app-tools", "check", str(compose)]), \
                    contextlib.redirect_stdout(out):
                cli_main.main()
        self.assertIn('"blockers": []', out.getvalue())

    def test_internal_commands_without_arguments_refuse_extra_words(self):
        with patch.object(sys, "argv", ["mlsk", "internal", "domain-cert", "extra"]), \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli_main.main()

    def test_the_old_names_are_not_in_the_help(self):
        from cli import registry
        rows = [usage for command in registry.visible() for _, _, usage, _ in command.rows]
        for old in ("mlsk app image", "mlsk app draft", "mlsk app check", "mlsk app batch", "mlsk app install", "mlsk app prepare"):
            self.assertFalse([row for row in rows if row.startswith(old)], old)
        self.assertEqual([row for row in rows if row.startswith(("mlsk app ", "sudo mlsk app "))].__len__(), 8)


class DeleteMonitor(unittest.TestCase):
    """cli.kuma.delete_monitor: the AutoKuma file goes first, then Kuma is asked by name and address (4.10)."""

    def setUp(self):
        from cli import kuma as cli_kuma
        self.kuma = cli_kuma
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "autokuma/monitors").mkdir(parents=True)
        (self.root / "autokuma/.env").write_text("AUTOKUMA__KUMA__USERNAME=me\nAUTOKUMA__KUMA__PASSWORD=pw\n")
        self.file = self.root / "autokuma/monitors/demo.json"
        self.file.write_text(json.dumps({"name": "Demo", "url": "https://demo.x"}))

    def run_it(self, running=True, **api):
        with patch.object(cli_base, "ROOT", self.root), patch.object(cli_services, "is_running", return_value=running), \
                patch.object(self.kuma.kuma_api, "delete_monitor", **api) as call:
            return self.kuma.delete_monitor("demo"), call

    def test_it_removes_the_file_then_the_monitor(self):
        result, call = self.run_it(return_value=1)
        self.assertTrue(result)
        self.assertFalse(self.file.exists())
        self.assertEqual(call.call_args.args[2:], ("pw", "Demo", "https://demo.x"))

    def test_without_a_file_there_is_nothing_to_do(self):
        self.file.unlink()
        result, call = self.run_it()
        self.assertTrue(result)
        call.assert_not_called()

    def test_a_kuma_that_is_not_running_or_refuses_is_false(self):
        result, call = self.run_it(running=False)
        self.assertFalse(result)
        call.assert_not_called()
        self.file.write_text(json.dumps({"name": "Demo", "url": "https://demo.x"}))
        result, _ = self.run_it(side_effect=self.kuma.kuma_api.KumaError("monitor", "More than one"))
        self.assertFalse(result)

    def test_a_file_that_cannot_be_read_is_false_and_kept(self):
        self.file.write_text("not json")
        result, call = self.run_it()
        self.assertFalse(result)
        self.assertTrue(self.file.exists())
        call.assert_not_called()


if __name__ == "__main__":
    unittest.main()
