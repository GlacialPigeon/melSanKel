"""The removal with the optional services: what people keep in them is named first, and goes also when it is not in the folder of the service."""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'src'), str(Path(__file__).parent)]
import change_journal as journal
import uninstall


class Extras(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root, self.disk, self.events = Path(folder.name) / 'stacks', Path(folder.name) / 'disk', []
        self.disk.mkdir()
        for name in ('vaultwarden', 'nextcloud', 'paperless', 'urbackup'):
            (self.root / name).mkdir(parents=True)
            stat = (self.root / name).stat()
            self.events += [{'kind': 'managed_dir', 'path': str(self.root / name)}, {'kind': 'managed_dir_sealed', 'path': str(self.root / name), 'device': stat.st_dev, 'inode': stat.st_ino}]
        stat = self.root.stat()
        self.events.append({'kind': 'root_created', 'path': str(self.root), 'device': stat.st_dev, 'inode': stat.st_ino})
        state = Path(folder.name) / 'journal'
        for item in (patch.object(uninstall, 'STACKS_ROOT', self.root), patch.object(uninstall.os, 'geteuid', lambda: 0), patch.object(uninstall, 'load', lambda **_: {'paths': {'stacks_dir': str(self.root)}}),
                     patch.object(uninstall, '_confirm'), patch.object(uninstall, '_run', return_value=(True, '')), patch.object(uninstall, 'undo_host', return_value=[]),
                     patch.object(journal, 'STATE', state), patch.object(journal, 'JOURNAL', state / 'changes.jsonl'), patch.object(journal, 'SNAPSHOTS', state / 'original-configs'),
                     patch.object(journal, '_events', lambda: self.events),
                     patch.object(journal, 'plan', return_value=[]), patch.object(journal, 'restore_files', return_value=[]),
                     patch.dict(os.environ, {'COLUMNS': '80', 'NO_COLOR': '1', 'LC_ALL': 'C.UTF-8'})):
            item.start()
            self.addCleanup(item.stop)

    def remove(self, place):
        (self.root / 'urbackup/.env').write_text(f'BACKUP_PLACE="{place}"\n')
        screen = io.StringIO()
        with contextlib.redirect_stdout(screen):
            result = uninstall.remove()
        return ' '.join(screen.getvalue().split()), result

    def test_all_of_them_are_named_and_nothing_is_left(self):
        (self.root / 'computer-backups/pc').mkdir(parents=True)
        text, result = self.remove('server')
        self.assertIn('! This also deletes the files in Nextcloud, the documents in Paperless and the backups of the computers in UrBackup.', text)
        self.assertEqual(result['status'], 'COMPLETE', result)
        self.assertFalse(self.root.exists())

    def test_a_disk_of_its_own(self):
        (self.disk / 'melsankel-computers/pc').mkdir(parents=True)
        (self.disk / 'photos').mkdir()
        text, result = self.remove(self.disk)
        self.assertEqual((result['status'], [path.name for path in self.disk.iterdir()]), ('COMPLETE', ['photos']), result)

    def test_a_disk_that_is_not_connected(self):
        text, _ = self.remove(self.disk)
        self.assertIn('This also deletes the files in Nextcloud and the documents in Paperless.', text)
        self.assertIn('The disk with the backups of the computers is not connected. They stay on it.', text)
        self.assertRegex(' '.join(text.split()), 'Stays .* Computers ' + str(self.disk / 'melsankel-computers'))


if __name__ == '__main__':
    unittest.main()
