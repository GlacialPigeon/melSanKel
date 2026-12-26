#!/usr/bin/env python3
"""Sizes the owner sees: MiB below 1 GiB, GiB from there on, never 0.00 GiB. And the grammar of one open check."""
import io
import re
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1] / 'src'
sys.path.insert(0, str(SRC))
import backup_estimate
from cli import watching

MIB, GIB = 1024 ** 2, 1024 ** 3


class Sizes(unittest.TestCase):
    def test_unit_follows_the_size(self):
        for size, text in ((0, '0 MiB'), (300, '1 MiB'), (18 * MIB, '18 MiB'), (1023 * MIB, '1023 MiB'), (GIB - 1, '1.00 GiB'),
                           (GIB, '1.00 GiB'), (2048 * MIB, '2.00 GiB'), (int(2.05 * GIB), '2.05 GiB')):
            self.assertEqual(backup_estimate.size_text(size), text)

    def test_no_other_place_formats_a_size_with_two_decimals(self):
        """Archive, copy, notice, cleanup and the bot use the one function."""
        found = [str(path.relative_to(SRC)) for path in SRC.rglob('*.py') if re.search(r':\.2f\} GiB', path.read_text())]
        self.assertEqual(found, ['backup_estimate.py'])


class OpenChecks(unittest.TestCase):
    def shown(self, *states, everything=False):
        readings = [watching.watch.Reading('key', 'disk', 'Check', state, 'detail') for state in states]
        out = io.StringIO()
        with patch.object(watching.watch, 'snapshot', lambda _: (readings, {})), patch.object(watching, 'WatchHost', lambda: None), redirect_stdout(out):
            watching.watch_show(everything)
        return out.getvalue()

    def test_grammar(self):
        self.assertIn('1 check needs a look.', self.shown('warning', 'ok'))
        self.assertIn('2 checks need a look.', self.shown('warning', 'critical'))
        self.assertNotIn('a look', self.shown('ok'))
        self.assertIn('1 check needs a look.', self.shown('warning', 'ok', everything=True))


if __name__ == '__main__':
    unittest.main()
