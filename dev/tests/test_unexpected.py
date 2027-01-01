"""An error that nobody thought of: three lines for the person, everything else in a file for the report (finding 128)."""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
import cli.base as base
import cli.main as main
import log_rotation
import unexpected


class Unexpected(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def run_it(self, problem):
        err = io.StringIO()
        with patch.object(base, 'ROOT', self.root), patch.object(main, 'main', problem), patch.object(sys, 'argv', ['mlsk', 'access', 'dns', 'more']), \
                patch.dict(os.environ, {'COLUMNS': '100', 'NO_COLOR': '1', 'LC_ALL': 'C.UTF-8'}), contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            try:
                main.entry()
            except SystemExit as stop:
                return stop.code, err.getvalue()
        return 0, err.getvalue()

    def test_three_lines_and_a_file(self):
        (self.root / '_lab').mkdir()

        def problem():
            base.run(['true'], nonsense='password=hunter2-hunter2')
        code, text = self.run_it(problem)
        self.assertEqual(code, 1)
        lines = text.strip('\n').splitlines()
        self.assertEqual(lines[0][4:], 'This is a mistake in melSanKel, not yours')
        self.assertRegex(lines[1], r'^    TypeError in cli/base\.py, line \d+$')
        self.assertEqual(lines[2:], ['', '  The details are saved. Make a report and send it to the developer:', '', '    bash install.sh report'])
        saved = (self.root / unexpected.NAME).read_text()
        self.assertIn(' mlsk access dns ==\n', saved)
        self.assertIn('Traceback', saved)
        self.assertIn('nonsense', unexpected.saved(self.root))
        self.assertEqual((self.root / unexpected.NAME).stat().st_mode & 0o777, 0o600)
        self.assertIn(self.root / unexpected.NAME, log_rotation.melsankel_logs(self.root))

    def test_without_a_place_for_the_details(self):
        def problem():
            raise KeyError('x')
        with self.assertRaises(KeyError):
            self.run_it(problem)
        self.assertEqual(unexpected.saved(self.root), '')

    def test_expected_errors_stay_as_they_are(self):
        (self.root / '_lab').mkdir()

        def problem():
            raise RuntimeError('The disk is full')
        code, text = self.run_it(problem)
        self.assertEqual(code, 1)
        self.assertTrue(text.endswith(' The disk is full\n') and 'mistake in melSanKel' not in text, text)
        self.assertFalse((self.root / unexpected.NAME).exists())


if __name__ == '__main__':
    unittest.main()
