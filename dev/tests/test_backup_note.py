#!/usr/bin/env python3
"""RESTORE.txt: what must be the same on the new device, on every destination, without a secret."""
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'src'), str(Path(__file__).parent)]
import backup_note
import backup_restore
from _sample_config import sample_config

ARCHIVE = 'melsankel-20261224T160701Z-full.tar.gz.age'


class Note(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder, self.uploads = Path(temp.name), []
        self.config = sample_config()
        for name, value in (('staging_directory', lambda: self.folder), ('private_staging', lambda: self.folder), ('configured', lambda: self.config), ('_share_with_user', lambda _: None),
                            ('remote_path', lambda name: name + ':folder'), ('rclone', lambda *args: self.uploads.append(args))):
            item = patch.object(backup_note.manager, name, value)
            item.start()
            self.addCleanup(item.stop)

    def test_everything_a_restore_compares_is_named(self):
        backup_note.write(['local', 'samba'], ARCHIVE, ['Pi-hole', 'Blog', *(f'Application {number}' for number in range(20))])
        text = (self.folder / 'RESTORE.txt').read_text()
        facts = backup_note.manager.host_facts()
        for field in backup_restore.MUST_MATCH:
            self.assertIn(facts[field].lower(), text.lower(), field)
        for part in (ARCHIVE, 'Applications:  Pi-hole, Blog, Application 0', 'bash install.sh restore', self.config['system']['hostname']):
            self.assertIn(part, text)
        # the date as a person reads it, the file name below it
        self.assertIn(f'Newest backup: {backup_note.manager.archive_time(ARCHIVE)}\n{" " * 15}{ARCHIVE}\n', text)
        self.assertRegex(text, r'Newest backup: \d{4}-\d\d-\d\d \d\d:\d\d\n')
        self.assertNotIn('set by melSanKel', text)
        for number in range(20):  # a name stays on one line
            self.assertIn(f'Application {number}', text)
        self.assertEqual(self.uploads, [('copyto', str(self.folder / 'RESTORE.txt'), 'samba:folder/RESTORE.txt')])
        self.assertTrue(all(len(line) <= 125 for line in text.splitlines()))
        self.assertNotIn('\u2014', text)

    def test_it_is_only_named_where_the_backup_arrived(self):
        backup_note.write(['local'], ARCHIVE, [])
        self.assertEqual(self.uploads, [])

    def test_a_backup_never_fails_because_of_it(self):
        out = io.StringIO()
        with patch.object(backup_note.manager, 'rclone', side_effect=RuntimeError('share is full')), redirect_stdout(out):
            backup_note.write(['samba'], ARCHIVE, [])
        self.assertIn('share is full', out.getvalue())


if __name__ == '__main__':
    unittest.main()
