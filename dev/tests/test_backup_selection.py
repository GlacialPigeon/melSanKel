"""What of a user application goes into the full backup: everything, all but some folders, or nothing (4.1, 4.2).

The choice must reach the backup plan (it was ignored before), and the paths are checked when the manifest is saved.
Nothing here needs Docker.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(Path(__file__).parent)]
import app_manifest
import app_registry
import backup_inventory
import backup_selection as selection

IMAGE = "ghcr.io/example/app:1.2.3"
CORE = {"slug": "pihole", "name": "Pi-hole", "group": "Core", "hostname": "", "url": "", "port": None,
        "internal_port": None, "hostnet": False, "path": "/", "scheme": "http", "always": True, "main": "app",
        "routes": [], "needs_hardware": False, "source": "", "notes": [], "login": ""}


def manifest(slug="demo", integrations=None, backup=None):
    document = {"schema_version": 1, "app": {"name": slug.title(), "slug": slug},
                "source": {"type": "compose", "file": "compose.yaml"}, "web": {"enabled": False}}
    if integrations is not None:
        document["integrations"] = integrations
    if backup is not None:
        document["backup"] = backup
    return document


def folder(root: Path, slug: str) -> Path:
    path = root / slug
    path.mkdir()
    (path / "compose.yaml").write_text("services:\n  app:\n    image: " + IMAGE + "\n")
    (path / ".env").write_text("")
    (path / ".env").chmod(0o600)
    (path / "data").mkdir()
    (path / "data" / "big.bin").write_text("big")
    (path / "config").mkdir()
    (path / "config" / "a.conf").write_text("a")
    return path


class Validation(unittest.TestCase):
    def test_paths_are_normalised_sorted_and_not_repeated(self):
        self.assertEqual(selection.validate_exclude(["b/", "a", "a", "./c"]), ["a", "b", "c"])
        self.assertEqual(selection.validate_exclude(None), [])

    def test_a_path_inside_another_is_dropped(self):
        self.assertEqual(selection.validate_exclude(["data", "data/cache"]), ["data"])

    def test_refused_paths(self):
        for bad in ("/etc", "../x", "a/../../x", "~/x", "data/*", "da?ta", "a\\b", "", " a", ".", "compose.yaml",
                    ".env", "manifest.json", "compose.override.yaml", 5):
            with self.subTest(bad=bad), self.assertRaises(selection.SelectionError):
                selection.validate_exclude([bad])

    def test_a_list_is_needed_and_it_is_limited(self):
        with self.assertRaises(selection.SelectionError):
            selection.validate_exclude("data")
        with self.assertRaises(selection.SelectionError):
            selection.validate_exclude([f"d{n}" for n in range(selection.MAX_EXCLUDES + 1)])

    def test_section_knows_only_exclude(self):
        self.assertEqual(selection.validate_section({}), {"exclude": []})
        with self.assertRaises(selection.SelectionError):
            selection.validate_section({"include": True})
        with self.assertRaises(selection.SelectionError):
            selection.validate_section(["data"])


class InManifest(unittest.TestCase):
    def test_exclude_is_kept_and_reaches_the_registry_entry(self):
        result = app_manifest.validate_manifest(manifest(backup={"exclude": ["data", "cache/"]}))
        self.assertEqual(result["backup"], {"exclude": ["cache", "data"]})
        self.assertEqual(app_manifest.registry_entry(result, "example.org")["backup_exclude"], ["cache", "data"])

    def test_no_exclude_leaves_the_manifest_as_before(self):
        result = app_manifest.validate_manifest(manifest(backup={}))
        self.assertNotIn("backup", result)
        self.assertEqual(app_manifest.registry_entry(result, "example.org")["backup_exclude"], [])

    def test_exclude_needs_the_application_in_the_backup(self):
        with self.assertRaises(app_manifest.ManifestError):
            app_manifest.validate_manifest(manifest(integrations={"backup": False}, backup={"exclude": ["data"]}))

    def test_bad_path_is_a_manifest_error(self):
        with self.assertRaises(app_manifest.ManifestError):
            app_manifest.validate_manifest(manifest(backup={"exclude": ["../x"]}))


class Modes(unittest.TestCase):
    def entry(self, **extra):
        return {"slug": "demo", "deployment": "prepared", "integrations": {}, **extra}

    def test_modes(self):
        self.assertEqual(selection.mode(self.entry()), "everything")
        self.assertEqual(selection.mode(self.entry(backup_exclude=["data"])), "partial")
        self.assertEqual(selection.mode(self.entry(integrations={"backup": False})), "nothing")

    def test_core_services_are_always_in_and_never_cut(self):
        core = {"slug": "pihole", "integrations": {"backup": False}, "backup_exclude": ["data"]}
        self.assertTrue(selection.included(core))
        self.assertEqual(selection.excluded_paths(core), [])


class InThePlan(unittest.TestCase):
    """The bug of 4.1: the choice had no effect, the whole folder of every application went into the backup."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="melsankel-selection-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / "stacks"
        (self.root / "_lab").mkdir(parents=True)
        (self.root / "_lab/apps.json").write_text(json.dumps([CORE]))
        folder(self.root, "pihole")

    def add(self, slug, **parts):
        app_registry.register(self.root, app_manifest.validate_manifest(manifest(slug, **parts)), "example.org")
        folder(self.root, slug)
        app_registry.set_deployment(self.root, slug, "prepared")

    def plan(self):
        config = self.base / "config.toml"
        config.write_text("synthetic")
        backups = self.base / "backups"
        backups.mkdir(exist_ok=True)
        apps = json.loads((self.root / "_lab/apps.json").read_text())
        return backup_inventory.plan(self.root, apps, {}, config, backups, inspect=False), backups

    def names(self):
        plan, backups = self.plan()
        return {name for name, _ in backup_inventory.entries(plan, backups)}

    def test_an_application_that_says_no_is_not_in_the_backup(self):
        self.add("keep")
        self.add("skip", integrations={"backup": False})
        plan, backups = self.plan()
        self.assertIn("keep", plan["apps"])
        self.assertNotIn("skip", plan["apps"])
        self.assertIn("pihole", plan["apps"])
        names = {name for name, _ in backup_inventory.entries(plan, backups)}
        self.assertIn("keep/compose.yaml", names)
        self.assertFalse([name for name in names if name.startswith("skip/")])

    def test_left_out_folders_are_missing_and_the_rest_is_there(self):
        self.add("part", backup={"exclude": ["data"]})
        names = self.names()
        self.assertIn("part/config/a.conf", names)
        self.assertIn("part/compose.yaml", names)
        self.assertFalse([name for name in names if name.startswith("part/data")])
        root = next(item for item in self.plan()[0]["roots"] if item["archive"] == "part")
        self.assertEqual(selection.missing_paths(root), ["data"])

    def test_an_application_without_a_choice_is_whole(self):
        self.add("whole")
        self.assertIn("whole/data/big.bin", self.names())

    def test_core_services_are_whole(self):
        self.assertIn("pihole/data/big.bin", self.names())


class FromADraft(unittest.TestCase):
    def test_the_choice_made_at_creation_lands_in_the_manifest_and_the_registry(self):
        import app_drafts
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "stacks"
            (root / "_lab").mkdir(parents=True)
            (root / "_lab/apps.json").write_text("[]")
            source = Path(tmp) / "src"
            source.mkdir()
            (source / "compose.yaml").write_text("services:\n  app:\n    image: " + IMAGE + "\n")
            app_drafts.create_compose(root, source / "compose.yaml", "Demo", "demo", "example.org",
                                      backup_exclude=["downloads"])
            entry = next(item for item in json.loads((root / "_lab/apps.json").read_text()) if item["slug"] == "demo")
            self.assertEqual(entry["backup_exclude"], ["downloads"])
            saved = json.loads((root / "_lab/app-drafts/demo/manifest.json").read_text())
            self.assertEqual(saved["backup"], {"exclude": ["downloads"]})
            app_drafts.create_image(root, "nginx:1.27", "Site", "site", "example.org", integrations={"backup": False})
            site = next(item for item in json.loads((root / "_lab/apps.json").read_text()) if item["slug"] == "site")
            self.assertIs(site["integrations"]["backup"], False)


if __name__ == "__main__":
    unittest.main()
