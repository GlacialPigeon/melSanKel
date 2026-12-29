#!/usr/bin/env python3
"""The disk of the local backups is gone: the other destinations still get their copy, made on this server and deleted there."""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'src'), str(Path(__file__).parent)]
import backup_changes
import backup_configure
import backup_inventory
import backup_manager as manager
import backup_note
import backup_run
import backup_service
import backup_session
import backup_settings as rules
from _sample_config import sample_config

DISK = '/mnt/server-backup'
SHORT = f'its disk is not connected ({DISK})'
WHOLE = f'The disk for the backups is not connected ({DISK}).'
DAYS = iter(range(1, 29))


def other_disk(folder):
    """`Path.stat` for a folder on a disk of its own."""
    real = Path.stat

    def stat(self, **options):
        found = real(self, **options)
        if self != folder:
            return found
        return os.stat_result((*found[:2], found.st_dev + 1, *found[3:10]))
    return stat


class Host:
    def __init__(self):
        self.notes, self.stops, self.pushes = [], 0, []

    def running(self):
        return {'pihole': ['app']}

    def stop(self, slugs):
        self.stops += 1

    def restart(self, running, clear=True):
        return []

    def maintenance(self, start):
        pass

    def push(self, message):
        self.pushes.append(message)

    def notify(self, level, title, body):
        self.notes.append((level, title, body))
        return {}

    def sleep(self, seconds):
        pass


class Case(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.root, self.folder, self.private = base / 'stacks', base / 'disk/copies', base / 'stacks/_lab/staging'
        (self.root / '_lab').mkdir(parents=True)
        self.folder.mkdir(parents=True)
        (self.root / '_lab/backup-recipient.txt').write_text('age1test\n')
        self.mount = {'target': DISK, 'source': '/dev/sdc', 'fstype': 'ext4', 'uuid': 'disk-of-the-backups'}
        self.connected, self.uploads, self.refuse, self.made, self.big, self.left_out = True, [], '', [], [], {}
        self.choose('samba')
        config = sample_config()
        config['system'].update(username='root', uid=os.getuid(), gid=os.getgid())
        for target, name, value in (
                (manager, 'root', lambda: self.root), (manager, 'configured', lambda: config), (manager, 'estimate_size', lambda *a, **k: 0),
                (manager, 'upload', self.upload), (manager, 'retain_remote', lambda *a, **k: set()), (manager, 'retain_local', lambda *a, **k: set()),
                (manager, '_share_with_user', lambda path: None), (manager, 'rclone', lambda *args: None), (manager, 'remote_path', lambda name: name + ':copies'),
                (backup_inventory, 'mount_identity', lambda path: self.mount if self.connected else {'target': '/', 'source': '/dev/sda1', 'fstype': 'ext4', 'uuid': 'system'}),
                (backup_session, 'Session', self.session)):
            item = patch.object(target, name, value)
            item.start()
            self.addCleanup(item.stop)

    def choose(self, *remotes):
        data = rules.new_settings(local={'path': str(self.folder), 'mount': self.mount}, remotes=remotes)
        data['tested'] = rules.selected(data)
        (self.root / '_lab/backup-settings.json').write_text(rules.dump(data))

    def upload(self, path, name):
        self.assertTrue(Path(path).is_file())
        if self.refuse:
            raise RuntimeError(self.refuse)
        self.uploads.append((name, Path(path)))

    def session(self, root_dir=None, destination=None, inspect=True, recipient_key=None, only=None):
        """The sequence and the archive have tests of their own."""
        def finish(groups=()):
            path = Path(destination) / f'melsankel-202611{next(DAYS):02}T030000Z-full.tar.gz.age'
            path.write_text('encrypted')
            Path(str(path) + '.sha256').write_text(backup_run.backup_session.hashlib.sha256(b'encrypted').hexdigest() + f'  {path.name}\n')
            self.made.append(path)
            return path
        return SimpleNamespace(left=self.left_out, groups=[{'name': 'core', 'core': True, 'slugs': ['pihole'], 'roots': [], 'size': 0}], stamp='20261101T030000Z',
                               inventory={'changes': self.big}, write_group=lambda name: None, finish=finish, abort=lambda: None)

    def go(self):
        host, out, self.failed = Host(), io.StringIO(), ''
        with redirect_stdout(out), redirect_stderr(out), patch.dict('os.environ', {'LC_ALL': 'C.UTF-8', 'COLUMNS': '100'}):
            try:
                backup_run.run(host)
            except RuntimeError as error:
                self.failed = str(error)
        self.record = json.loads((self.root / '_lab/backup-result.json').read_text())
        return host, out.getvalue()

    def left(self):
        return sorted(path.name for path in self.private.glob('melsankel-*')) if self.private.exists() else []


class Backup(Case):
    def test_with_the_disk_nothing_is_different(self):
        host, _ = self.go()
        self.assertEqual((self.failed, self.made[0].parent, self.record['targets']), ('', self.folder, {'local': 'VERIFIED', 'samba': 'VERIFIED'}))
        self.assertEqual(self.left(), [])

    def test_the_other_destination_gets_its_copy(self):
        self.go()
        good = self.record['last_success']['local']
        self.connected = False
        host, screen = self.go()
        self.assertEqual(self.record['targets'], {'local': 'FAILED', 'samba': 'VERIFIED'})
        self.assertEqual(self.uploads[-1], ('samba', self.made[-1]))
        self.assertEqual(self.made[-1].parent, self.private)
        self.assertEqual(self.left(), [], 'nothing stays on the disk of the server')
        self.assertEqual(self.record['last_success']['local'], good)
        self.assertEqual([path for path in self.folder.iterdir() if path.name.startswith(self.made[-1].name)], [], 'the empty folder of the disk stays empty')
        self.assertEqual(host.notes[-1], ('warning', 'Backup incomplete', f'Not copied to the local folder: {SHORT}.\nThe copy in the Samba share is good. The next backup tries again.'))
        self.assertEqual(screen.count(SHORT), 1, screen)
        self.assertLess(screen.index(f'✗ Local folder: {SHORT}\n\n  All services stop'), screen.index('Samba share: backup verified'))
        self.assertNotIn('Local folder: backup verified', screen)
        self.assertIn('every destination', self.failed)
        self.assertEqual(host.pushes, ['1 of 2 destinations, 1 MiB'])
        # the disk is back
        self.connected = True
        host, _ = self.go()
        self.assertEqual((self.failed, self.made[-1].parent, host.notes[-1][:2]), ('', self.folder, ('recovery', 'Backup finished')))

    def test_only_the_local_folder(self):
        self.choose()
        self.connected = False
        host, _ = self.go()
        self.assertEqual((host.stops, self.made), (0, []))
        self.assertEqual(host.notes, [('critical', 'Backup failed', f'{WHOLE}\nNo service was stopped. There is no good backup yet.')])
        self.assertEqual(self.failed, WHOLE)

    def test_no_destination_answers(self):
        self.connected, self.refuse = False, 'Samba share: the connection failed'
        host, _ = self.go()
        self.assertEqual(host.notes[-1], ('critical', 'Backup failed', f'Local folder: {SHORT}\nSamba share: the connection failed\nThere is no good backup yet.'))
        first = self.made[-1].name
        self.assertEqual(self.left(), [first, first + '.sha256'], 'the only copy is kept')
        # the disk and the share are back: the copy that waited goes first, then everything is as always
        self.connected, self.refuse = True, ''
        self.go()
        self.assertEqual([(name, path.name) for name, path in self.uploads], [('samba', first), ('samba', self.made[-1].name)])
        self.assertEqual((self.failed, self.left()), ('', []))

    def test_no_room_on_the_server(self):
        self.connected = False
        with patch.object(backup_run.shutil, 'disk_usage', return_value=SimpleNamespace(free=1)):
            host, _ = self.go()
        self.assertEqual((host.stops, self.made), (0, []))
        self.assertEqual(self.failed, WHOLE + ' This server has too little free space to make the backup without it.')
        self.assertEqual(host.notes[0][2].splitlines()[0], self.failed)

    def test_a_disk_that_cannot_be_written(self):
        with patch.object(manager.tempfile, 'TemporaryFile', side_effect=OSError(30, 'Read-only file system')):
            host, _ = self.go()
        self.assertEqual(host.notes[-1][2].splitlines()[0], 'Not copied to the local folder: it cannot be written (Read-only file system).')
        self.assertEqual(self.record['targets'], {'local': 'FAILED', 'samba': 'VERIFIED'})

    def test_a_full_disk(self):
        """The folder has a disk of its own: only that one is full."""
        def usage(path):
            return SimpleNamespace(free=1 if Path(path) == self.folder else 10 ** 12)
        with patch.object(manager.shutil, 'disk_usage', usage), patch.object(manager.Path, 'stat', other_disk(self.folder)):
            host, screen = self.go()
        self.assertEqual(self.record['targets'], {'local': 'FAILED', 'samba': 'VERIFIED'})
        self.assertEqual(host.notes[-1], ('warning', 'Backup incomplete', 'Not copied to the local folder: there is not enough free space on its disk.\n'
                                          'The copy in the Samba share is good. The next backup tries again.'))
        self.assertEqual((self.made[-1].parent, self.left()), (self.private, []))
        # on the same disk there is no other place, and with the local folder alone nobody else wants the backup
        for remotes, disk in ((('samba',), Path.stat), ((), other_disk(self.folder))):
            self.choose(*remotes)
            with patch.object(manager.shutil, 'disk_usage', usage), patch.object(manager.Path, 'stat', disk):
                host, _ = self.go()
            self.assertEqual((self.failed, host.stops), ('Not enough free space for the backup on the server. Free some space or move the local backup folder.', 0))

    def test_the_space_limit(self):
        data = json.loads((self.root / '_lab/backup-settings.json').read_text())
        data['limits']['local'] = 1000
        (self.root / '_lab/backup-settings.json').write_text(rules.dump(data))
        host, _ = self.go()
        self.assertEqual(host.notes[-1][2].splitlines()[0], 'Not copied to the local folder: the space limit is reached; existing backups were kept.')
        self.assertEqual(self.record['targets'], {'local': 'FAILED', 'samba': 'VERIFIED'})

    def test_a_new_recovery_key_needs_every_place(self):
        self.connected = False
        with redirect_stdout(io.StringIO()), self.assertRaises(RuntimeError) as caught:
            backup_run.run(Host(), public='age1new', retain=False, keep=True)
        self.assertEqual((str(caught.exception), self.made, self.uploads), (WHOLE, [], []))

    def test_a_folder_that_was_deleted(self):
        self.folder.rmdir()
        host, _ = self.go()
        self.assertEqual(host.notes[-1][2].splitlines()[0], f'Not copied to the local folder: it is missing or has changed ({self.folder}).')

    def test_the_big_services_go_only_where_the_backup_goes(self):
        self.connected, self.big, seen = False, ['paperless'], []
        with patch.object(backup_run.backup_changes, 'Run', side_effect=lambda names, stamp: seen.append(list(names)) or SimpleNamespace(errors={}, clean=lambda *a: None, ahead=lambda slugs, running=True: None, finish=lambda slugs: None)), \
                patch.object(manager, 'remote_archives', return_value=[]):
            self.go()
        self.assertEqual(seen, [['samba']])


class Others(Case):
    def setUp(self):
        super().setUp()
        self.connected = False

    def test_the_restore_of_one_service_says_why(self):
        with self.assertRaises(RuntimeError) as caught:
            backup_service._choose_backup('pihole')
        self.assertEqual(str(caught.exception), WHOLE)

    def test_the_weekly_check(self):
        with patch.object(manager, 'selected', return_value=['local']):
            self.assertEqual(manager.check_destinations(), {'local': ('warning', f'Local folder: {SHORT}. To change the connection, run: mlsk backup configure')})

    def test_the_settings_page(self):
        self.assertEqual(backup_configure._problem('local', manager.LocalUnavailable(WHOLE, SHORT)), f'The local folder does not work: {WHOLE}')

    def test_an_extra_can_be_removed(self):
        import cli.extra as extra
        self.choose()
        with patch.object(backup_changes.Store, 'exists', return_value=False):
            self.assertEqual(extra._forget_copies(SimpleNamespace(ID='paperless')), ['Local folder'])

    def test_the_note_goes_with_the_copy(self):
        sent = []
        with patch.object(manager, 'rclone', lambda *args: sent.append(args)), redirect_stdout(io.StringIO()):
            backup_note.write(['samba'], 'melsankel-20261224T160701Z-full.tar.gz.age', ['Pi-hole'])
        self.assertEqual(sent, [('copyto', str(self.private / 'RESTORE.txt'), 'samba:copies/RESTORE.txt')])


if __name__ == '__main__':
    unittest.main()
