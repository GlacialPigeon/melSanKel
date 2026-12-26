"""Interactive App Manager wizard regression tests without Docker or network."""
import contextlib
import io
import os
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import app_wizard
import app_registry
from cli import base as cli_base
from cli import main as cli_main
import backup_manager


def run_collect(choices, asks):
    with patch.object(app_wizard, "choice", side_effect=choices) as choose, \
         patch.object(app_wizard, "ask", side_effect=asks) as ask, \
         contextlib.redirect_stdout(io.StringIO()) as output:
        result = app_wizard.collect()
    return result, choose, ask, output.getvalue()


class TestWizardBackupChoice(unittest.TestCase):
    """The backup question has three answers: everything, everything except some folders, nothing (4.3)."""

    def test_nothing_turns_the_backup_integration_off(self):
        # source=image, web=no, integrations=all, backup=nothing, save
        result, _, _, output = run_collect(("1", "2", "1", "3", "1"), ("Worker", "worker", "busybox:1.36", "/data", ""))
        self.assertEqual(result["integrations"], {"backup": False})
        self.assertEqual(result["backup_exclude"], [])
        self.assertRegex(output, r"  Full backup +nothing\n")

    def test_everything_except_folders_asks_for_folders_until_empty(self):
        # backup=2 (all but some), then two folders, then empty
        result, _, ask, output = run_collect(("1", "2", "1", "2", "1"),
                                             ("Worker", "worker", "busybox:1.36", "/data", "", "downloads", "cache/", ""))
        self.assertIsNone(result["integrations"])
        self.assertEqual(result["backup_exclude"], ["cache", "downloads"])
        self.assertRegex(output, r"  Full backup +everything except cache, downloads\n")
        self.assertIn("Docker volumes and folders outside its own folder cannot be left out here", " ".join(output.split()))

    def test_a_bad_folder_is_refused_by_the_check(self):
        self.assertIsNotNone(app_wizard._exclude_problem("../secret"))
        self.assertIsNotNone(app_wizard._exclude_problem("data/*"))
        self.assertIsNotNone(app_wizard._exclude_problem("compose.yaml"))
        self.assertIsNone(app_wizard._exclude_problem("downloads"))

    def test_the_folders_of_the_application_are_offered_as_ideas(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "compose.yaml").write_text("services:\n  web:\n    image: nginx:1.27\n")
            (Path(directory) / "media").mkdir()
            (Path(directory) / ".git").mkdir()
            result, _, _, output = run_collect(("2", "2", "1", "2", "1"), ("Example", "example", directory, "media", ""))
        self.assertIn("  Folders in it: media\n", output)
        self.assertNotIn(".git", output)
        self.assertEqual(result["backup_exclude"], ["media"])


class TestWizardInputs(unittest.TestCase):
    def test_cancel_from_source_menu(self):
        with patch.object(app_wizard, "choice", return_value="0") as choose, \
             patch.object(app_wizard, "ask") as ask, \
             contextlib.redirect_stdout(io.StringIO()):
            result = app_wizard.collect()
        self.assertEqual(result, {"cancelled": True})
        ask.assert_not_called()
        choose.assert_called_once_with(("1", "2", "3", "0"), yes_no=False)

    def test_cancel_at_confirmation(self):
        # source, web=no, integrations=all, add=cancel
        result, choose, _, output = run_collect(
            ("1", "2", "1", "0"), ("Website", "website", "nginx:1.27", "", ""))
        self.assertEqual(result, {"cancelled": True})
        self.assertIn("""  Add it?

  [1] Yes, and start it now
  [2] Yes, I will start it later
  [0] Cancel
""", output)
        self.assertEqual(choose.call_args.args, (("1", "2", "0"),))

    def test_later_is_an_answer_too(self):
        result, *_ = run_collect(("1", "2", "1", "2"), ("Website", "website", "nginx:1.27", "", ""))
        self.assertFalse(result["start"])

    def test_without_a_data_folder_the_backup_is_not_a_question(self):
        result, _, _, output = run_collect(("1", "2", "1", "1"), ("Website", "website", "nginx:1.27", "", ""))
        self.assertNotIn("full backup?", output)
        self.assertRegex(output, r"Full backup +everything\n")
        self.assertEqual((result["backup_exclude"], result["integrations"]), ([], None))
        _, _, _, output = run_collect(("1", "2", "1", "1", "1"), ("Website", "website", "nginx:1.27", "/data", ""))
        self.assertIn("full backup?", output)

    def test_a_name_or_an_address_that_is_taken_is_said_at_the_question(self):
        asked = {}

        def ask(what, *, default=None, check=None, **_):
            asked[what] = check
            return {"Name of the application": "Site", "Docker image and version, for example nginx:1.29": "nginx:1.29",
                    "Port of the web page inside the container": "80"}.get(what, default or "")
        with patch.object(app_wizard, "choice", side_effect=("1", "1", "1", "1", "1")), patch.object(app_wizard, "ask", side_effect=ask), \
                contextlib.redirect_stdout(io.StringIO()):
            app_wizard.collect("example.org", taken={"pihole"}, hosts={"vault.example.org", None})
        name, address = asked["Short name for its folder and the commands"], asked["The part of its address before .example.org"]
        self.assertIn("taken", name("pihole"))
        self.assertIsNone(name("vault"))
        self.assertIn("taken", address("vault"))
        self.assertIsNone(address("pihole"))
        self.assertEqual(name("Not Ok"), address("Not Ok"))

    def test_image_with_web_configuration_data_path_and_settings(self):
        result, _, _, _ = run_collect(
            ("1", "1", "1", "1", "1", "1"),
            ("Website", "website", "nginx:1.27", "/data", "TZ=Europe/Ljubljana", "A=b=c", "", "80", "website", "", "Files and photos"))
        self.assertEqual(result, {
            "mode": "image", "name": "Website", "slug": "website",
            "image": "nginx:1.27", "source": None, "service": None,
            "port": 80, "subdomain": "website",
            "data_path": "/data", "env": {"TZ": "Europe/Ljubljana", "A": "b=c"},
            "include_folder": False, "accept_review": False, "integrations": None,
            "homepage": {"group": "Applications", "icon": "mdi-web", "description": "Files and photos"}, "backup_exclude": [], "start": True,
        })

    def test_image_without_web_interface_and_nothing_extra(self):
        result, _, _, _ = run_collect(("1", "2", "1", "1"), ("Worker", "worker", "busybox:1.36", "", ""))
        self.assertEqual(result["mode"], "image")
        self.assertEqual(result["slug"], "worker")
        self.assertIsNone(result["port"])
        self.assertIsNone(result["data_path"])
        self.assertEqual(result["env"], {})

    def test_chosen_integrations_skip_web_questions_for_a_headless_application(self):
        # source, web=no, integrations=choose, wud=no, notifications=yes, save
        result, _, _, _ = run_collect(("1", "2", "2", "2", "1", "1"),
                                      ("Worker", "worker", "busybox:1.36", "", ""))
        self.assertEqual(result["integrations"], {"wud": False, "notifications": True, "homepage": False})

    def test_chosen_integrations_for_a_web_application(self):
        # kuma=no, homepage=yes, wud=yes, notifications=no, group=Network
        result, _, _, output = run_collect(("1", "1", "2", "2", "1", "1", "2", "2", "1"),
                                      ("Site", "site", "nginx:1.27", "", "", "80", "site", "nextcloud", "My site"))
        self.assertEqual(result["homepage"], {"group": "Network", "icon": "nextcloud", "description": "My site"})
        self.assertRegex(output, r"  Homepage group +Network\n  Description +My site\n")
        self.assertEqual(result["integrations"],
                         {"kuma": False, "homepage": True, "wud": True, "notifications": False})

    def test_the_port_of_the_compose_file_is_offered(self):
        for service, port in (({"ports": ["8080:80"]}, 80), ({"ports": ["127.0.0.1:8080:3000/tcp"]}, 3000), ({"ports": ["${WEB:-8080}:5000"]}, 5000), ({"ports": [80]}, 80),
                              ({"ports": [{"target": 9000, "published": "9000"}]}, 9000), ({"ports": ["8080:80", "8443:80"]}, 80), ({"expose": ["8096"]}, 8096),
                              ({"ports": ["8096:8096", "7359:7359/udp"]}, 8096), ({"ports": ["53:53/udp"], "expose": ["80"]}, 80),
                              ({"ports": ["80:80", "443:443"]}, None), ({"ports": ["${P}:${P}"]}, None), ({"ports": ["3000-3005:3000-3005"]}, None), ({}, None)):
            self.assertEqual(app_wizard.app_review.web_port(service), port, service)
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "compose.yaml").write_text("services:\n  web:\n    image: nginx:1.27\n    ports: ['8080:80']\n")
            _, _, ask, _ = run_collect(("2", "1", "1", "1", "1", "1", "1"), ("Example", "example", directory, "80", "example", "", ""))
        self.assertEqual(next(call.kwargs["default"] for call in ask.call_args_list if call.args[0].startswith("Port of")), "80")

    def test_the_group_and_the_icon_on_homepage(self):
        def answered(choices, asks, groups=()):
            with patch.object(app_wizard, "choice", side_effect=choices), patch.object(app_wizard, "ask", side_effect=asks), \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                return app_wizard._ask_homepage(groups), output.getvalue()
        found, text = answered(("1",), ("", ""))
        self.assertEqual(found, {"group": "Applications", "icon": "mdi-web", "description": ""})
        self.assertEqual(text.strip("\n"), """  In which group on Homepage?

  [1] Applications (recommended)
  [2] Network
  [3] Monitoring
  [4] Passwords & mail
  [5] Notifications
  [6] Files & documents
  [7] A new group

  Icons and their names: https://dashboardicons.com""")
        # a group that another application made is there for the next one, the others only once
        found, text = answered(("8",), ("Media", "jellyfin", "Films"), ["Documents", "Applications", None])
        self.assertIn("  [7] Documents\n  [8] A new group\n", text)
        self.assertEqual(found, {"group": "Media", "icon": "jellyfin", "description": "Films"})
        self.assertEqual(answered(("7",), ("", ""), ["Documents"])[0]["group"], "Documents")
        # without a link on Homepage there is nothing to ask
        result, *_ = run_collect(("1", "1", "2", "1", "2", "1", "1", "1"), ("Site", "site", "nginx:1.27", "", "", "80", "site"))
        self.assertIsNone(result["homepage"])
        for name, right in (("nextcloud", True), ("mdi-web", True), ("paperless-ngx.svg", True), ("https://x.org/a.png", False), ("two words", False)):
            self.assertEqual(app_wizard.icon_problem(name) is None, right, name)

    def test_the_icon_as_the_site_shows_it(self):
        """dashboardicons.com writes Router, its file is router.png; the wizard took the first and Homepage showed no picture (found on the device)."""
        def answered(typed):
            with patch.object(app_wizard, "choice", return_value="1"), patch.object(app_wizard, "ask", side_effect=(typed, "")), contextlib.redirect_stdout(io.StringIO()):
                return app_wizard._ask_homepage()["icon"]
        for typed, name in (("Router", "router"), (" Uptime Kuma ", "uptime-kuma"), ("https://dashboardicons.com/icons/router", "router"),
                            ("dashboardicons.com/icons/Router/", "router"), ("paperless-ngx.svg", "paperless-ngx.svg"), ("mdi-NAS", "mdi-nas"), ("", "mdi-web")):
            self.assertEqual(answered(typed), name, typed)

    def test_an_icon_that_does_not_exist_is_said_at_the_question(self):
        import urllib.error
        asked = []

        def answer(code):
            def opener(request, timeout):
                asked.append((request.get_method(), request.full_url))
                if code is None:
                    raise OSError("no internet")
                if code != 200:
                    raise urllib.error.HTTPError(request.full_url, code, "x", {}, None)
                return contextlib.nullcontext()
            return opener
        cdn = "https://cdn.jsdelivr.net/"
        for typed, address in (("Router", "gh/homarr-labs/dashboard-icons/png/router.png"), ("router.svg", "gh/homarr-labs/dashboard-icons/svg/router.svg"),
                               ("mdi-nas", "npm/@mdi/svg@latest/svg/nas.svg"), ("si-docker", "npm/simple-icons@latest/icons/docker.svg"), ("sh-immich", "gh/selfhst/icons@main/png/immich.png")):
            self.assertIsNone(app_wizard._icon_answer(typed, answer(200)), typed)
            self.assertEqual(asked[-1], ("HEAD", cdn + address))
            self.assertEqual(app_wizard._icon_answer(typed, answer(404)), "there is no icon with this name")
        for code in (403, 500, None):  # what cannot be checked is not refused
            self.assertIsNone(app_wizard._icon_answer("router", answer(code)))
        count = len(asked)
        self.assertIn("only its name", app_wizard._icon_answer("https://x.org/a.png", answer(200)))
        self.assertEqual(len(asked), count, "a name that cannot be right is not looked for")

    def test_folder_with_compose_env_and_review(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            (folder / "compose.yaml").write_text("services:\n  web:\n    image: nginx:1.27\n"
                                                 "    env_file: .env\n    volumes:\n      - ./conf:/etc/x\n"
                                                 "  database:\n    image: mariadb:11.4\n")
            (folder / ".env").write_text("A=1\n")
            (folder / "conf").mkdir()
            # source=folder, continue with findings, web=yes, service=2 (web), integrations=all, backup=everything, save
            result, _, _, output = run_collect(
                ("2", "1", "1", "2", "1", "1", "1", "1"),
                ("Example", "example", str(folder), "8080", "example", "", ""))
        self.assertEqual(result["mode"], "compose")
        self.assertEqual(result["source"], str(folder / "compose.yaml"))
        self.assertTrue(result["include_folder"])
        self.assertTrue(result["accept_review"])
        self.assertEqual(result["service"], "web")
        self.assertEqual(result["port"], 8080)
        self.assertIn("  Its .env is copied too and stays private.", output)
        self.assertIn("    web  env_file: .env\n         volumes: ./conf:/etc/x\n", output)
        self.assertIn("  [1] database", output)
        self.assertIn("  [2] web", output)

    def test_the_line_behind_a_finding_is_shortened_and_readable(self):
        import app_review
        document = {"services": {"web": {"image": "x:1", "volumes": ["./a:/a", {"type": "bind", "source": "./b", "target": "/b"}, "./long" * 20 + ":/z"],
                                         "env_file": ".env", "ports": ["80:80"]}}}
        with contextlib.redirect_stdout(io.StringIO()) as output, patch.dict(os.environ, {"COLUMNS": "200"}):
            app_review.show_other(document, ["web: uses env_file", "web: uses volumes", "web: uses environment interpolation", "Compose declares secrets"])
        lines = output.getvalue().splitlines()
        self.assertEqual([line.strip() for line in lines[:3]], ["web  env_file: .env", "volumes: ./a:/a", "volumes: ./b:/b"])
        self.assertTrue(lines[3].endswith("...") and len(lines[3].strip()) == 90 + len("volumes: "))
        self.assertEqual([line.strip() for line in lines[4:]], ["takes values from .env", "the file declares secrets"])
        self.assertNotIn("ports", output.getvalue())

    def test_declining_the_findings_cancels_the_draft(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "compose.yaml").write_text("services:\n  web:\n    image: nginx:1.27\n"
                                                          "    volumes:\n      - ./c:/c\n")
            (Path(directory) / "c").mkdir()
            result, _, _, _ = run_collect(("2", "2"), ("Example", "example", directory))
        self.assertEqual(result, {"cancelled": True})

    def test_one_service_is_not_asked_about(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "compose.yaml").write_text("services:\n  web:\n    image: nginx:1.27\n")
            result, *_ = run_collect(("2", "1", "1", "1", "1", "1"), ("Example", "example", directory, "80", "example", "", ""))
        self.assertEqual(result["service"], "web")

    def test_a_folder_without_findings_asks_nothing_extra(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "compose.yaml").write_text("services:\n  web:\n    image: nginx:1.27\n")
            result, _, _, _ = run_collect(("2", "2", "1", "1", "1"), ("Example", "example", directory))
        self.assertFalse(result["accept_review"])
        self.assertIsNone(result["port"])

    def test_folder_problems_are_explained(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            self.assertIn("no compose.yaml", app_wizard._folder_problem(str(folder)))
            (folder / "compose.yaml").write_text("services:\n  web:\n    image: nginx:1.27\n    env_file: .env\n")
            self.assertIn("missing file", app_wizard._folder_problem(str(folder)))
            (folder / ".env").write_text("")
            self.assertIsNone(app_wizard._folder_problem(str(folder)))
            (folder / "manifest.json").write_text("{}")
            self.assertIn("manifest.json", app_wizard._folder_problem(str(folder)))
            (folder / "manifest.json").unlink()
            (folder / "link").symlink_to("/etc/hostname")
            self.assertIn("symbolic link", app_wizard._folder_problem(str(folder)))

    def test_compose_file_is_found_by_any_usual_name(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            self.assertIsNone(app_wizard.compose_file_in(str(folder)))
            (folder / "docker-compose.yml").write_text("services: {}\n")
            self.assertEqual(app_wizard.compose_file_in(str(folder)), folder / "docker-compose.yml")
            self.assertEqual(app_wizard.compose_file_in(str(folder / "docker-compose.yml")), folder / "docker-compose.yml")

    def test_port_and_image_validation(self):
        self.assertIsNone(app_wizard._port_check("80"))
        self.assertIsNotNone(app_wizard._port_check("0"))
        self.assertIsNotNone(app_wizard._port_check("65536"))
        self.assertIsNotNone(app_wizard._port_check("abc"))
        self.assertIsNone(app_wizard._invalid_image("nginx:1.27"))
        self.assertIsNotNone(app_wizard._invalid_image("nginx:latest"))
        self.assertIsNone(app_wizard._invalid_data_path("/var/lib/app"))
        for bad in ("data", "/a/../b", "/a:b", "/a b"):
            self.assertIsNotNone(app_wizard._invalid_data_path(bad))


class TestWizardCli(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "stacks"
        self.root.mkdir()
        app_registry.sync(self.root, [])

    def _invoke(self, request, operation_lock=None):
        with patch.object(sys, "argv", ["mlsk", "app", "wizard"]), \
             patch.object(os, "geteuid", return_value=0), \
             patch.object(sys, "stdin", io.StringIO()), \
             patch.object(cli_base, "ROOT", self.root), \
             patch.object(cli_base, "DOMAIN", "example.org"), \
             patch.object(cli_base, "apply_runtime") as runtime, \
             patch.object(app_wizard, "collect", return_value=request), \
             patch.object(backup_manager, "operation_lock",
                          side_effect=operation_lock or (lambda: contextlib.nullcontext())) as lock, \
             contextlib.redirect_stdout(io.StringIO()) as output:
            cli_main.main()
        return output.getvalue(), runtime, lock

    def test_cancel_changes_nothing(self):
        output, runtime, lock = self._invoke({"cancelled": True})
        self.assertEqual(output.strip(), "Nothing was added.")
        lock.assert_not_called()
        self.assertEqual(app_registry.read_user_apps(self.root), [])
        self.assertFalse((self.root / "_lab/app-drafts").exists())

    def test_image_draft_is_persisted_without_starting_docker(self):
        request = {
            "mode": "image", "name": "Website", "slug": "website",
            "image": "nginx:1.27", "source": None, "service": None,
            "port": 80, "subdomain": "website",
        }
        output, runtime, lock = self._invoke(request)
        runtime.assert_called_once_with()
        lock.assert_called_once_with()
        draft = self.root / "_lab/app-drafts/website"
        self.assertTrue((draft / "compose.yaml").is_file())
        self.assertFalse((self.root / "website").exists())
        self.assertEqual(app_registry.read_user_apps(self.root)[0]["entry"]["deployment"], "saved")
        self.assertEqual(json.loads((draft / "manifest.json").read_text())["web"]["port"], 80)
        self.assertEqual(output.split("Website", 1)[1], " was added\n\n  Start it with:\n\n    sudo mlsk app deploy website\n")
        self.assertNotIn("{", output)

    def test_compose_draft_is_copied_without_running_docker(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "compose.yaml"
            source.write_text("services:\n  app:\n    image: nginx:1.27\n", encoding="utf-8")
            request = {
                "mode": "compose", "name": "Example", "slug": "example",
                "image": None, "source": str(source), "service": "app",
                "port": 8080, "subdomain": "example",
            }
            output, _, lock = self._invoke(request)
            lock.assert_called_once_with()
            stage = self.root / "_lab/app-drafts/example"
            self.assertEqual((stage / "compose.yaml").read_bytes(), source.read_bytes())
            self.assertFalse((self.root / "example").exists())
            self.assertEqual(app_registry.read_user_apps(self.root)[0]["entry"]["deployment"], "saved")
            self.assertIn("Example was added", output)

    def test_started_right_away_it_is_prepared_first(self):
        from cli import services as cli_services
        import app_engine
        request = {"mode": "image", "name": "Website", "slug": "website", "image": "nginx:1.27", "source": None, "service": None,
                   "port": 80, "subdomain": "website", "start": True}
        steps = []
        with patch.object(cli_services, "prepare_stage", side_effect=lambda stage, stacks: steps.append(("prepare", Path(stage).name))), \
                patch.object(app_engine, "deploy", side_effect=lambda root, slug, host: steps.append(("deploy", slug)) or {"address": "https://website.example.org/", "warnings": []}):
            output, _, _ = self._invoke(request)
        self.assertEqual(steps, [("prepare", "website"), ("deploy", "website")])
        self.assertTrue(output.endswith("  Open it in the browser:\n\n    https://website.example.org\n\n  If it can send mail, enter this in its settings:\n"
                                        "    Server  mailpit\n    Port    1025, without encryption and password\n"), output)

    def test_a_start_that_fails_says_why_and_how_to_go_on(self):
        from cli import services as cli_services
        from app_manifest import ManifestError
        request = {"mode": "image", "name": "Website", "slug": "website", "image": "nginx:1.27", "source": None, "service": None,
                   "port": 80, "subdomain": "website", "start": True}
        with patch.object(cli_services, "prepare_stage", side_effect=ManifestError("it wants to open a port on this server that is taken already: 80")), \
                contextlib.redirect_stderr(io.StringIO()) as error, self.assertRaises(SystemExit):
            self._invoke(request)
        text = " ".join(error.getvalue().split())
        self.assertIn("Website cannot be started: it wants to open a port on this server that is taken already: 80. When it is fixed, start it with: sudo mlsk app deploy website", text)


if __name__ == "__main__":
    unittest.main()
