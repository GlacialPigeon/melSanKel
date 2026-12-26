#!/usr/bin/env python3
"""Every server keeps its copies in a folder of its own on a shared destination, so it never deletes those of another one."""
import json
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
import backup_configure
import backup_manager
import backup_settings
from backup_targets import samba


class DeviceFolder(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / '_lab').mkdir()

    def configure(self, hostname='rpi-lab', root=None, share='//nas/share/backups'):
        values = iter((share, 'me', '', 'WORKGROUP'))
        with patch.object(samba, 'ask', lambda *_, **__: next(values)), patch.object(samba.samba_name, 'find', lambda _: ''), \
                patch('socket.gethostname', lambda: hostname), redirect_stdout(StringIO()):
            samba.configure(root or self.root)

    def saved(self):
        return json.loads((self.root / '_lab/backup-targets.json').read_text())

    def test_name_is_host_name_and_random_id(self):
        first, second = backup_settings.device_folder('rpi-lab'), backup_settings.device_folder('rpi-lab')
        self.assertRegex(first, r'^rpi-lab_[0-9a-f]{8}$')
        self.assertNotEqual(first, second)
        self.assertRegex(backup_settings.device_folder('Debian.home.lan'), r'^debian_[0-9a-f]{8}$')
        self.assertRegex(backup_settings.device_folder('../č /'), r'^[a-z0-9-]+_[0-9a-f]{8}$')
        self.assertRegex(backup_settings.device_folder(''), r'^server_[0-9a-f]{8}$')

    def test_new_connection_uses_it_and_another_setup_keeps_it(self):
        self.configure()
        folder = self.saved()['samba_folder']
        self.assertRegex(folder, r'^rpi-lab_[0-9a-f]{8}$')
        self.assertEqual(samba.remote_path(self.root), f'melsankel_samba:share/backups/melSanKel_backups/{folder}')
        self.assertEqual(samba.location(self.root), f'//nas/share/backups/melSanKel_backups/{folder}')
        self.configure(hostname='renamed', share='//nas/other')
        self.assertEqual(self.saved()['samba_folder'], folder)
        samba.forget(self.root)
        self.configure()
        self.assertEqual(self.saved()['samba_folder'], folder)

    def test_connection_without_the_name_keeps_its_place(self):
        """The connection of an installation or an archive from before this change: its copies are still found."""
        (self.root / '_lab/backup-targets.json').write_text(json.dumps({'samba_path': 'share'}))
        self.assertEqual(samba.remote_path(self.root), 'melsankel_samba:share/melSanKel_backups')
        self.configure()
        self.assertTrue(re.search(r'melSanKel_backups/rpi-lab_', samba.remote_path(self.root)))

    def test_unsafe_saved_name_is_refused(self):
        for name in ('../x', 'a/b', '..', ''):
            (self.root / '_lab/backup-targets.json').write_text(json.dumps({'samba_path': 'share', 'samba_folder': name}))
            with self.assertRaises(ValueError):
                samba.remote_path(self.root)

    def test_deleting_and_retention_never_touch_another_server(self):
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        second = Path(other.name)
        (second / '_lab').mkdir()
        self.configure()
        self.configure(root=second)
        share = {}
        for root in (self.root, second):
            for day in ('24', '25'):
                name = f'melsankel-202612{day}T120000Z-full.tar.gz.age'
                share[samba.remote_path(root) + '/' + name] = ''
                share[samba.remote_path(root) + '/' + name + '.sha256'] = '0' * 64 + '  ' + name

        def rclone(action, target, *_, capture=False):
            if action == 'lsjson':
                return json.dumps([{'Name': path.rsplit('/', 1)[1]} for path in share if path.rsplit('/', 1)[0] == target])
            if action == 'cat':
                return share[target]
            del share[target]

        with patch.object(backup_manager, 'rclone', rclone), patch.object(backup_manager, 'root', lambda: self.root):
            backup_manager.retain_remote('samba', count=1)
            self.assertEqual(sum(path.startswith(samba.remote_path(second) + '/') for path in share), 4)
            backup_manager.delete_remote_copies('samba')
        self.assertTrue(all(path.startswith(samba.remote_path(second) + '/') for path in share))
        self.assertEqual(len(share), 4)


class LocalFolder(unittest.TestCase):
    """The local copies too: an uninstall keeps them, so the next installation must not count or delete the old ones."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root = self.base / 'stacks'
        (self.root / '_lab').mkdir(parents=True)
        mount = {'target': '/', 'source': 'x', 'fstype': 'ext4', 'uuid': ''}
        for item in (patch.object(backup_configure.manager, 'root', lambda: self.root), patch.object(backup_configure, 'home', lambda: str(self.base)),
                     patch.object(backup_configure.backup_inventory, 'mount_identity', lambda _: mount),
                     patch.object(backup_configure.backup_inventory, 'check_expected_mount', lambda *_: None),
                     patch('socket.gethostname', lambda: 'homeserver')):
            item.start()
            self.addCleanup(item.stop)

    def ask(self, typed=None, current=None):
        def answer(*_, default=None, **__):
            return typed or default
        with patch.object(backup_configure, 'ask', answer), redirect_stdout(StringIO()):
            return Path(backup_configure.ask_local(current)['path'])

    def test_a_folder_of_its_own_under_the_chosen_one(self):
        path = self.ask()
        self.assertEqual(path.parent, self.base / 'melSanKel_backups')
        self.assertRegex(path.name, r'^homeserver_[0-9a-f]{8}$')
        self.assertEqual([p.stat().st_mode & 0o777 for p in (path, path.parent)], [0o700, 0o700])

    def test_the_same_name_as_on_the_share(self):
        (self.root / '_lab/backup-targets.json').write_text(json.dumps({'samba_folder': 'homeserver_0a1b2c3d'}))
        self.assertEqual(self.ask().name, 'homeserver_0a1b2c3d')
        self.assertEqual(self.ask('/' + str(self.base / 'disk').strip('/')), self.base / 'disk/homeserver_0a1b2c3d')

    def test_the_share_takes_the_name_of_the_local_folder(self):
        path = self.ask()
        settings = backup_settings.new_settings(local={'path': str(path), 'mount': {}})
        (self.root / '_lab/backup-settings.json').write_text(backup_settings.dump(settings))
        self.assertEqual(backup_settings.own_folder(self.root), path.name)

    def test_changing_it_does_not_nest(self):
        path = self.ask()
        settings = backup_settings.new_settings(local={'path': str(path), 'mount': {}})
        (self.root / '_lab/backup-settings.json').write_text(backup_settings.dump(settings))
        self.assertEqual(self.ask(current=str(path)), path)


if __name__ == '__main__':
    unittest.main()
