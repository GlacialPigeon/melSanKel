"""Contract for every backup destination in src/backup_targets/: a new file is checked by the same rules."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import backup_settings
import plugins

TARGETS = plugins.load("backup_targets")


class BackupTargetContract(unittest.TestCase):
    def test_settings_follow_the_plugins(self):
        self.assertEqual(backup_settings.REMOTES, tuple(m.ID for m in TARGETS))
        self.assertEqual(backup_settings.TARGETS, ("local",) + backup_settings.REMOTES)
        for m in TARGETS:
            self.assertEqual(backup_settings.LABELS[m.ID], m.LABEL)
            self.assertEqual(backup_settings.SHORT_LABELS[m.ID], m.SHORT_LABEL)
            self.assertEqual(backup_settings.DEFAULT_RETAIN[m.ID], m.DEFAULT_RETAIN)

    def test_ids_do_not_collide_with_the_local_folder(self):
        self.assertNotIn("local", [m.ID for m in TARGETS])

    def test_remote_name_is_the_rclone_section(self):
        for m in TARGETS:
            with self.subTest(target=m.ID):
                self.assertEqual(m.REMOTE_NAME, "melsankel_" + m.ID)

    def test_texts_and_defaults(self):
        for m in TARGETS:
            with self.subTest(target=m.ID):
                self.assertGreaterEqual(m.DEFAULT_RETAIN, 1)
                self.assertTrue(all(isinstance(x, str) for x in m.removal_notes()))
                action = m.uninstall_action("somewhere")
                self.assertTrue(action is None or isinstance(action, str))

    def test_new_settings_accept_every_target(self):
        data = backup_settings.new_settings(remotes=backup_settings.REMOTES)
        self.assertEqual(data["remotes"], list(backup_settings.REMOTES))
        self.assertEqual(set(data["retain"]), set(backup_settings.REMOTES))

    def test_remote_path_points_into_the_rclone_section(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "_lab").mkdir()
            (root / "_lab/backup-targets.json").write_text(json.dumps({"samba_path": "share/backups", "sftp_path": "/share/backups", "folder": "server_0a1b2c3d"}))
            for m in TARGETS:
                with self.subTest(target=m.ID):
                    path = m.remote_path(root)
                    self.assertTrue(path.startswith(m.REMOTE_NAME + ":"), path)
                    self.assertTrue("/melSanKel_backups" in path, path)
                    self.assertTrue(m.location(root))


if __name__ == "__main__":
    unittest.main()
