"""Contract for every core service in src/services/: a new service file is checked by the same rules."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "dev/tests"))
import catalogue
import plugins
from _sample_config import sample_config

SERVICES = plugins.load("services")


class ServiceContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        catalogue.configure(sample_config())
        cls.apps = catalogue.build()

    def test_every_service_creates_exactly_its_own_app(self):
        self.assertEqual([a.slug for a in self.apps], [m.ID for m in SERVICES])

    def test_orders_are_unique_numbers(self):
        orders = [getattr(m, "ORDER", 100) for m in SERVICES]
        self.assertEqual(len(orders), len(set(orders)), "two services have the same ORDER: port numbers depend on it")

    def test_changelog_is_a_fixed_https_page(self):
        for m in SERVICES:
            with self.subTest(service=m.ID):
                self.assertRegex(m.CHANGELOG, r"^https://")

    def test_ids_are_folder_names(self):
        for m in SERVICES:
            with self.subTest(service=m.ID):
                self.assertRegex(m.ID, r"^[a-z0-9]+(-[a-z0-9]+)*$")

    def test_each_app_is_complete(self):
        for a in self.apps:
            with self.subTest(service=a.slug):
                self.assertTrue(a.name and a.group and a.login)
                self.assertTrue(a.compose["services"])
                for name, s in a.compose["services"].items():
                    self.assertTrue(s["image"], name)
                    self.assertTrue(s["container_name"].startswith("mlsk-"), name)
                self.assertTrue(a.hostname.endswith("." + catalogue.DOMAIN))

    def test_hostname_follows_the_declared_name(self):
        for m in SERVICES:
            with self.subTest(service=m.ID):
                app = next(a for a in self.apps if a.slug == m.ID)
                self.assertEqual(app.hostname.split(".")[0], getattr(m, "HOSTNAME", m.ID))

    def test_core_set_follows_enabled(self):
        for channel in ("ntfy", "telegram", "both"):
            with self.subTest(channel=channel):
                cfg = sample_config()
                cfg["notifications"] = {"channel": channel}
                catalogue.configure(cfg)
                expected = {m.ID for m in SERVICES if not hasattr(m, "EXTRA") and not hasattr(m, "EXTRA_OF") and getattr(m, "enabled", lambda c, o: True)(channel, ["tailscale"])}
                self.assertEqual(catalogue.core_slugs(), expected)
        catalogue.configure(sample_config())

    def test_changelogs_cover_exactly_the_core(self):
        self.assertEqual(set(catalogue.CHANGELOGS), set(catalogue.ALWAYS))
        self.assertEqual(set(catalogue.ALWAYS), {m.ID for m in SERVICES})


if __name__ == "__main__":
    unittest.main()
