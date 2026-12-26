"""Homepage selection respects user app deployment lifecycle."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from homepage_sync import wanted


class HomepageUserApps(unittest.TestCase):
    def entry(self, state="saved", homepage=True):
        return {"slug": "mealie", "name": "Mealie",
                "group": "Other", "url": "https://mealie.example.org",
                "always": False, "deployment": state,
                "integrations": {"homepage": homepage}}

    def test_saved_not_shown(self):
        self.assertEqual(wanted([self.entry()]), [])

    def test_deployed_shown_when_enabled(self):
        self.assertEqual([x["slug"] for x in wanted([self.entry("deployed")])],
                         ["mealie"])

    def test_deployed_hidden_when_disabled(self):
        self.assertEqual(wanted([self.entry("deployed", False)]), [])

    def test_the_chosen_group_and_icon_are_shown(self):
        entry = wanted([{**self.entry("deployed"), "group": "Documents", "icon": "mealie"}])[0]
        self.assertEqual((entry["group"], entry["fields"]["icon"]), ("Documents", "mealie"))
        plain = {**self.entry("deployed"), "group": ""}
        entry = wanted([plain])[0]
        self.assertEqual((entry["group"], entry["fields"]["icon"], entry["fields"]["description"]), ("Applications", "mdi-web", ""))

    def test_the_description_comes_from_the_manifest(self):
        from app_manifest import ManifestError, registry_entry, validate_manifest
        document = {"schema_version": 1, "app": {"name": "Immich", "slug": "immich", "description": " Files: \"photos\" & more "},
                    "source": {"type": "compose", "file": "compose.yaml"}, "web": {"enabled": True, "service": "app", "port": 80, "subdomain": "immich"}}
        entry = registry_entry(document, "example.org")
        shown = wanted([{**entry, "deployment": "deployed"}])[0]
        self.assertEqual(shown["fields"]["description"], 'Files: "photos" & more')
        import yaml
        import homepage_sync
        services = yaml.safe_load(homepage_sync._insert("", [shown]))
        self.assertEqual(services[0]["Applications"][0]["Immich"]["description"], 'Files: "photos" & more')
        self.assertEqual(validate_manifest({**document, "app": {"name": "Immich", "slug": "immich"}})["app"]["description"], "")
        for wrong in ("x" * 81, "two\nlines", 5):
            with self.assertRaises(ManifestError):
                validate_manifest({**document, "app": {**document["app"], "description": wrong}})

    def test_core_always_visible(self):
        core = {"slug": "vaultwarden", "name": "Vaultwarden",
                "group": "Security", "url": "https://vault.example.org",
                "always": True}
        self.assertEqual(len(wanted([core])), 1)


if __name__ == "__main__":
    unittest.main()
