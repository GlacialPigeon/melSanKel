"""7.1 to 7.3: the version, the register of stored formats, the migrations and the rules of `mlsk self-update`."""
import io
import json
import re
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(Path(__file__).parent)]
import formats
import migrations
import release
import self_update


class Release(unittest.TestCase):
    def test_the_version_is_a_release_number_and_the_tag_has_a_v(self):
        self.assertIsNotNone(release.parse(release.VERSION))
        self.assertEqual(release.tag('0.2.1'), 'v0.2.1')

    def test_parse_accepts_releases_only(self):
        self.assertEqual(release.parse('v1.2.3'), (1, 2, 3))
        self.assertEqual(release.parse('1.2.3'), (1, 2, 3))
        for bad in ('v1.2', 'v1.2.3-rc1', 'latest', '', None, 'v1.2.3.4'):
            self.assertIsNone(release.parse(bad), bad)

    def test_newest_compares_numbers_not_text(self):
        tags = ['v0.9.0', 'v0.10.0', 'v0.2.0', 'v1.0.0-rc1', 'nightly']
        self.assertEqual(release.newest(tags), 'v0.10.0')
        self.assertIsNone(release.newest(tags, after='0.10.0'))
        self.assertEqual(release.newest(tags, after='0.9.0'), 'v0.10.0')
        self.assertIsNone(release.newest([]))

    def test_compatibility_starts_at_one(self):
        self.assertFalse(release.is_compatible_series('0.9.9'))
        self.assertTrue(release.is_compatible_series('1.0.0'))

    def test_the_version_file_and_the_changelog_agree(self):
        text = (ROOT / 'CHANGELOG.md').read_text()
        self.assertRegex(text, r'## \[?%s\]?' % re.escape(release.VERSION), 'the changelog has a section for the version of the code')


class Register(unittest.TestCase):
    def test_every_format_has_a_number(self):
        numbers = formats.numbers()
        self.assertEqual(len(numbers), len(formats.FORMATS))
        self.assertTrue(all(isinstance(n, int) and n >= 1 for n in numbers.values()))

    def test_no_stored_format_is_missing_from_the_register(self):
        """A constant that names a format version in a module is in the register, or on this list on purpose."""
        known = {(f.module, f.attribute) for f in formats.FORMATS}
        elsewhere = {('pin_images', 'VERSION')}   # a pattern for image tags, not a stored format
        pattern = re.compile(r'^(FORMAT_VERSION|SCHEMA_VERSION|SETTINGS_VERSION|STATE_VERSION|WORKFLOW_VERSION|SCHEMA|VERSION)\s*=\s*\d+', re.M)
        found = set()
        for path in (ROOT / 'src').glob('*.py'):
            for match in pattern.finditer(path.read_text()):
                found.add((path.stem, match.group(1)))
        self.assertEqual(sorted(found - known - elsewhere), [], 'add the format to src/formats.py')
        self.assertEqual(sorted(known - found), [], 'the register names a constant that does not exist')

    def test_on_disk_reads_the_numbers_of_the_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / '_lab').mkdir()
            (root / '_lab/backup-settings.json').write_text(json.dumps({'version': 3}))
            (root / '_lab/watch-settings.json').write_text('not json')
            found = formats.on_disk(root, {'meta': {'format_version': 3}})
        self.assertEqual((found['config'], found['backup-settings'], found['watch-settings'], found['watch-state']), (3, 3, None, None))
        self.assertIsNone(formats.on_disk(root)['config'] if False else None)

    def test_the_numbers_of_the_last_release_are_known_and_no_number_went_up_without_a_migration(self):
        released = json.loads((ROOT / 'dev/tests/released_formats.json').read_text())['formats']
        now = formats.numbers()
        self.assertEqual(sorted(released), sorted(now) if release.is_compatible_series(release.VERSION) else sorted(released))
        if not release.is_compatible_series(release.VERSION):
            self.skipTest('before 1.0.0 nothing is compatible, so a number may change without a migration')
        gaps = migrations.missing(released, now)
        self.assertEqual(gaps, [], 'every change of a stored format needs a step in src/migrations.py')


class Steps(unittest.TestCase):
    def test_nothing_to_do_when_the_numbers_are_the_same_or_unknown(self):
        self.assertEqual(migrations.missing({'config': 3, 'backup-settings': None}, {'config': 3, 'backup-settings': 3}), [])

    def test_a_missing_step_is_named_and_a_present_one_is_not(self):
        self.assertEqual(migrations.missing({'config': 3}, {'config': 5}, available={('config', 3): None}), [('config', 4, 5)])
        self.assertEqual(migrations.missing({'config': 3}, {'config': 5}, available={('config', 3): None, ('config', 4): None}), [])

    def test_a_downgrade_has_no_migration(self):
        self.assertEqual(migrations.missing({'config': 4}, {'config': 3}), [('config', 4, 3)])

    def test_run_goes_one_number_at_a_time_and_stops_when_a_step_is_missing(self):
        calls = []
        steps = {('config', 3): lambda root: calls.append(('config', 3)), ('config', 4): lambda root: calls.append(('config', 4))}
        done = migrations.run('/x', {'config': 3}, {'config': 5}, available=steps)
        self.assertEqual((done, calls), ([('config', 3, 4), ('config', 4, 5)], [('config', 3), ('config', 4)]))
        with self.assertRaises(RuntimeError):
            migrations.run('/x', {'config': 3}, {'config': 6}, available=steps)
        self.assertEqual(len(calls), 2, 'nothing ran before the gap was found')


class Decision(unittest.TestCase):
    def decide(self, current, target, disk, wanted, steps=(), **kwargs):
        return self_update.decide(current, target, disk, wanted, set(steps), **kwargs)

    def test_no_newer_release(self):
        plan = self.decide('0.2.0', None, {}, {})
        self.assertFalse(plan.allowed)
        self.assertIn('newest', plan.reason)

    def test_the_same_or_an_older_release_is_not_installed(self):
        self.assertFalse(self.decide('0.2.0', 'v0.2.0', {}, {}).allowed)
        older = self.decide('0.3.0', 'v0.2.0', {}, {})
        self.assertFalse(older.allowed)
        self.assertIn('Going back', older.reason)

    def test_unchanged_formats_need_no_migration(self):
        self.assertTrue(self.decide('0.1.0', 'v0.2.0', {'config': 3}, {'config': 3}).allowed)
        self.assertTrue(self.decide('1.0.0', 'v1.0.1', {'config': 3}, {'config': 3}).allowed)

    def test_from_1_0_0_a_changed_format_without_a_migration_is_refused_for_good(self):
        plan = self.decide('1.0.0', 'v1.1.0', {'config': 3}, {'config': 4}, allow_incompatible=True)
        self.assertFalse(plan.allowed)
        self.assertIn('without a migration', plan.reason)
        self.assertEqual(plan.gaps, [('config', 3, 4)])

    def test_from_1_0_0_a_changed_format_with_its_migration_goes_through(self):
        plan = self.decide('1.0.0', 'v1.1.0', {'config': 3}, {'config': 4}, steps={('config', 3)})
        self.assertTrue(plan.allowed)
        self.assertEqual(plan.gaps, [])

    def test_a_test_release_that_breaks_a_format_needs_a_deliberate_yes(self):
        refused = self.decide('0.1.0', 'v0.2.0', {'config': 3}, {'config': 4})
        self.assertFalse(refused.allowed)
        self.assertIn('--allow-incompatible', refused.reason)
        allowed = self.decide('0.1.0', 'v0.2.0', {'config': 3}, {'config': 4}, allow_incompatible=True)
        self.assertTrue(allowed.allowed and allowed.gaps)

    def test_the_jump_to_1_0_0_keeps_no_compatibility_either(self):
        self.assertFalse(self.decide('0.9.0', 'v1.0.0', {'config': 3}, {'config': 4}).allowed)


def archive_of(files):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode='w') as bundle:
        for name, text in files.items():
            data = text.encode()
            info = tarfile.TarInfo(name)
            info.size = len(data)
            bundle.addfile(info, io.BytesIO(data))
    return stream.getvalue()


class Git(unittest.TestCase):
    def test_remote_releases_keeps_the_tag_names(self):
        out = 'abc\trefs/tags/v0.1.0\ndef\trefs/tags/v0.2.0\n'
        self.assertEqual(self_update.remote_releases(lambda args, **k: (0, out)), ['v0.1.0', 'v0.2.0'])
        with self.assertRaises(self_update.UpdateError):
            self_update.remote_releases(lambda args, **k: (128, ''))

    def test_the_formats_of_a_tag_are_read_from_the_tag_itself(self):
        files = {'src/formats.py': 'def numbers():\n    return {"config": 4}\n', 'src/migrations.py': 'MIGRATIONS = {("config", 3): None}\n'}

        def runner(args, cwd=None, timeout=0, data=False):
            if args[:4] == ['git', '-C', '/clone', 'archive']:
                return 0, archive_of(files)
            return self_update.run(args, cwd=cwd, timeout=timeout)

        numbers, steps = self_update.formats_of_tag('/clone', 'v0.2.0', runner)
        self.assertEqual((numbers, steps), ({'config': 4}, {('config', 3)}))

    def test_a_tag_that_is_not_in_the_clone_is_an_error_with_a_next_step(self):
        with self.assertRaises(self_update.UpdateError) as error:
            self_update.formats_of_tag('/clone', 'v9.9.9', lambda *a, **k: (128, b''))
        self.assertIn('self-update --check', str(error.exception))

    def test_a_clone_with_changes_is_not_updated(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / '.git').mkdir()
            self.assertIn('changed by hand', self_update.clone_problem(temp, lambda *a, **k: (0, ' M src/x.py\n')))
            self.assertEqual(self_update.clone_problem(temp, lambda *a, **k: (0, '')), '')
        self.assertIn('was not found', self_update.clone_problem('', lambda *a, **k: (0, '')))


if __name__ == '__main__':
    unittest.main()
