#!/usr/bin/env python3
"""`Run a backup now` at the end of `mlsk backup configure` runs it; it does not only print the command."""
import io
import sys
import types
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
import backup_configure


class RunNow(unittest.TestCase):
    def finish(self, picked, code=0, new=('local', 'samba')):
        calls, out = [], io.StringIO()

        def run(args, **_):
            calls.append(args)
            return types.SimpleNamespace(returncode=code)
        with patch.object(backup_configure, '_menu', lambda *_, **__: picked), patch.object(backup_configure.subprocess, 'run', run), \
                redirect_stdout(out), redirect_stderr(out):
            try:
                result = backup_configure.finish({}, list(new))
            except SystemExit as stop:
                result = ('exit', stop.code)
        return calls, result, ' '.join(out.getvalue().split())

    def test_now_starts_the_backup(self):
        calls, result, text = self.finish('1')
        self.assertEqual(calls, [['sudo', 'mlsk', 'backup', 'now']])
        self.assertEqual(result, 'now')
        self.assertNotIn('Run it with', text)

    def test_a_failure_is_not_hidden(self):
        _, result, text = self.finish('1', code=1)
        self.assertEqual(result, ('exit', 1))
        self.assertIn('settings are saved', text)
        self.assertIn('sudo mlsk backup now', text)

    def test_waiting_and_nothing_new_start_nothing(self):
        self.assertEqual(self.finish('2')[:2], ([], 'wait'))
        self.assertEqual(self.finish('1', new=())[:2], ([], None))


if __name__ == '__main__':
    unittest.main()
