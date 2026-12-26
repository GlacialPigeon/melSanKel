"""After a restore or an update by WUD the removal still knows the folders and Compose files of melSanKel.

Found on a test VM: a restore put new folders in place, the journal knew only the old ones, and the preview of the
removal said "Services and their data removed: 0" and called all containers foreign.
"""
import contextlib
import io
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'src'), str(Path(__file__).parent)]
import backup_restore
import change_journal as journal
import uninstall

IMAGE = 'services:\n  app:\n    image: {}\n    labels:\n      a: "b"\n'
FIRST = 'louislam/uptime-kuma:2.0.1@sha256:' + 'a' * 64


class Ownership(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='melsankel-ownership-')
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.root = base / 'stacks'
        self.root.mkdir()
        state = base / 'state'
        for target, name, value in ((journal, 'STATE', state), (journal, 'JOURNAL', state / 'changes.jsonl'), (journal, 'SNAPSHOTS', state / 'original'),
                                    (journal, 'MANAGED_ROOT', self.root), (journal, '_root', lambda: None), (uninstall, 'STACKS_ROOT', self.root)):
            active = patch.object(target, name, value)
            active.start()
            self.addCleanup(active.stop)
        self.kuma = self.root / 'uptime-kuma'
        journal.create_managed_dir(str(self.kuma))
        self.compose = self.kuma / 'compose.yaml'
        self.compose.write_text(IMAGE.format(FIRST))
        journal.seal_compose(str(self.compose))

    def replace(self, folder, text):
        """What a restore does: the old folder goes aside and a new one takes its place."""
        aside = folder.with_name(folder.name + '.old')
        if folder.exists():
            folder.rename(aside)
        folder.mkdir()
        (folder / 'compose.yaml').write_text(text)
        if aside.exists():
            shutil.rmtree(aside)

    def manifest(self, *names):
        return {'inventory': {'apps': list(names), 'roots': [{'archive': name, 'source': str(self.root / name), 'kind': 'app'} for name in names]}}

    def projects(self):
        return uninstall._project_list(self.root, uninstall._owned_directories(self.root))

    def test_the_removal_knows_the_restored_folder(self):
        self.replace(self.kuma, IMAGE.format('louislam/uptime-kuma:1.9') + '# an older layout\n')
        self.assertEqual(self.projects(), [], 'the new folder is unknown until the restore records it')
        backup_restore.record_ownership(self.manifest('uptime-kuma'), self.root)
        self.assertEqual(self.projects(), [self.kuma])

    def test_a_folder_the_installation_never_made_is_not_claimed(self):
        self.replace(self.root / 'blog', IMAGE.format('blog:1'))
        backup_restore.record_ownership(self.manifest('uptime-kuma', 'blog'), self.root)
        self.assertEqual(self.projects(), [self.kuma])

    def test_a_restore_outside_the_managed_folder_writes_nothing(self):
        before = journal.JOURNAL.read_text()
        backup_restore.record_ownership(self.manifest('uptime-kuma'), self.root.parent / 'elsewhere')
        self.assertEqual(journal.JOURNAL.read_text(), before)

    def test_a_journal_that_cannot_be_written_does_not_fail_the_restore(self):
        out = io.StringIO()
        with patch.object(journal, '_append', side_effect=OSError('read-only')), contextlib.redirect_stdout(out):
            backup_restore.record_ownership(self.manifest('uptime-kuma'), self.root)
        self.assertIn('run the restore again', ' '.join(out.getvalue().split()))

    def test_an_update_by_wud_changes_only_the_version(self):
        for image in ('louislam/uptime-kuma:2.1.0', 'louislam/uptime-kuma:2.1.0@sha256:' + 'b' * 64):
            self.compose.write_text(IMAGE.format(image))
            self.assertEqual(self.projects(), [self.kuma], image)

    def test_any_other_change_is_still_refused(self):
        for text in (IMAGE.format('evil/uptime-kuma:2.0.1'), IMAGE.format(FIRST) + '    volumes: ["/:/host"]\n', IMAGE.format(FIRST).replace('"b"', '"c"')):
            self.compose.write_text(text)
            with self.assertRaises(RuntimeError):
                self.projects()

    def test_the_preview_names_folders_that_stay(self):
        self.replace(self.kuma, IMAGE.format(FIRST))
        self.assertEqual(uninstall.replaced_folders(journal.plan()), ['uptime-kuma'])
        backup_restore.record_ownership(self.manifest('uptime-kuma'), self.root)
        self.assertEqual(uninstall.replaced_folders(journal.plan()), [])


if __name__ == '__main__':
    unittest.main()
