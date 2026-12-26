"""Offline WUD opt-in preflight, with the existing WUD API replaced by a fake."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

import app_integration_wud as wud
import wud_api

GOOD_ENV = (
    'WUD_WATCHER_LOCAL_WATCHBYDEFAULT="false"\n'
    'WUD_WATCHER_LOCAL_WATCHALL="true"\n'
    'WUD_WATCHER_LOCAL_WATCHEVENTS="true"\n'
    'WUD_TRIGGER_DOCKERCOMPOSE_MEL_AUTO="false"\n'
    'WUD_TRIGGER_DOCKERCOMPOSE_MEL_ROLLBACK="true"\n'
    'WUD_TRIGGER_DOCKERCOMPOSE_MEL_STRICT_DIGEST="true"\n'
    'WUD_AUTH_ADMIN_USER="operator"\n'
    'WUD_AUTH_ADMIN_PASSWORD="private-secret"\n'
)


def manifest(enabled=True, web=True):
    return {
        "schema_version": 1,
        "app": {"name": "My App", "slug": "my-app"},
        "source": {"type": "compose", "file": "compose.yaml"},
        "web": ({"enabled": True, "service": "web", "port": 8080,
                 "subdomain": "my-app"} if web else {"enabled": False}),
        "integrations": {"wud": enabled},
    }


class TestWudDraftReady(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "stacks"
        self.wuddir = self.root / "wud"
        self.wuddir.mkdir(parents=True)
        self.stage = Path(tmp.name) / "stage"
        self.stage.mkdir()
        self.compose = self.stage / "compose.yaml"
        self.compose.write_text(
            "services:\n  web:\n    image: nginx:1.28\n"
            "  database:\n    image: mariadb:11.4\n", encoding="utf-8")
        self.env = self.wuddir / ".env"
        self.write_env()
        self.config = {"paths": {"stacks_dir": str(self.root)},
                       "notifications": {"channel": "ntfy"}}

    def write_env(self, content=GOOD_ENV):
        self.env.write_text(content, encoding="utf-8")
        self.env.chmod(0o600)

    def check(self, *, channel="ntfy", m=None, triggers=None, cfg=None):
        self.config["notifications"]["channel"] = channel
        active = (wud_api.expected_triggers(channel) if triggers is None
                  else triggers)
        reader = Mock(return_value=active)
        result = wud.wud_draft_ready(
            manifest() if m is None else m, self.root, self.compose,
            config=self.config if cfg is None else cfg, trigger_reader=reader)
        return result, reader

    def test_plain_compose_can_receive_managed_labels(self):
        result, reader = self.check()
        self.assertTrue(result)
        reader.assert_called_once_with(self.root)

    def test_explicitly_enabled_mapping_labels_allowed(self):
        self.compose.write_text("services:\n  web:\n    image: nginx:1.28\n"
                                "    labels:\n      wud.watch: 'true'\n"
                                "      wud.watch.digest: 'true'\n")
        self.assertTrue(self.check()[0])

    def test_list_labels_allowed(self):
        self.compose.write_text("services:\n  web:\n    image: nginx:1.28\n"
                                "    labels:\n      - wud.watch=true\n")
        self.assertTrue(self.check()[0])

    def test_false_label_blocks(self):
        self.compose.write_text("services:\n  web:\n    image: nginx:1.28\n"
                                "    labels:\n      wud.watch: 'false'\n")
        self.assertFalse(self.check()[0])

    def test_false_digest_label_blocks(self):
        self.compose.write_text("services:\n  web:\n    image: nginx:1.28\n"
                                "    labels:\n      wud.watch.digest: 'false'\n")
        self.assertFalse(self.check()[0])

    def test_duplicate_list_label_blocks(self):
        self.compose.write_text("services:\n  web:\n    image: nginx:1.28\n"
                                "    labels:\n      - wud.watch=true\n"
                                "      - wud.watch=false\n")
        self.assertFalse(self.check()[0])

    def test_unknown_labels_preserved(self):
        content = ("services:\n  web:\n    image: nginx:1.28\n"
                   "    labels:\n      customer.example: original\n")
        self.compose.write_text(content)
        self.assertTrue(self.check()[0])
        self.assertEqual(self.compose.read_text(), content)

    def test_build_only_service_not_proven(self):
        self.compose.write_text("services:\n  web:\n    build: .\n")
        self.assertFalse(self.check()[0])

    def test_interpolated_image_not_proven(self):
        self.compose.write_text("services:\n  web:\n    image: '$" + "{IMAGE}'\n")
        self.assertFalse(self.check()[0])

    def test_headless_app_is_supported(self):
        self.assertTrue(self.check(m=manifest(web=False))[0])

    def test_disabled_integration_is_not_ready(self):
        result, reader = self.check(m=manifest(enabled=False))
        self.assertFalse(result)
        reader.assert_not_called()

    def test_invalid_manifest_blocks(self):
        self.assertFalse(self.check(m={})[0])

    def test_missing_wud_file_blocks(self):
        self.env.unlink()
        self.assertFalse(self.check()[0])

    def test_missing_wud_directory_blocks(self):
        self.env.unlink()
        self.wuddir.rmdir()
        self.assertFalse(self.check()[0])

    def test_symlinked_wud_directory_blocks(self):
        other = self.root / "wud-real"
        self.wuddir.rename(other)
        self.wuddir.symlink_to(other, target_is_directory=True)
        self.assertFalse(self.check()[0])

    def test_symlinked_env_blocks(self):
        other = self.root / "other-env"
        other.write_text(GOOD_ENV)
        other.chmod(0o600)
        self.env.unlink()
        self.env.symlink_to(other)
        self.assertFalse(self.check()[0])

    def test_public_env_blocks(self):
        self.env.chmod(0o644)
        self.assertFalse(self.check()[0])

    def test_oversized_env_blocks(self):
        self.write_env(" " * (256 * 1024 + 1))
        self.assertFalse(self.check()[0])

    def test_auto_update_enabled_blocks(self):
        self.write_env(GOOD_ENV.replace(
            'WUD_TRIGGER_DOCKERCOMPOSE_MEL_AUTO="false"',
            'WUD_TRIGGER_DOCKERCOMPOSE_MEL_AUTO="true"'))
        self.assertFalse(self.check()[0])

    def test_rollback_disabled_blocks(self):
        self.write_env(GOOD_ENV.replace(
            'WUD_TRIGGER_DOCKERCOMPOSE_MEL_ROLLBACK="true"',
            'WUD_TRIGGER_DOCKERCOMPOSE_MEL_ROLLBACK="false"'))
        self.assertFalse(self.check()[0])

    def test_watchbydefault_enabled_blocks(self):
        self.write_env(GOOD_ENV.replace(
            'WUD_WATCHER_LOCAL_WATCHBYDEFAULT="false"',
            'WUD_WATCHER_LOCAL_WATCHBYDEFAULT="true"'))
        self.assertFalse(self.check()[0])

    def test_watchall_disabled_blocks(self):
        self.write_env(GOOD_ENV.replace(
            'WUD_WATCHER_LOCAL_WATCHALL="true"',
            'WUD_WATCHER_LOCAL_WATCHALL="false"'))
        self.assertFalse(self.check()[0])

    def test_duplicate_environment_key_blocks(self):
        self.write_env(GOOD_ENV + 'WUD_WATCHER_LOCAL_WATCHALL="true"\n')
        self.assertFalse(self.check()[0])

    def test_missing_admin_credentials_blocks(self):
        self.write_env(GOOD_ENV.replace('WUD_AUTH_ADMIN_PASSWORD="private-secret"', ""))
        self.assertFalse(self.check()[0])

    def test_unclosed_quote_blocks(self):
        self.write_env(GOOD_ENV.replace(
            'WUD_WATCHER_LOCAL_WATCHALL="true"',
            'WUD_WATCHER_LOCAL_WATCHALL="true'))
        self.assertFalse(self.check()[0])

    def test_missing_compose_blocks(self):
        self.compose.unlink()
        self.assertFalse(self.check()[0])

    def test_compose_symlink_blocks(self):
        other = self.stage / "outside.yaml"
        other.write_text(self.compose.read_text())
        self.compose.unlink()
        self.compose.symlink_to(other)
        self.assertFalse(self.check()[0])

    def test_unsupported_compose_layout_blocks(self):
        self.compose.write_text("services: [nginx, mariadb]\n")
        self.assertFalse(self.check()[0])

    def test_broken_yaml_blocks(self):
        self.compose.write_text("services: {broken")
        self.assertFalse(self.check()[0])

    def test_large_compose_blocks(self):
        self.compose.write_bytes(b" " * (2 * 1024 * 1024 + 1))
        self.assertFalse(self.check()[0])

    def test_trigger_inventory_missing_manual_trigger_blocks(self):
        self.assertFalse(self.check(triggers=["ntfy.mel", "ntfy.melfail"])[0])

    def test_trigger_inventory_missing_selected_notifier_blocks(self):
        self.assertFalse(self.check(triggers=["dockercompose.mel", "ntfy.mel"])[0])

    def test_unexpected_trigger_inventory_blocks(self):
        self.assertFalse(self.check(triggers={"dockercompose.mel": True})[0])

    def test_telegram_only_requires_telegram_trigger(self):
        self.assertTrue(self.check(channel="telegram")[0])
        self.assertFalse(self.check(
            channel="telegram", triggers=wud_api.expected_triggers("ntfy"))[0])

    def test_both_channels_require_all_triggers(self):
        self.assertTrue(self.check(channel="both")[0])
        self.assertFalse(self.check(
            channel="both", triggers=wud_api.expected_triggers("telegram"))[0])

    def test_bad_selected_channel_blocks_without_triggers(self):
        result, reader = self.check(channel="wrong", triggers=[])
        self.assertFalse(result)
        reader.assert_not_called()

    def test_remote_wud_unavailable_blocks(self):
        reader = Mock(side_effect=RuntimeError("API unavailable"))
        self.assertFalse(wud.wud_draft_ready(
            manifest(), self.root, self.compose,
            config=self.config, trigger_reader=reader))

    def test_wrong_stacks_folder_blocks(self):
        self.assertFalse(self.check(cfg={
            "paths": {"stacks_dir": "/somewhere/else"},
            "notifications": {"channel": "ntfy"}})[0])

    def test_future_label_injection_is_not_performed(self):
        before = {
            "compose": self.compose.read_bytes(),
            "env": self.env.read_bytes(),
        }
        reader = Mock(return_value=wud_api.expected_triggers("ntfy"))
        with patch.object(wud_api, "run_update",
                          side_effect=AssertionError("no updates")):
            self.assertTrue(wud.wud_draft_ready(
                manifest(), self.root, self.compose,
                config=self.config, trigger_reader=reader))
        self.assertEqual(before["compose"], self.compose.read_bytes())
        self.assertEqual(before["env"], self.env.read_bytes())

    def test_default_trigger_reader_reuses_live_wud_state(self):
        with patch.object(wud_api, "state",
                          return_value=wud_api.expected_triggers("ntfy")) as state, \
             patch.object(wud, "load_setup", return_value=self.config) as cfg:
            self.assertTrue(wud.wud_draft_ready(
                manifest(), self.root, self.compose))
        state.assert_called_once_with(self.root)
        cfg.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
