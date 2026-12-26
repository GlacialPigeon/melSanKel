"""AutoKuma saved-app static-monitor readiness, tested without Docker or writes."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from app_integration_kuma import autokuma_draft_ready


ENV = (
    'AUTOKUMA__KUMA__USERNAME="operator"\n'
    'AUTOKUMA__KUMA__PASSWORD="not-for-output"\n'
    'AUTOKUMA__STATIC_MONITORS="/monitors"\n'
    'AUTOKUMA__FILES__ENABLED="true"\n'
    'AUTOKUMA__DOCKER__ENABLED="false"\n'
    'AUTOKUMA__ON_DELETE="keep"\n'
)


def manifest(*, web=True, enabled=True, name="Website", slug="website"):
    return {
        "schema_version": 1,
        "app": {"name": name, "slug": slug},
        "source": {"type": "compose", "file": "compose.yaml"},
        "web": ({"enabled": True, "service": "app", "port": 8080,
                 "subdomain": slug} if web else {"enabled": False}),
        "integrations": {"kuma": enabled},
    }


class TestAutoKumaDraftPreflight(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "stacks"
        self.auto = self.root / "autokuma"
        self.monitors = self.auto / "monitors"
        self.monitors.mkdir(parents=True)
        (self.auto / ".env").write_text(ENV, encoding="utf-8")

    def ready(self, request=None):
        return autokuma_draft_ready(
            request if request is not None else manifest(), "example.org",
            self.root)

    def monitor(self, slug, *, name="Existing", url="https://old.example.org",
                kind="http", active=False):
        path = self.monitors / (slug + ".json")
        path.write_text(json.dumps({
            "type": kind, "name": name, "url": url, "active": active,
        }), encoding="utf-8")
        return path

    def test_empty_static_inventory_is_available(self):
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        self.assertTrue(self.ready())
        self.assertEqual(
            before,
            {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})

    def test_existing_unrelated_monitor_is_allowed(self):
        self.monitor("other")
        self.assertTrue(self.ready())

    def test_existing_tag_metadata_is_not_an_http_monitor_collision(self):
        (self.monitors / "other.json").write_text(
            json.dumps({"type": "tag", "name": "Website", "color": "#0ff"}))
        self.assertTrue(self.ready())

    def test_duplicate_filename_is_blocked(self):
        self.monitor("website", name="Different")
        self.assertFalse(self.ready())

    def test_duplicate_filename_symlink_is_blocked(self):
        external = self.root / "outside.json"
        external.write_text(json.dumps({"type": "http", "name": "Outside"}))
        (self.monitors / "website.json").symlink_to(external)
        self.assertFalse(self.ready())
        self.assertTrue(external.exists())

    def test_monitor_name_collision_is_blocked_case_insensitively(self):
        self.monitor("other", name="WEBSITE")
        self.assertFalse(self.ready())

    def test_monitor_url_collision_is_blocked(self):
        self.monitor("other", name="Different", url="https://website.example.org")
        self.assertFalse(self.ready())

    def test_monitor_url_with_trailing_slash_is_blocked(self):
        self.monitor("other", name="Different", url="https://website.example.org/")
        self.assertFalse(self.ready())

    def test_invalid_monitor_json_blocks(self):
        (self.monitors / "other.json").write_text("{bad", encoding="utf-8")
        self.assertFalse(self.ready())

    def test_monitor_array_blocks(self):
        (self.monitors / "other.json").write_text("[]")
        self.assertFalse(self.ready())

    def test_invalid_monitor_schema_blocks(self):
        (self.monitors / "other.json").write_text('{"name":"Other"}')
        self.assertFalse(self.ready())

    def test_too_many_monitor_files_block(self):
        from app_integration_kuma import MAX_MONITOR_FILES
        for n in range(MAX_MONITOR_FILES + 1):
            (self.monitors / ("file-" + str(n) + ".txt")).touch()
        self.assertFalse(self.ready())

    def test_oversized_monitor_file_blocks(self):
        (self.monitors / "other.json").write_bytes(b" " * (256 * 1024 + 1))
        self.assertFalse(self.ready())

    def test_monitor_symlink_is_blocked(self):
        external = self.root / "outside.json"
        external.write_text(json.dumps({"type": "http", "name": "Outside"}))
        (self.monitors / "other.json").symlink_to(external)
        self.assertFalse(self.ready())

    def test_monitor_folder_symlink_is_blocked(self):
        actual = self.auto / "original"
        self.monitors.rename(actual)
        self.monitors.symlink_to(actual, target_is_directory=True)
        self.assertFalse(self.ready())

    def test_missing_monitor_folder_blocks(self):
        self.monitors.rmdir()
        self.assertFalse(self.ready())

    def test_missing_environment_file_blocks(self):
        (self.auto / ".env").unlink()
        self.assertFalse(self.ready())

    def test_env_symlink_blocks(self):
        external = self.root / "outside.env"
        external.write_text(ENV)
        (self.auto / ".env").unlink()
        (self.auto / ".env").symlink_to(external)
        self.assertFalse(self.ready())

    def test_disabled_static_monitors_blocks(self):
        (self.auto / ".env").write_text(
            ENV.replace('AUTOKUMA__FILES__ENABLED="true"',
                        'AUTOKUMA__FILES__ENABLED="false"'))
        self.assertFalse(self.ready())

    def test_docker_discovery_enabled_blocks(self):
        (self.auto / ".env").write_text(
            ENV.replace('AUTOKUMA__DOCKER__ENABLED="false"',
                        'AUTOKUMA__DOCKER__ENABLED="true"'))
        self.assertFalse(self.ready())

    def test_missing_static_path_blocks(self):
        (self.auto / ".env").write_text(
            ENV.replace('AUTOKUMA__STATIC_MONITORS="/monitors"', ""))
        self.assertFalse(self.ready())

    def test_on_delete_policy_change_blocks(self):
        (self.auto / ".env").write_text(
            ENV.replace('AUTOKUMA__ON_DELETE="keep"',
                        'AUTOKUMA__ON_DELETE="delete"'))
        self.assertFalse(self.ready())

    def test_duplicate_environment_key_blocks(self):
        (self.auto / ".env").write_text(
            ENV + 'AUTOKUMA__DOCKER__ENABLED="false"\n')
        self.assertFalse(self.ready())

    def test_malformed_environment_value_blocks_without_leaks(self):
        (self.auto / ".env").write_text(
            ENV.replace('AUTOKUMA__FILES__ENABLED="true"',
                        'AUTOKUMA__FILES__ENABLED="not-finished'))
        self.assertFalse(self.ready())

    def test_disabled_integration_is_not_ready(self):
        self.assertFalse(self.ready(manifest(enabled=False)))

    def test_headless_monitor_is_not_yet_supported(self):
        self.assertFalse(self.ready(manifest(web=False)))

    def test_invalid_manifest_blocks(self):
        self.assertFalse(self.ready({}))

    def test_no_mutating_api_or_monitor_activation(self):
        self.monitor("other")
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        with patch("pathlib.Path.write_text", side_effect=AssertionError("no write")), \
             patch("pathlib.Path.write_bytes", side_effect=AssertionError("no write")):
            self.assertTrue(self.ready())
        self.assertEqual(
            before,
            {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})
        self.assertNotIn("not-for-output", str(self.ready()))


if __name__ == "__main__":
    unittest.main()
