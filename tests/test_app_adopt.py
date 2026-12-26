"""mlsk app adopt: an application folder that is still in the data folder becomes a prepared application again (4.8)."""
from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(Path(__file__).parent)]
import app_adopt
import app_registry
from app_manifest import ManifestError, validate_manifest
from cli import base as cli_base
from cli import main as cli_main
import backup_manager

COMPOSE = "services:\n  web:\n    image: nginx:1.27\n"


def manifest(slug="demo", **extra):
    return validate_manifest({"schema_version": 1, "app": {"name": slug.title(), "slug": slug},
                              "source": {"type": "compose", "file": "compose.yaml"}, "web": {"enabled": False},
                              "integrations": {"wud": False}, **extra})


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="melsankel-adopt-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "stacks"
        (self.root / "_lab").mkdir(parents=True)
        (self.root / "_lab/apps.json").write_text("[]")

    def folder(self, slug="demo", compose=COMPOSE, document=None, name=None):
        path = self.root / (name or slug)
        path.mkdir()
        (path / "compose.yaml").write_text(compose)
        (path / ".env").write_text("A=1\n")
        (path / "manifest.json").write_text(json.dumps(document or manifest(slug)))
        return path

    def states(self):
        return {item["entry"]["slug"]: item["entry"]["deployment"] for item in app_registry.read_user_apps(self.root)}


class Adopt(Base):
    def test_a_folder_becomes_a_prepared_application(self):
        self.folder()
        result = app_adopt.adopt(self.root, "demo", "example.org")
        self.assertEqual(result, {"slug": "demo", "state": "prepared", "notices": []})
        self.assertEqual(self.states(), {"demo": "prepared"})
        combined = json.loads((self.root / "_lab/apps.json").read_text())
        self.assertEqual([item["slug"] for item in combined], ["demo"])

    def test_it_accepts_a_path_as_well_as_a_slug(self):
        folder = self.folder()
        app_adopt.adopt(self.root, str(folder), "example.org")
        self.assertEqual(self.states(), {"demo": "prepared"})

    def test_the_folder_is_not_changed(self):
        folder = self.folder()
        before = {p.name: p.read_bytes() for p in folder.iterdir()}
        app_adopt.adopt(self.root, "demo", "example.org")
        self.assertEqual({p.name: p.read_bytes() for p in folder.iterdir()}, before)

    def test_a_second_adopt_is_refused_and_changes_nothing(self):
        self.folder()
        app_adopt.adopt(self.root, "demo", "example.org")
        with self.assertRaisesRegex(ManifestError, "registered already"):
            app_adopt.adopt(self.root, "demo", "example.org")
        self.assertEqual(self.states(), {"demo": "prepared"})

    def test_refusals(self):
        self.folder()
        outside = Path(tempfile.mkdtemp(prefix="melsankel-outside-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(outside, ignore_errors=True))
        (outside / "other").mkdir()
        for target, word in (("missing", "not found"), (str(outside / "other"), "directly inside"), ("", "name the application")):
            with self.subTest(target), self.assertRaisesRegex(ManifestError, word):
                app_adopt.adopt(self.root, target, "example.org")

    def test_a_folder_without_a_manifest_or_with_another_name(self):
        path = self.folder()
        (path / "manifest.json").unlink()
        with self.assertRaisesRegex(ManifestError, "no manifest.json"):
            app_adopt.adopt(self.root, "demo", "example.org")
        self.folder("other", name="renamed")
        with self.assertRaisesRegex(ManifestError, "Rename the folder"):
            app_adopt.adopt(self.root, "renamed", "example.org")

    def test_a_manifest_that_is_not_valid_is_refused(self):
        self.folder(document={"schema_version": 1, "app": {"name": "X"}})
        with self.assertRaises(ManifestError):
            app_adopt.adopt(self.root, "demo", "example.org")
        self.assertEqual(self.states(), {})

    def test_a_missing_file_blocks_it(self):
        self.folder(compose="services:\n  web:\n    image: nginx:1.27\n    env_file: missing.env\n")
        with self.assertRaisesRegex(ManifestError, "not complete"):
            app_adopt.adopt(self.root, "demo", "example.org")
        self.assertEqual(self.states(), {})

    def test_a_link_is_refused(self):
        path = self.folder()
        link = self.root / "alias"
        link.symlink_to(path)
        with self.assertRaisesRegex(ManifestError, "link"):
            app_adopt.adopt(self.root, "alias", "example.org")

    def test_a_core_name_is_refused(self):
        (self.root / "_lab/apps.json").write_text(json.dumps([{"slug": "demo", "hostname": ""}]))
        self.folder()
        with self.assertRaises(ManifestError):
            app_adopt.adopt(self.root, "demo", "example.org")
        self.assertEqual(self.states(), {})

    def test_findings_that_were_not_accepted_are_said(self):
        folder = self.folder(compose="services:\n  web:\n    image: nginx:1.27\n    privileged: true\n")
        result = app_adopt.adopt(self.root, "demo", "example.org")
        self.assertIn("not accepted", result["notices"][0])
        (self.root / "_lab/user-apps.json").unlink()
        (self.root / "_lab/apps.json").write_text("[]")
        (folder / "dependencies.json").write_text(json.dumps({"accepted_findings": ["web: runs privileged (high risk)"]}))
        self.assertEqual(app_adopt.adopt(self.root, "demo", "example.org")["notices"], [])

    def test_a_missing_update_layer_is_said(self):
        self.folder(document=manifest(integrations={"wud": True}))
        result = app_adopt.adopt(self.root, "demo", "example.org")
        self.assertIn("update layer", result["notices"][0])


class Command(Base):
    def run_cli(self, *argv):
        out = io.StringIO()
        with patch.object(sys, "argv", ["mlsk", "app", "adopt", *argv]), patch.object(cli_base, "apply_runtime"), \
                patch.object(cli_base, "require_root"), patch.object(cli_base, "ROOT", self.root), \
                patch.object(cli_base, "DOMAIN", "example.org"), \
                patch.object(backup_manager, "operation_lock", contextlib.nullcontext), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            cli_main.main()
        return out.getvalue()

    def test_the_command_registers_and_points_to_deploy(self):
        self.folder()
        text = self.run_cli("demo")
        self.assertIn("Demo is one of your applications again", text)
        self.assertIn("mlsk app deploy demo", text)

    def test_a_problem_is_an_error_exit(self):
        with self.assertRaises(SystemExit) as stopped:
            self.run_cli("missing")
        self.assertEqual(stopped.exception.code, 1)


if __name__ == "__main__":
    unittest.main()
