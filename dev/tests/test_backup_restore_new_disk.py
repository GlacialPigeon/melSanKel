#!/usr/bin/env python3
"""After a restore on a newly installed system the disk has another identity: backups must keep working there."""
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
import backup_inventory
import backup_manager as manager
import backup_restore
import backup_settings as rules

OLD = {'target': '/', 'source': '/dev/sda2', 'fstype': 'ext4', 'uuid': 'old-disk'}
NEW = {**OLD, 'uuid': 'new-disk'}


class NewDisk(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root = self.base / 'stacks'
        (self.root / '_lab').mkdir(parents=True)
        self.folder = self.base / 'home/melSanKel_backups/server_0a1b2c3d'
        self.now = NEW
        account = type('Account', (), {'pw_uid': os.getuid(), 'pw_gid': os.getgid()})
        for item in (patch.object(manager, 'root', lambda: self.root), patch.object(backup_inventory, 'mount_identity', lambda _: dict(self.now)),
                     patch.object(manager, 'configured', lambda: {'system': {'username': 'tester'}}),
                     patch.object(backup_restore.pwd, 'getpwnam', lambda _: account)):
            item.start()
            self.addCleanup(item.stop)
        (self.root / '_lab/data-mounts.json').write_text(json.dumps({str(self.root / 'pihole'): OLD}))

    def adopt(self, target='/'):
        data = rules.new_settings(local={'path': str(self.folder), 'mount': {**OLD, 'target': target}}, remotes=['samba'])
        (self.root / '_lab/backup-settings.json').write_text(rules.dump(data))
        out = StringIO()
        with redirect_stdout(out):
            backup_restore.adopt_disks(self.root)
        return ' '.join(out.getvalue().split())

    def test_the_local_folder_is_made_and_accepted(self):
        text = self.adopt()
        self.assertEqual(manager.local_directory(), self.folder)
        self.assertEqual(manager.settings()['local']['mount'], NEW)
        self.assertEqual(manager.settings()['remotes'], ['samba'])
        self.assertEqual(self.folder.stat().st_mode & 0o777, 0o700)
        self.assertNotIn('not connected', text)

    def test_the_identity_of_the_old_data_disk_is_forgotten(self):
        self.adopt()
        self.assertFalse((self.root / '_lab/data-mounts.json').exists())

    def test_a_missing_backup_disk_is_never_replaced_by_the_system_disk(self):
        self.folder = Path('/mnt/backup-disk-that-is-not-here/server_0a1b2c3d')
        text = self.adopt(target='/mnt/backup-disk-that-is-not-here')
        self.assertFalse(self.folder.exists())
        self.assertEqual(manager.settings()['local']['mount']['uuid'], 'old-disk')
        self.assertIn('not connected', text)
        self.assertIn('mlsk backup configure', text)

    def test_the_same_disk_changes_nothing(self):
        self.folder.mkdir(parents=True)
        self.now = OLD
        self.adopt()
        self.assertEqual(manager.settings()['local']['mount'], OLD)

    def test_without_a_local_destination(self):
        (self.root / '_lab/backup-settings.json').write_text(rules.dump(rules.new_settings(remotes=['samba'])))
        backup_restore.adopt_disks(self.root)
        self.assertEqual(manager.settings()['remotes'], ['samba'])

    def test_the_restore_calls_it_after_the_data_is_in_place(self):
        import inspect
        source = inspect.getsource(backup_restore._replace)
        self.assertLess(source.index('record_ownership(manifest, root)'), source.index('adopt_disks(root)'))
        self.assertLess(source.index('adopt_disks(root)'), source.index('finish(host, new_device)'))


if __name__ == '__main__':
    unittest.main()
