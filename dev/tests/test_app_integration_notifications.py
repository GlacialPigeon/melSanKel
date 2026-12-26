"""Notifications readiness for selected channels without sending messages or writes."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import app_integration_notifications as check
import notifications


TOKEN = "123456:SAFE_TOKEN_123"
RECORD = {"token": TOKEN, "chat_id": 3456, "user_id": 3456}


def manifest(*, enabled=True, web=True):
    return {
        "schema_version": 1,
        "app": {"name": "Example", "slug": "example"},
        "source": {"type": "compose", "file": "compose.yaml"},
        "web": ({"enabled": True, "service": "app", "port": 8080,
                 "subdomain": "example"} if web else {"enabled": False}),
        "integrations": {"notifications": enabled},
    }


def good_requester(token, method, payload=None):
    if method == "getMe":
        return {"id": 123456, "is_bot": True}
    if method == "getChat" and payload == {"chat_id": 3456}:
        return {"id": 3456, "type": "private"}
    raise AssertionError("Only read-only Telegram requests should be used")


class NotificationsDraftReadyTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "stacks"
        self.root.mkdir()
        self.config = {"notifications": {"channel": "both"},
                       "paths": {"stacks_dir": str(self.root)}}
        self.ntfy = self.root / "ntfy"
        self.ntfy.mkdir()
        self.lab = self.root / "_lab"
        self.lab.mkdir()
        self.write_env()
        self.write_telegram()

    def write_env(self, content=None):
        if content is None:
            content = ('NTFY_PUBLISHER_TOKEN="tk_private"\n'
                       'NTFY_PUBLISHER_USER="publisher"\n')
        file = self.ntfy / ".env"
        file.write_text(content, encoding="utf-8")
        file.chmod(0o600)
        return file

    def write_telegram(self, record=None):
        file = self.lab / "telegram.json"
        file.write_text(json.dumps(RECORD if record is None else record),
                        encoding="utf-8")
        file.chmod(0o600)
        return file

    def ready(self, *, channel="both", m=None, ntfy=None, telegram=None, cfg=None):
        self.config["notifications"]["channel"] = channel
        return check.notifications_draft_ready(
            manifest() if m is None else m, self.root,
            config=self.config if cfg is None else cfg,
            ntfy_checker=ntfy if ntfy is not None else Mock(return_value=True),
            telegram_requester=telegram if telegram is not None else good_requester,
        )

    def test_both_channels_pass(self):
        ntfy = Mock(return_value=True)
        telegram = Mock(side_effect=good_requester)
        self.assertTrue(self.ready(ntfy=ntfy, telegram=telegram))
        ntfy.assert_called_once_with(self.root)
        self.assertEqual(
            telegram.call_args_list[0].args, (TOKEN, "getMe"))
        self.assertEqual(
            telegram.call_args_list[1].args,
            (TOKEN, "getChat", {"chat_id": 3456}))
        self.assertEqual(telegram.call_count, 2)

    def test_ntfy_only_ignores_absent_telegram_file(self):
        (self.lab / "telegram.json").unlink()
        ntfy = Mock(return_value=True)
        telegram = Mock(side_effect=AssertionError("must not call Telegram"))
        self.assertTrue(self.ready(channel="ntfy", ntfy=ntfy, telegram=telegram))
        ntfy.assert_called_once_with(self.root)
        telegram.assert_not_called()

    def test_telegram_only_ignores_absent_ntfy_file(self):
        (self.ntfy / ".env").unlink()
        ntfy = Mock(side_effect=AssertionError("must not call ntfy"))
        telegram = Mock(side_effect=good_requester)
        self.assertTrue(self.ready(channel="telegram", ntfy=ntfy, telegram=telegram))
        ntfy.assert_not_called()
        self.assertEqual(telegram.call_count, 2)

    def test_ntfy_rejected_blocks(self):
        self.assertFalse(self.ready(channel="ntfy", ntfy=Mock(return_value=False)))

    def test_ntfy_unexpected_nonboolean_reply_blocks(self):
        self.assertFalse(self.ready(channel="ntfy", ntfy=Mock(return_value=1)))

    def test_telegram_rejected_blocks(self):
        self.assertFalse(self.ready(channel="telegram",
                                    telegram=Mock(side_effect=RuntimeError("Unauthorized"))))

    def test_both_need_ntfy(self):
        self.assertFalse(self.ready(ntfy=Mock(return_value=False)))

    def test_both_need_telegram(self):
        self.assertFalse(self.ready(telegram=Mock(side_effect=RuntimeError("Unavailable"))))

    def test_chat_id_mismatch_blocks(self):
        self.assertFalse(self.ready(channel="telegram",
                                    telegram=Mock(side_effect=[
                                        {"id": 123456, "is_bot": True},
                                        {"id": 9999, "type": "private"}])))

    def test_group_chat_blocks(self):
        self.assertFalse(self.ready(channel="telegram",
                                    telegram=Mock(side_effect=[
                                        {"id": 123456, "is_bot": True},
                                        {"id": 3456, "type": "group"}])))

    def test_bot_id_mismatch_blocks(self):
        self.assertFalse(self.ready(channel="telegram",
                                    telegram=Mock(return_value={"id": 0, "is_bot": True})))

    def test_non_bot_blocks(self):
        self.assertFalse(self.ready(channel="telegram",
                                    telegram=Mock(return_value={"id": 123456, "is_bot": False})))

    def test_malformed_bot_response_blocks(self):
        self.assertFalse(self.ready(channel="telegram", telegram=Mock(return_value=[])))

    def test_malformed_chat_response_blocks(self):
        self.assertFalse(self.ready(channel="telegram",
                                    telegram=Mock(side_effect=[
                                        {"id": 123456, "is_bot": True}, None])))

    def test_missing_telegram_file_blocks(self):
        (self.lab / "telegram.json").unlink()
        self.assertFalse(self.ready(channel="telegram"))

    def test_invalid_telegram_json_blocks(self):
        (self.lab / "telegram.json").write_text("{bad", encoding="utf-8")
        self.assertFalse(self.ready(channel="telegram"))

    def test_telegram_user_id_mismatch_blocks(self):
        self.write_telegram({**RECORD, "user_id": 9999})
        self.assertFalse(self.ready(channel="telegram"))

    def test_telegram_boolean_chat_id_blocks(self):
        self.write_telegram({**RECORD, "chat_id": True, "user_id": True})
        self.assertFalse(self.ready(channel="telegram"))

    def test_telegram_invalid_token_blocks(self):
        self.write_telegram({**RECORD, "token": "not-a-token"})
        self.assertFalse(self.ready(channel="telegram"))

    def test_telegram_missing_chat_id_blocks(self):
        self.write_telegram({"token": TOKEN})
        self.assertFalse(self.ready(channel="telegram"))

    def test_missing_ntfy_env_blocks(self):
        (self.ntfy / ".env").unlink()
        self.assertFalse(self.ready(channel="ntfy"))

    def test_missing_ntfy_token_blocks(self):
        self.write_env('NTFY_PUBLISHER_USER="publisher"\n')
        self.assertFalse(self.ready(channel="ntfy"))

    def test_missing_ntfy_user_blocks(self):
        self.write_env('NTFY_PUBLISHER_TOKEN="tk_private"\n')
        self.assertFalse(self.ready(channel="ntfy"))

    def test_empty_ntfy_token_blocks(self):
        self.write_env('NTFY_PUBLISHER_TOKEN=""\nNTFY_PUBLISHER_USER="publisher"\n')
        self.assertFalse(self.ready(channel="ntfy"))

    def test_duplicate_ntfy_key_blocks(self):
        self.write_env('NTFY_PUBLISHER_TOKEN="one"\n'
                       'NTFY_PUBLISHER_TOKEN="two"\n'
                       'NTFY_PUBLISHER_USER="publisher"\n')
        self.assertFalse(self.ready(channel="ntfy"))

    def test_malformed_ntfy_env_blocks(self):
        self.write_env('NTFY_PUBLISHER_TOKEN="not-closed\n'
                       'NTFY_PUBLISHER_USER="publisher"\n')
        self.assertFalse(self.ready(channel="ntfy"))

    def test_environment_dollar_escaping_accepted(self):
        self.write_env('NTFY_PUBLISHER_TOKEN="tk_$$secret"\n'
                       'NTFY_PUBLISHER_USER="publisher"\n')
        self.assertTrue(self.ready(channel="ntfy"))

    def test_invalid_channel_blocks_without_probes(self):
        ntfy = Mock()
        telegram = Mock()
        self.assertFalse(self.ready(channel="unexpected", ntfy=ntfy, telegram=telegram))
        ntfy.assert_not_called()
        telegram.assert_not_called()

    def test_missing_channel_blocks(self):
        self.assertFalse(self.ready(cfg={"paths": {"stacks_dir": str(self.root)},
                                         "notifications": {}}))

    def test_missing_configuration_blocks(self):
        self.assertFalse(self.ready(cfg={}))

    def test_mismatched_stacks_path_blocks(self):
        cfg = {"paths": {"stacks_dir": "/opt/another-stack"},
               "notifications": {"channel": "both"}}
        self.assertFalse(self.ready(cfg=cfg))

    def test_disabled_notifications_does_not_probe(self):
        ntfy, telegram = Mock(), Mock()
        self.assertFalse(self.ready(m=manifest(enabled=False), ntfy=ntfy,
                                    telegram=telegram))
        ntfy.assert_not_called()
        telegram.assert_not_called()

    def test_headless_app_uses_selected_channels(self):
        self.assertTrue(self.ready(m=manifest(web=False)))

    def test_invalid_manifest_blocks(self):
        self.assertFalse(self.ready(m={}))

    def test_symlinked_root_blocks(self):
        link = self.root.parent / "alias"
        link.symlink_to(self.root, target_is_directory=True)
        self.config["paths"]["stacks_dir"] = str(link)
        self.assertFalse(check.notifications_draft_ready(
            manifest(), link, config=self.config,
            ntfy_checker=Mock(return_value=True),
            telegram_requester=good_requester))

    def test_symlinked_ntfy_env_blocks(self):
        original = self.root / "outside"
        original.write_text('NTFY_PUBLISHER_TOKEN="tk_private"\n'
                            'NTFY_PUBLISHER_USER="publisher"\n')
        original.chmod(0o600)
        (self.ntfy / ".env").unlink()
        (self.ntfy / ".env").symlink_to(original)
        self.assertFalse(self.ready(channel="ntfy"))

    def test_symlinked_telegram_record_blocks(self):
        original = self.root / "outside"
        original.write_text(json.dumps(RECORD))
        original.chmod(0o600)
        (self.lab / "telegram.json").unlink()
        (self.lab / "telegram.json").symlink_to(original)
        self.assertFalse(self.ready(channel="telegram"))

    def test_symlinked_ntfy_directory_blocks(self):
        moved = self.root / "real-ntfy"
        self.ntfy.rename(moved)
        self.ntfy.symlink_to(moved, target_is_directory=True)
        self.assertFalse(self.ready(channel="ntfy"))

    def test_telegram_file_public_permissions_block(self):
        (self.lab / "telegram.json").chmod(0o644)
        self.assertFalse(self.ready(channel="telegram"))

    def test_ntfy_file_public_permissions_block(self):
        (self.ntfy / ".env").chmod(0o644)
        self.assertFalse(self.ready(channel="ntfy"))

    def test_oversized_ntfy_file_blocks(self):
        self.write_env(" " * (128 * 1024 + 1))
        self.assertFalse(self.ready(channel="ntfy"))

    def test_oversized_telegram_file_blocks(self):
        p = self.lab / "telegram.json"
        p.write_bytes(b" " * (64 * 1024 + 1))
        p.chmod(0o600)
        self.assertFalse(self.ready(channel="telegram"))

    def test_no_message_sent_or_files_changed(self):
        before = {p.relative_to(self.root): p.read_bytes()
                  for p in self.root.rglob("*") if p.is_file()}
        requester = Mock(side_effect=good_requester)
        with patch.object(notifications, "notify", side_effect=AssertionError("sent")), \
             patch.object(notifications, "send_ntfy", side_effect=AssertionError("sent")), \
             patch.object(notifications, "_telegram_send", side_effect=AssertionError("sent")):
            self.assertTrue(self.ready(telegram=requester))
        self.assertEqual({p.relative_to(self.root): p.read_bytes()
                          for p in self.root.rglob("*") if p.is_file()}, before)
        self.assertEqual([call.args[1] for call in requester.call_args_list],
                         ["getMe", "getChat"])

    def test_default_checkers_use_existing_modules(self):
        with patch.object(notifications, "ntfy_token_valid", return_value=True) as ntfy, \
             patch.object(notifications, "telegram_request",
                          side_effect=good_requester) as telegram:
            self.assertTrue(check.notifications_draft_ready(
                manifest(), self.root, config=self.config))
        ntfy.assert_called_once_with(self.root)
        self.assertEqual(telegram.call_count, 2)

    def test_default_configuration_loader_is_read_only(self):
        with patch.object(check, "load_setup", return_value=self.config) as load, \
             patch.object(notifications, "ntfy_token_valid", return_value=True), \
             patch.object(notifications, "telegram_request",
                          side_effect=good_requester):
            self.assertTrue(check.notifications_draft_ready(manifest(), self.root))
        load.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
