"""A person's own application folder: .env and configuration files travel with the Compose file."""
from __future__ import annotations

import json
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(Path(__file__).parent)]
import app_deploy
import app_drafts
import app_image
import app_import
import app_install
import app_tree
import catalogue
from app_manifest import ManifestError
from _sample_config import sample_config

COMPOSE = ("services:\n  app:\n    image: ghcr.io/example/app:1.2.3\n    env_file: .env\n"
           "    volumes:\n      - ./config:/config\n")


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="melsankel-folder-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.source = self.base / "mine"
        (self.source / "config").mkdir(parents=True)
        (self.source / "compose.yaml").write_text(COMPOSE)
        (self.source / ".env").write_text("SECRET=hunter2\n")
        (self.source / ".env").chmod(0o644)
        (self.source / "config" / "app.conf").write_text("listen = 80\n")
        (self.source / "config" / "run.sh").write_text("#!/bin/sh\n")
        (self.source / "config" / "run.sh").chmod(0o755)
        (self.base / "out").mkdir()

    def prepare(self, **kw):
        return app_import.prepare(self.source / "compose.yaml", self.base / "out" / "stage", "Demo", "demo",
                                  "app", 80, None, include_folder=True, **kw)


class ImportTests(Base):
    def test_whole_folder_is_copied_with_a_private_env_and_original_modes(self):
        self.prepare(accept_review=True)
        stage = self.base / "out" / "stage"
        self.assertEqual((stage / "config/app.conf").read_text(), "listen = 80\n")
        self.assertEqual(stat.S_IMODE((stage / ".env").stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE((stage / "config/run.sh").stat().st_mode), 0o755)
        self.assertEqual((self.source / "compose.yaml").read_text(), COMPOSE)
        self.assertEqual(stat.S_IMODE((self.source / ".env").stat().st_mode), 0o644)  # the source is never changed

    def test_without_include_folder_only_the_compose_file_is_taken(self):
        app_import.prepare(self.source / "compose.yaml", self.base / "out" / "stage", "Demo", "demo", "app", 80)
        self.assertFalse((self.base / "out" / "stage" / "config").exists())
        self.assertFalse((self.base / "out" / "stage" / ".env").exists())

    def test_reserved_names_in_the_folder_are_refused_with_the_name(self):
        for name in ("manifest.json", "README.txt", "compose.melsankel.yaml", "dependencies.json"):
            (self.source / name).write_text("mine")
            with self.assertRaisesRegex(ManifestError, name):
                self.prepare()
            (self.source / name).unlink()

    def test_symbolic_links_and_special_files_are_refused(self):
        (self.source / "config" / "link").symlink_to("/etc/passwd")
        with self.assertRaisesRegex(ManifestError, "symbolic link: config/link"):
            self.prepare()
        (self.source / "config" / "link").unlink()
        import os
        os.mkfifo(self.source / "config" / "pipe")
        with self.assertRaisesRegex(ManifestError, "not a regular file"):
            self.prepare()

    def test_a_symbolic_link_env_is_refused(self):
        (self.source / ".env").unlink()
        (self.source / ".env").symlink_to("/etc/hostname")
        with self.assertRaisesRegex(ManifestError, "symbolic link"):
            self.prepare()

    def test_a_folder_that_is_too_large_is_refused_and_nothing_is_left_behind(self):
        with patch.object(app_tree, "MAX_EXTRA_FILES", 1):
            with self.assertRaisesRegex(ManifestError, "too large"):
                self.prepare()
        self.assertEqual(list((self.base / "out").iterdir()), [])

    def test_review_is_recorded_only_when_the_person_accepted_it(self):
        self.prepare()
        record = json.loads((self.base / "out/stage/dependencies.json").read_text())
        self.assertNotIn("accepted_findings", record)
        self.assertTrue(record["requires_review"])

    def test_a_missing_file_is_not_acceptable(self):
        (self.source / ".env").unlink()
        with self.assertRaisesRegex(ManifestError, "not complete"):
            self.prepare(accept_review=True)


class ReadinessTests(Base):
    def ready(self, stage):
        with patch.object(app_deploy, "docker_bindings", return_value=[]):
            return app_deploy.check_staged(stage)

    def test_findings_block_until_accepted_and_only_for_exactly_those_findings(self):
        self.prepare()
        stage = self.base / "out/stage"
        first = self.ready(stage)
        self.assertFalse(first["ready"])
        self.assertIn("require review", first["reason"])
        shutil_stage = self.base / "out/accepted"
        app_import.prepare(self.source / "compose.yaml", shutil_stage, "Demo", "demo", "app", 80,
                           include_folder=True, accept_review=True)
        self.assertTrue(self.ready(shutil_stage)["ready"])
        (shutil_stage / "compose.yaml").write_text(COMPOSE + "secrets:\n  s:\n    file: ./config/app.conf\n")
        self.assertFalse(self.ready(shutil_stage)["ready"])  # a new finding was never agreed to

    def test_a_missing_env_file_always_blocks(self):
        self.prepare(accept_review=True)
        (self.base / "out/stage/.env").unlink()
        self.assertFalse(self.ready(self.base / "out/stage")["ready"])


class InstallTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="melsankel-folder-install-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "stacks"
        self.root.mkdir()
        catalogue.render(self.root, permissions=False, config=sample_config())
        self.domain = sample_config()["domain"]["name"]
        source = Path(temp.name) / "mine"
        (source / "config").mkdir(parents=True)
        (source / "compose.yaml").write_text(COMPOSE)
        (source / ".env").write_text("SECRET=hunter2\n")
        (source / "config" / "app.conf").write_text("listen = 80\n")
        self.source = source

    def draft(self):
        return app_drafts.create_compose(self.root, self.source / "compose.yaml", "Demo", "demo", self.domain,
                                         service="app", port=80, include_folder=True, accept_review=True)

    def test_a_draft_becomes_a_prepared_project_with_every_file_and_the_layer(self):
        result = self.draft()
        with patch.object(app_deploy, "docker_bindings", return_value=[]):
            prepared = app_install.prepare_registered(Path(result["path"]), self.root, with_wud=True)
        project = self.root / "demo"
        self.assertEqual(prepared["state"], "prepared")
        self.assertEqual((project / "config/app.conf").read_text(), "listen = 80\n")
        self.assertEqual(stat.S_IMODE((project / ".env").stat().st_mode), 0o600)
        self.assertEqual((project / ".env").read_text(), "SECRET=hunter2\n")
        layer = (project / "compose.melsankel.yaml").read_text()
        self.assertIn("wud.compose.file: " + str(project / "compose.melsankel.yaml"), layer)
        self.assertIn("mlsk_lab", layer)
        self.assertEqual((project / "compose.yaml").read_text(), COMPOSE)

    def test_a_failed_draft_is_removed_file_for_file_and_can_be_saved_again(self):
        with patch.object(app_drafts, "register", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                self.draft()
        self.assertFalse((self.root / "_lab/app-drafts/demo").exists())
        self.assertEqual(self.draft()["slug"], "demo")

    def test_rollback_recognises_only_exactly_what_was_published(self):
        project = self.root / "p"
        (project / "config").mkdir(parents=True)
        names = ("compose.yaml", "manifest.json", "dependencies.json", "README.txt", ".env",
                 ".melsankel-state.json", "config/app.conf")
        for name in names:
            (project / name).write_text(name)
        hashes = {name: app_install._digest(project / name) for name in names}
        manifest = {"x": 1}
        with patch("app_manifest.validate_manifest", return_value=manifest):
            (project / "manifest.json").write_text(json.dumps(manifest))
            hashes["manifest.json"] = app_install._digest(project / "manifest.json")
            (project / ".melsankel-state.json").write_text(json.dumps(
                {"schema_version": 1, "state": "prepared", "docker_started": False, "integrated": False}))
            hashes[".melsankel-state.json"] = app_install._digest(project / ".melsankel-state.json")
            self.assertTrue(app_install._safe_to_remove_prepared(project, manifest, hashes))
            (project / "config" / "runtime.db").write_text("data written by an application")
            self.assertFalse(app_install._safe_to_remove_prepared(project, manifest, hashes))
            (project / "config" / "runtime.db").unlink()
            (project / "config" / "app.conf").write_text("changed")
            self.assertFalse(app_install._safe_to_remove_prepared(project, manifest, hashes))


class ImageExtrasTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)

    def test_data_path_and_variables_become_a_volume_and_a_private_env(self):
        import yaml
        app_image.prepare_image("ghcr.io/example/app:1.2.3", self.out / "s", "Demo", "demo", port=80,
                                data_path="/data", env={"TZ": "Europe/Ljubljana", "TOKEN": "a=b c"})
        compose = yaml.safe_load((self.out / "s/compose.yaml").read_text())
        self.assertEqual(compose["services"]["app"]["volumes"], ["./data:/data"])
        self.assertEqual(compose["services"]["app"]["env_file"], [".env"])
        self.assertEqual((self.out / "s/.env").read_text(), "TZ=Europe/Ljubljana\nTOKEN=a=b c\n")
        self.assertEqual(stat.S_IMODE((self.out / "s/.env").stat().st_mode), 0o600)
        record = json.loads((self.out / "s/dependencies.json").read_text())
        self.assertEqual(record["accepted_findings"], ["app: uses env_file", "app: uses volumes"])

    def test_unsafe_data_paths_and_variables_are_refused(self):
        for kwargs in ({"data_path": "data"}, {"data_path": "/a/../b"}, {"data_path": "/a:b"},
                       {"env": {"1BAD": "x"}}, {"env": {"A": "x\nB=y"}}, {"env": {"A b": "x"}}):
            with self.assertRaises(ManifestError):
                app_image.prepare_image("ghcr.io/example/app:1.2.3", self.out / "x", "Demo", "demo", **kwargs)
            self.assertFalse((self.out / "x").exists())

    def test_nothing_extra_is_written_unless_asked(self):
        app_image.prepare_image("ghcr.io/example/app:1.2.3", self.out / "p", "Demo", "demo")
        self.assertFalse((self.out / "p/.env").exists())


if __name__ == "__main__":
    unittest.main()
