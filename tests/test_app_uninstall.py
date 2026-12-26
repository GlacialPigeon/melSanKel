"""The uninstall preview tells what happens to applications added with the App Manager."""
from __future__ import annotations

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(Path(__file__).parent)]
import app_registry
import uninstall
import uninstall_apps


def preview(details):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        uninstall._preview(details)
    return " ".join(out.getvalue().split())


def details(**changes):
    base = {"tracked_directories": ["/opt/stacks/pihole"], "compose_projects": ["/opt/stacks/pihole"],
            "apps": ["pihole"], "tracked_file_changes": [], "managed_network": True, "storage_available": True,
            "host_name": "pi", "backup_path": "", "remote_backups": [], "dns_stops": False,
            "docker": {"ours": False, "foreign": 0, "objects": {"available": True, "our_volumes": 0}}}
    base.update(changes)
    return base


def app_list(*names, state="deployed"):
    return [{"slug": name.lower(), "name": name, "state": state} for name in names]


class PreviewTests(unittest.TestCase):
    def test_user_applications_are_listed_with_what_happens_to_them(self):
        text = preview(details(user_app_list=app_list("Blog")))
        self.assertIn("Your applications Blog is stopped first. You are asked whether its folder stays.", text)
        self.assertNotIn("Docker volumes", text)
        text = preview(details(user_app_list=app_list("Blog", "Docs", "Whoami")))
        self.assertIn("Blog, Docs and Whoami are stopped first. You are asked whether their folders stay.", text)

    def test_a_prepared_application_is_not_said_to_be_stopped(self):
        text = preview(details(user_app_list=app_list("Blog", state="prepared")))
        self.assertIn("Blog is not running. You are asked whether its folder stays.", text)

    def test_when_melsankel_installed_docker_the_volumes_go_with_it(self):
        docker = {"ours": True, "foreign": 0, "objects": {"available": True, "our_volumes": 0}}
        self.assertIn("What it keeps in Docker volumes is deleted with Docker.",
                      preview(details(user_app_list=app_list("Blog"), docker=docker)))

    def test_nothing_is_said_without_user_applications(self):
        self.assertNotIn("Your applications", preview(details(user_app_list=[])))
        self.assertNotIn("Your applications", preview(details()))


class ListTests(unittest.TestCase):
    def test_only_prepared_and_deployed_applications_are_listed(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "_lab").mkdir()
            for slug in ("a", "b", "c"):
                app_registry.register(root, {"schema_version": 1, "app": {"name": slug.upper(), "slug": slug},
                                             "source": {"type": "compose", "file": "compose.yaml"},
                                             "web": {"enabled": False}}, "example.org", core=[])
            app_registry.set_deployment(root, "b", "prepared")
            app_registry.set_deployment(root, "c", "prepared")
            app_registry.set_deployment(root, "c", "deployed")
            listed = uninstall_apps.listing(root, True)
            self.assertEqual(sorted((item["name"], item["state"]) for item in listed), [("B", "prepared"), ("C", "deployed")])
            self.assertEqual(uninstall_apps.listing(root, False), [])
            (root / "_lab/user-apps.json").write_text("{broken")
            self.assertEqual(uninstall_apps.listing(root, True), [])


if __name__ == "__main__":
    unittest.main()
