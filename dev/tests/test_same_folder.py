"""The removal knows its folders again after a start that gave the disks other names (finding 116 on the Debian 13 VM)."""
import datetime
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'src'), str(Path(__file__).parent)]
import change_journal as journal
import uninstall


class SameFolder(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / 'stacks'
        self.app = self.root / 'vaultwarden'
        self.app.mkdir(parents=True)
        self.born = {str(self.root): 1000, str(self.app): 1001}
        for item in (patch.object(journal, '_born', lambda path: self.born.get(str(path), 0)), patch.object(journal, '_root'), patch.object(journal, 'MANAGED_ROOT', self.root),
                     patch.object(journal, 'STATE', self.root.parent / 'state'), patch.object(journal, 'SNAPSHOTS', self.root.parent / 'state/old'),
                     patch.object(journal, 'JOURNAL', self.root.parent / 'state/changes.jsonl'), patch.object(uninstall, 'STACKS_ROOT', self.root)):
            item.start()
            self.addCleanup(item.stop)
        journal._append({'kind': 'managed_dir', 'path': str(self.app), 'status': 'planned'})

    def seal(self, old=False, when=2000):
        """As it was written before the restart, when the disk had another number."""
        journal.seal_managed_dir(str(self.app))
        *rest, last = [json.loads(line) for line in journal.JOURNAL.read_text().splitlines()]
        last['device'] += 7
        last['when'] = datetime.datetime.fromtimestamp(when, datetime.timezone.utc).isoformat()
        if old:
            del last['born']
        journal.JOURNAL.write_text(''.join(json.dumps(line) + '\n' for line in (*rest, last)))

    def known(self):
        status = [item['status'] for item in journal.plan() if item['kind'] == 'managed_dir']
        return uninstall._owned_directories(self.root) == [self.app], status

    def test_the_disk_has_another_number(self):
        for old in (False, True):
            self.seal(old)
            self.assertEqual(self.known(), (True, ['REQUIRES_EXPLICIT_DATA_CONFIRMATION']), old)
            self.assertEqual(uninstall.replaced_folders(journal.plan()), [])
            journal.create_managed_dir(str(self.app))  # `mlsk extra add` and `mlsk access` go through here

    def test_another_folder_in_its_place(self):
        for old, born in ((False, 1002), (True, 3000), (False, 0), (True, 0)):
            self.seal(old)
            self.born[str(self.app)] = born
            self.assertEqual(self.known(), (False, ['PRESERVED_NOT_OWNED']), (old, born))
            with self.assertRaises(RuntimeError):
                journal.create_managed_dir(str(self.app))
            self.born[str(self.app)] = 1001

    def test_the_removal_stops_before_it_asks_and_selftest_says_it(self):
        self.seal()
        details, running = {'tracked_file_changes': journal.plan()}, lambda _: (True, f'{self.app}\n/home/ana/blog\n\n')
        uninstall.refuse_unknown_folders(self.root, details, running)
        self.assertEqual(journal.not_recognised(journal._events()), [])
        self.born[str(self.app)] = 3000
        details = {'tracked_file_changes': journal.plan()}
        with patch.object(uninstall.shutil, 'which', lambda _: '/usr/bin/docker'):
            uninstall.refuse_unknown_folders(self.root, details, lambda _: (True, '/home/ana/blog\n'))
            with self.assertRaises(uninstall.NotRecognised) as raised:
                uninstall.refuse_unknown_folders(self.root, details, running)
        self.assertIn('Nothing was changed.', str(raised.exception))
        import selftest
        from _sample_config import sample_config
        checked = selftest.removal_check(selftest.Context(sample_config(), self.root, journal_events=lambda: [*journal._events(), {'kind': 'apt_baseline'}]))
        self.assertEqual(checked.status, selftest.FAIL)
        self.assertIn('vaultwarden', checked.detail)

    def test_another_number_of_the_folder(self):
        self.seal()
        with patch.object(journal, '_born', lambda path: 1001):
            self.app.rename(self.root / 'old')
            self.app.mkdir()
            self.assertFalse(self.known()[0])

    def test_the_folder_of_all_services(self):
        journal._append({'kind': 'root_created', 'path': str(self.root), 'device': self.root.stat().st_dev + 7, 'inode': self.root.stat().st_ino, 'born': 1000})
        journal.create_stacks_root()
        self.born[str(self.root)] = 1500
        with self.assertRaises(RuntimeError):
            journal.create_stacks_root()

    def test_the_time_is_read_from_the_system(self):
        with patch.object(journal.subprocess, 'run') as run:
            for answer, wanted in (('1798809600\n', 1798809600), ('-\n', 0), ('0\n', 0)):
                run.return_value.stdout = answer
                self.assertEqual(BORN(self.app), wanted)


BORN = journal._born
if __name__ == '__main__':
    unittest.main()
