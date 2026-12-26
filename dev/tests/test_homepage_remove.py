"""Homepage: removing the entry that melSanKel made, and nothing else."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import homepage_sync as page

ENTRY = {"slug": "demo", "name": "Demo", "group": "Network",
         "fields": {"href": "https://demo.x", "icon": "mdi-web", "description": "", "siteMonitor": "https://demo.x"}}
START = '# mine\n- Network:\n    - Pi-hole:\n        href: "https://pihole.x"\n- Mine:\n    - Blog:\n        href: "https://b"\n'


class RemoveTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = self.root / "homepage/config"
        self.config.mkdir(parents=True)
        (self.config / "services.yaml").write_text(page._insert(START, [ENTRY]))
        self.state = self.config / page.STATE_NAME
        self.state.write_text(json.dumps({"version": 1, "entries": {
            "demo": {"name": "Demo", "group": "Network", "fields": page._clean(ENTRY["fields"])}}}))

    def text(self):
        return (self.config / "services.yaml").read_text()

    def test_removes_only_its_own_entry_and_keeps_comments(self):
        self.assertEqual(page.remove(self.root, "demo"), "removed")
        self.assertEqual(self.text(), START)
        self.assertNotIn("demo", json.loads(self.state.read_text())["entries"])

    def test_the_last_entry_of_a_group_takes_the_empty_group_with_it(self):
        """A group made only for the application (Other) must not stay behind as an empty group (and block the removal)."""
        other = dict(ENTRY, slug="whoami", name="Whoami", group="Other")
        (self.config / "services.yaml").write_text(START)
        (self.config / "services.yaml").write_text(page._insert(START, [other]))
        self.state.write_text(json.dumps({"version": 1, "entries": {
            "whoami": {"name": "Whoami", "group": "Other", "fields": page._clean(other["fields"])}}}))
        self.assertIn("- Other:", self.text())
        self.assertEqual(page.remove(self.root, "whoami"), "removed")
        self.assertEqual(self.text(), START)
        self.assertEqual(json.loads(self.state.read_text())["entries"], {})

    def test_a_group_with_other_entries_stays(self):
        other = [dict(ENTRY, slug="a", name="A", group="Other"), dict(ENTRY, slug="b", name="B", group="Other")]
        (self.config / "services.yaml").write_text(page._insert(START, other))
        self.state.write_text(json.dumps({"version": 1, "entries": {
            "a": {"name": "A", "group": "Other", "fields": page._clean(ENTRY["fields"])},
            "b": {"name": "B", "group": "Other", "fields": page._clean(ENTRY["fields"])}}}))
        self.assertEqual(page.remove(self.root, "a"), "removed")
        self.assertIn("- Other:", self.text())
        self.assertIn("B:", self.text())
        self.assertNotIn("A:", self.text())

    def test_a_changed_entry_stays(self):
        (self.config / "services.yaml").write_text(self.text().replace("mdi-web", "mdi-star"))
        self.assertEqual(page.remove(self.root, "demo"), "kept")
        self.assertIn("mdi-star", self.text())
        self.assertIn("demo", json.loads(self.state.read_text())["entries"])

    def test_an_entry_the_person_made_is_not_ours(self):
        self.state.write_text(json.dumps({"version": 1, "entries": {}}))
        self.assertEqual(page.remove(self.root, "demo"), "absent")
        self.assertIn("Demo", self.text())

    def test_entry_removed_by_the_person_only_clears_the_state(self):
        (self.config / "services.yaml").write_text(START)
        self.assertEqual(page.remove(self.root, "demo"), "kept")  # nothing matching: left untouched
        self.assertEqual(self.text(), START)

    def test_broken_yaml_is_refused_and_untouched(self):
        (self.config / "services.yaml").write_text("- [unclosed\n")
        self.assertEqual(page.remove(self.root, "demo"), "refused")
        self.assertEqual(self.text(), "- [unclosed\n")

    def test_without_homepage_files_nothing_happens(self):
        self.state.unlink()
        self.assertEqual(page.remove(self.root, "demo"), "absent")


if __name__ == "__main__":
    unittest.main()
