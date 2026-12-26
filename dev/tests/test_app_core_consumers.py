"""Core functions with a user application in the registry (saved, prepared, deployed).

A saved draft has no project folder, a prepared one has a folder that must not be
repaired or pinned by core tools, and none may be started by the service commands
before it is deployed. Nothing here needs Docker.
"""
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

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(Path(__file__).parent)]
import app_registry
import backup_inventory
import catalogue
import cleanup
import host_dns
from cli import backup as cli_backup
from cli import base as cli_base
from cli import main as cli_main
from cli import services as cli_services
import phase_state
import selftest
from _sample_config import sample_config

IMAGE = "ghcr.io/example/app:1.2.3"


def manifest(slug="demo", name="Demo"):
    return {"schema_version": 1, "app": {"name": name, "slug": slug},
            "source": {"type": "compose", "file": "compose.yaml"},
            "web": {"enabled": True, "service": "app", "port": 8080, "subdomain": slug}}


def prepare_folder(root: Path, slug: str, mode: int = 0o644) -> Path:
    folder = root / slug
    folder.mkdir()
    (folder / "compose.yaml").write_text("services:\n  app:\n    image: " + IMAGE + "\n")
    (folder / "compose.yaml").chmod(mode)
    (folder / ".env").write_text("")
    (folder / ".env").chmod(0o600)
    return folder


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="melsankel-appcore-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        # A real rendered core: this also exercises catalogue.render -> registry sync.
        catalogue.render(self.root, permissions=False, config=sample_config())
        self.domain = sample_config()["domain"]["name"]

    def register(self, slug="demo", state="saved"):
        app_registry.register(self.root, manifest(slug), self.domain)
        if state in ("prepared", "deployed"):
            prepare_folder(self.root, slug)
            app_registry.set_deployment(self.root, slug, "prepared")
        if state == "deployed":
            app_registry.set_deployment(self.root, slug, "deployed")

    def apps(self):
        return json.loads((self.root / "_lab/apps.json").read_text())


class HelperTests(Base):
    def test_user_entries_are_recognised_only_by_their_lifecycle_state(self):
        self.register("demo", "saved")
        apps = self.apps()
        user = [a for a in apps if a["slug"] == "demo"][0]
        self.assertTrue(app_registry.is_user_app(user))
        self.assertFalse(any(app_registry.is_user_app(a) for a in app_registry.core_apps(apps)))
        self.assertEqual(len(app_registry.core_apps(apps)), len(apps) - 1)
        self.assertFalse(app_registry.is_user_app({"slug": "x", "always": False}))
        self.assertFalse(app_registry.is_user_app(None))

    def test_with_project_needs_a_real_folder_with_compose(self):
        self.register("demo", "saved")
        self.assertNotIn("demo", [a["slug"] for a in app_registry.with_project(self.apps(), self.root)])
        prepare_folder(self.root, "demo")
        self.assertIn("demo", [a["slug"] for a in app_registry.with_project(self.apps(), self.root)])
        (self.root / "other").mkdir()
        (self.root / "link").symlink_to(self.root / "other")
        entry = dict(self.apps()[-1], slug="link")
        self.assertNotIn("link", [a["slug"] for a in app_registry.with_project([entry], self.root)])


class BackupTests(unittest.TestCase):
    """A small synthetic data folder: the backup plan must not need Docker or the full core."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="melsankel-appbackup-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / "stacks"
        (self.root / "_lab").mkdir(parents=True)
        prepare_folder(self.root, "pihole")
        core = [{"slug": "pihole", "name": "Pi-hole", "group": "Core", "hostname": "", "url": "",
                 "port": None, "internal_port": None, "hostnet": False, "path": "/", "scheme": "http",
                 "always": True, "main": "app", "routes": [], "needs_hardware": False,
                 "source": "", "notes": [], "login": ""}]
        (self.root / "_lab/apps.json").write_text(json.dumps(core))

    def plan(self):
        config = self.base / "config.toml"
        config.write_text("synthetic")
        backups = self.base / "backups"
        backups.mkdir(exist_ok=True)
        apps = json.loads((self.root / "_lab/apps.json").read_text())
        return backup_inventory.plan(self.root, apps, {}, config, backups, inspect=False)

    def test_saved_draft_does_not_stop_the_backup_plan(self):
        app_registry.register(self.root, manifest(), "example.org")
        plan = self.plan()
        self.assertNotIn("demo", plan["apps"])
        self.assertIn("pihole", plan["apps"])

    def test_prepared_application_folder_is_part_of_the_plan(self):
        app_registry.register(self.root, manifest(), "example.org")
        prepare_folder(self.root, "demo")
        app_registry.set_deployment(self.root, "demo", "prepared")
        plan = self.plan()
        self.assertIn("demo", plan["apps"])
        self.assertTrue(any(item["source"] == str(self.root / "demo") for item in plan["roots"]))


    def test_registry_drafts_journals_and_intent_are_in_the_backup(self):
        app_registry.register(self.root, manifest(), "example.org")
        (self.root / "_lab/app-drafts/demo").mkdir(parents=True)
        (self.root / "_lab/app-drafts/demo/compose.yaml").write_text("services: {}\n")
        (self.root / "_lab/app-transactions").mkdir()
        (self.root / "_lab/app-transactions/demo.json").write_text("{}")
        (self.root / "_lab/app-intent.json").write_text("{}")
        sources = {item["archive"] for item in self.plan()["roots"]}
        for name in ("user-apps.json", "app-intent.json", "app-drafts", "app-transactions"):
            self.assertIn("_lab/" + name, sources)

    def test_inventory_inspects_a_user_application_by_its_own_project_and_layer(self):
        app_registry.register(self.root, manifest(), "example.org")
        prepare_folder(self.root, "demo")
        (self.root / "demo" / "compose.melsankel.yaml").write_text("services: {}\n")
        app_registry.set_deployment(self.root, "demo", "prepared")
        config = self.base / "config.toml"
        config.write_text("synthetic")
        seen = []

        def docker(*args):
            seen.append(args)
            return {"services": {"app": {"image": "ghcr.io/example/app@sha256:" + "a" * 64}}}

        import subprocess
        real = subprocess.run

        def run(argv, **kwargs):
            if argv[0] != "docker":
                return real(argv, **kwargs)
            seen.append(tuple(argv))
            return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")
        combined = json.loads((self.root / "_lab/apps.json").read_text())
        with patch.object(backup_inventory, "docker", side_effect=docker), \
                patch.object(backup_inventory.subprocess, "run", side_effect=run):
            backup_inventory.plan(self.root, combined, {}, config, self.base / "backups", inspect=True)
        mine = [call for call in seen if "--project-name" in call and "mlsk-demo" in call]
        self.assertTrue(mine, seen)
        self.assertTrue(all(str(self.root / "demo" / "compose.melsankel.yaml") in " ".join(call) for call in mine))


class CleanupTests(Base):
    def test_clean_plan_reads_compose_only_where_there_is_a_project(self):
        self.register("demo", "saved")
        calls = []

        def docker(*args, missing_ok=False):
            calls.append(args)
            return ""

        with patch.object(cleanup, "load", return_value={"paths": {"stacks_dir": str(self.root)}}), \
                patch.object(cleanup, "docker", side_effect=docker):
            cleanup.plan()
        folders = [args[args.index("--project-directory") + 1] for args in calls
                   if "--project-directory" in args]
        self.assertTrue(folders)
        self.assertNotIn(str(self.root / "demo"), folders)


class ContinueTests(Base):
    def test_generate_check_ignores_user_applications(self):
        self.register("demo", "saved")
        seen = []

        def run(args, **kwargs):
            seen.append(args)
            import subprocess
            return subprocess.CompletedProcess(args, 0, stdout=b"", stderr=b"")

        # Every core folder from the real render has its .env already.
        with patch.object(phase_state, "load", return_value={"paths": {"stacks_dir": str(self.root)}}), \
                patch.object(phase_state.subprocess, "run", side_effect=run):
            phase_state.verify_live("generate")
        self.assertTrue(seen)
        self.assertFalse(any(str(self.root / "demo") in " ".join(args) for args in seen))


class HostDnsTests(Base):
    def run_dns(self):
        hosts = self.root / "hosts"
        hosts.write_text("127.0.0.1 localhost\n")
        with patch.object(sys, "argv", ["host_dns.py", str(self.root / "_lab/apps.json"), str(hosts)]), \
                patch.object(host_dns, "load", return_value=sample_config()), \
                contextlib.redirect_stdout(io.StringIO()):
            host_dns.main()
        return hosts.read_text()

    def test_saved_and_prepared_applications_do_not_change_the_hosts_file(self):
        self.register("demo", "prepared")
        text = self.run_dns()
        self.assertIn("vault." + self.domain, text)
        self.assertNotIn("demo." + self.domain, text)

    def test_deployed_application_is_resolved_locally(self):
        self.register("demo", "deployed")
        self.assertIn("demo." + self.domain, self.run_dns())


class SelftestTests(Base):
    def test_core_checks_do_not_count_user_applications(self):
        self.register("demo", "prepared")
        ctx = selftest.Context(sample_config(), self.root, apps=self.apps(),
                               run=lambda args, timeout=20: (0, ""))
        self.assertNotIn("demo", [a["slug"] for a in ctx.apps])
        self.assertEqual(selftest.core_services_check(ctx).status, selftest.PASS)
        images = selftest.images_check(ctx)
        images = images if isinstance(images, list) else [images]
        self.assertFalse([r for r in images if r.name == "compose files" and r.status == selftest.FAIL])
        self.assertFalse([r for r in images if r.name == "pinned" and r.status == selftest.FAIL])


class LabctlTests(Base):
    def setUp(self):
        super().setUp()
        patcher = patch.object(cli_base, "ROOT", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_validate_skips_a_draft_without_a_project(self):
        self.register("demo", "saved")
        seen = []
        wrong = {}

        def docker(argv, **_):
            return subprocess.CompletedProcess(argv, 1 if argv[0] in wrong else 0, "", wrong.get(argv[0], ""))
        with patch.object(cli_base, "compose_command", side_effect=lambda slug, *a: seen.append(slug) or [slug, *a]), \
                patch.object(cli_services.subprocess, "run", side_effect=docker), \
                contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()) as err:
            cli_services.validate()
            self.assertNotIn("demo", seen)
            self.assertIn("pihole", seen)
            self.assertIn(f"The settings of all {len(seen)} services are correct", out.getvalue())
            # every service with a mistake is named with the reason of Docker, and the command fails
            wrong.update(pihole="services.app.ports must be a list", ntfy="yaml: line 3")
            with self.assertRaises(SystemExit) as stop:
                cli_services.validate()
        self.assertEqual(stop.exception.code, 1)
        self.assertIn("The settings of Pi-hole are not correct: services.app.ports must be a list", " ".join(err.getvalue().split()))
        self.assertIn("yaml: line 3", err.getvalue())

    def test_backup_host_stops_only_projects_that_exist(self):
        self.register("demo", "saved")
        seen = []

        def compose(slug, *args, **kwargs):
            seen.append(slug)
            return type("R", (), {"stdout": ""})()

        with patch.object(cli_base, "compose", side_effect=compose):
            cli_backup.BackupHost().running()
        self.assertNotIn("demo", seen)

    def test_repair_files_never_touches_a_user_compose_file(self):
        self.register("demo", "prepared")
        compose_path = self.root / "demo" / "compose.yaml"
        before = (compose_path.read_text(), compose_path.stat().st_mode & 0o777)
        with patch.object(cli_base, "require_root"), \
                patch.object(cli_services, "image_mode", return_value="verified"), \
                patch("diagnose.local_digest", return_value="sha256:" + "a" * 64), \
                contextlib.redirect_stdout(io.StringIO()):
            cli_services.repair_files()
        self.assertEqual(before, (compose_path.read_text(), compose_path.stat().st_mode & 0o777))
        self.assertNotIn("@sha256:", compose_path.read_text())

    def test_compose_uses_project_name_and_managed_layer_for_user_apps_only(self):
        self.register("running", "deployed")
        (self.root / "running" / "compose.melsankel.yaml").write_text("services: {}\n")
        seen = []
        with patch.object(cli_base, "run", side_effect=lambda argv, **kw: seen.append(argv)):
            cli_base.compose("running", "ps")
            cli_base.compose("pihole", "ps")
        user, core = seen
        self.assertEqual(user[user.index("--project-name") + 1], "mlsk-running")
        self.assertIn(str(self.root / "running" / "compose.melsankel.yaml"), user)
        self.assertNotIn("--project-name", core)

    def test_restored_image_goes_into_the_managed_layer_of_a_user_application_only(self):
        self.register("running", "deployed")
        layer = self.root / "running" / "compose.melsankel.yaml"
        layer.write_text("services:\n  app:\n    image: old\n")
        (self.root / "_lab/restored-images.json").write_text(json.dumps({
            "running/app": "ghcr.io/example/app@sha256:" + "b" * 64, "pihole/app": "pihole/pihole@sha256:" + "c" * 64}))
        cli_services.pin_restored_images("running")
        cli_services.pin_restored_images("pihole")
        self.assertIn("@sha256:" + "b" * 64, layer.read_text())
        self.assertFalse((self.root / "running" / "compose.restore.yaml").exists())
        self.assertIn("@sha256:" + "c" * 64, (self.root / "pihole" / "compose.restore.yaml").read_text())

    def test_service_commands_refuse_an_application_that_is_not_deployed(self):
        for state in ("saved", "prepared"):
            with self.subTest(state=state):
                self.register("demo" + state, state)
                err = io.StringIO()
                with contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
                    cli_base.require_deployed("demo" + state)
                self.assertIn("Demo was added, but never started. Start it with: sudo mlsk app deploy demo" + state, " ".join(err.getvalue().split()))

    def test_service_commands_allow_core_and_deployed_applications(self):
        self.register("running", "deployed")
        cli_base.require_deployed("pihole")
        cli_base.require_deployed("running")

    def test_start_is_refused_before_any_docker_call(self):
        self.register("demo", "prepared")
        argv = ["mlsk", "start", "demo"]
        with patch.object(sys, "argv", argv), patch.object(cli_base, "apply_runtime"), \
                patch.object(cli_services, "start") as start, \
                contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli_main.main()
        start.assert_not_called()


if __name__ == "__main__":
    unittest.main()
