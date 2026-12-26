"""7.4: the notes of a release and the check before a tag."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(Path(__file__).parent)]
import formats
import release
import release_notes as notes

CHANGELOG = '''# Changelog

Intro text.

## [0.2.0] - 2027-01-15

Second release with enough text.

- one
- two

## [0.1.0] - 2026-12-30

First release text, long enough.

## Development history

Old things.
'''


class Section(unittest.TestCase):
    def test_a_section_ends_at_the_next_heading(self):
        date, body = notes.section(CHANGELOG, '0.2.0')
        self.assertEqual(date, '2027-01-15')
        self.assertTrue(body.startswith('Second release') and body.endswith('- two'))
        self.assertNotIn('First release', body)

    def test_the_last_release_ends_at_a_heading_without_a_number(self):
        self.assertEqual(notes.section(CHANGELOG, '0.1.0')[1], 'First release text, long enough.')

    def test_an_unknown_version_has_no_section(self):
        self.assertIsNone(notes.section(CHANGELOG, '0.3.0'))

    def test_a_section_without_a_date_says_so(self):
        date, _ = notes.section('## [0.1.0] - unreleased\n\ntext text text text text text\n', '0.1.0')
        self.assertEqual(date, 'unreleased')


class Ready(unittest.TestCase):
    def repo(self, changelog, formats_ok=True, dirty=False, tagged=False):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / 'dev/tests').mkdir(parents=True)
        (root / 'CHANGELOG.md').write_text(changelog)
        numbers = formats.numbers() if formats_ok else {'config': 0}
        (root / 'dev/tests/released_formats.json').write_text(json.dumps({'release': release.VERSION, 'formats': numbers}))
        git = lambda *args: subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.org', *args], cwd=root, check=True, capture_output=True)
        git('init', '-q')
        git('add', '-A')
        git('commit', '-qm', 'x')
        if tagged:
            git('tag', release.tag())
        if dirty:
            (root / 'CHANGELOG.md').write_text(changelog + '\nmore\n')
        return root

    def good(self):
        return f'## [{release.VERSION}] - 2027-01-15\n\nA section with enough text in it.\n'

    def test_a_ready_repository_has_no_problem(self):
        self.assertEqual(notes.problems(self.repo(self.good())), [])

    def test_every_problem_is_named(self):
        root = self.repo(f'## [{release.VERSION}] - unreleased\n\nshort\n', formats_ok=False, dirty=True, tagged=True)
        found = ' | '.join(notes.problems(root))
        for part in ('needs a date', 'is empty', 'released_formats', 'not committed', 'exists already'):
            self.assertIn(part, found)

    def test_no_section_at_all(self):
        self.assertIn('has no section', notes.problems(self.repo('# Changelog\n'))[0])

    def test_the_real_changelog_has_the_section_of_the_version_in_the_code(self):
        self.assertIsNotNone(notes.section((ROOT / 'CHANGELOG.md').read_text(), release.VERSION))


if __name__ == '__main__':
    unittest.main()
