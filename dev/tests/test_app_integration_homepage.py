"""Offline Homepage draft preflight tests without changing user files."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import homepage_sync
from app_integration_homepage import homepage_draft_ready


def manifest(*, homepage=True, web=True, name="Website", slug="website", group="Other"):
    result = {
        "schema_version": 1,
        "app": {"name": name, "slug": slug, "group": group},
        "source": {"type": "compose", "file": "compose.yaml"},
        "web": ({"enabled": True, "service": "app", "port": 8080,
                 "subdomain": slug} if web else {"enabled": False}),
    }
    result["integrations"] = {"homepage": homepage}
    return result


class TestHomepageDraftPreflight(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "stacks"
        self.config = self.root / "homepage" / "config"
        self.config.mkdir(parents=True)

    def ready(self, value=None):
        return homepage_draft_ready(value if value is not None else manifest(),
                                    "example.org", self.root)

    def write_services(self, text):
        (self.config / "services.yaml").write_text(text, encoding="utf-8")

    def write_state(self, entries, *, version=1):
        (self.config / homepage_sync.STATE_NAME).write_text(
            json.dumps({"version": version, "entries": entries}), encoding="utf-8")

    def test_empty_config_allows_future_entry_without_writing(self):
        before = set(self.root.rglob("*"))
        self.assertTrue(self.ready())
        self.assertEqual(set(self.root.rglob("*")), before)
        self.assertFalse((self.root / "_lab").exists())

    def test_compatible_existing_group(self):
        text = '- Other:\n    - Existing:\n        href: "https://old.example.org"\n'
        self.write_services(text)
        self.assertTrue(self.ready())
        self.assertEqual((self.config / "services.yaml").read_text(), text)

    def test_existing_unrelated_managed_entry(self):
        self.write_state({"old": {"name": "Old", "group": "Other", "fields": {}}})
        self.assertTrue(self.ready())

    def test_manual_name_collision_blocks(self):
        self.write_services('- Other:\n    - Website:\n        href: "https://elsewhere"\n')
        self.assertFalse(self.ready())

    def test_existing_managed_slug_blocks_even_if_hidden_from_yaml(self):
        self.write_state({"website": {"name": "Previous", "group": "Other"}})
        self.assertFalse(self.ready())

    def test_managed_name_collision_blocks_even_if_hidden_from_yaml(self):
        self.write_state({"other": {"name": "Website", "group": "Other"}})
        self.assertFalse(self.ready())

    def test_duplicate_existing_names_block(self):
        self.write_services(
            '- Other:\n    - Repeated:\n        href: "https://one"\n'
            '- Custom:\n    - Repeated:\n        href: "https://two"\n')
        self.assertFalse(self.ready())

    def test_invalid_yaml_blocks(self):
        self.write_services('- Other: [invalid')
        self.assertFalse(self.ready())

    def test_unsupported_existing_group_layout_blocks(self):
        self.write_services('- {Other: []}\n')
        self.assertFalse(self.ready())

    def test_invalid_json_state_blocks(self):
        (self.config / homepage_sync.STATE_NAME).write_text("{broken")
        self.assertFalse(self.ready())

    def test_unknown_state_version_blocks(self):
        self.write_state({}, version=2)
        self.assertFalse(self.ready())

    def test_malformed_state_entries_block(self):
        self.write_state({"other": "unexpected"})
        self.assertFalse(self.ready())

    def test_disabled_homepage_integration_is_not_checked_as_ready(self):
        self.assertFalse(self.ready(manifest(homepage=False)))

    def test_headless_app_not_ready_for_homepage(self):
        self.assertFalse(self.ready(manifest(homepage=False, web=False)))

    def test_invalid_manifest_blocks(self):
        self.assertFalse(self.ready({}))

    def test_missing_homepage_directory_blocks(self):
        self.config.rmdir()
        (self.root / "homepage").rmdir()
        self.assertFalse(self.ready())

    def test_symlinked_services_file_blocks(self):
        external = self.root / "outside.yaml"
        external.write_text("- Other: []\n")
        (self.config / "services.yaml").symlink_to(external)
        self.assertFalse(self.ready())
        self.assertEqual(external.read_text(), "- Other: []\n")

    def test_symlinked_state_file_blocks(self):
        external = self.root / "outside.json"
        external.write_text('{"version": 1, "entries": {}}')
        (self.config / homepage_sync.STATE_NAME).symlink_to(external)
        self.assertFalse(self.ready())

    def test_symlinked_config_folder_blocks(self):
        target = self.root / "real-config"
        self.config.rename(target)
        self.config.symlink_to(target, target_is_directory=True)
        self.assertFalse(self.ready())

    def test_oversized_services_file_blocks(self):
        (self.config / "services.yaml").write_bytes(b" " * (2 * 1024 * 1024 + 1))
        self.assertFalse(self.ready())

    def test_reads_are_non_destructive_and_do_not_call_sync(self):
        self.write_services('- Other:\n    - Existing:\n        href: "https://old"\n')
        self.write_state({})
        files_before = {
            p.relative_to(self.root): p.read_bytes()
            for p in self.root.rglob("*") if p.is_file()
        }
        with patch.object(homepage_sync, "sync", side_effect=AssertionError("must not sync")):
            self.assertTrue(self.ready())
        files_after = {
            p.relative_to(self.root): p.read_bytes()
            for p in self.root.rglob("*") if p.is_file()
        }
        self.assertEqual(files_before, files_after)
        self.assertFalse((self.root / "_lab/homepage-sync.json").exists())


if __name__ == "__main__":
    unittest.main()
