"""The parts of the bot that every command uses: the split of long replies, the text helpers (5.4)."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'src')]
import bot_text as t


class Split(unittest.TestCase):
    def test_a_short_text_is_one_piece(self):
        self.assertEqual(t.split_message('hello'), ['hello'])

    def test_every_piece_fits_and_nothing_is_lost(self):
        text = '\n'.join(f'line {n} ' + 'x' * 90 for n in range(300))
        pieces = t.split_message(text)
        self.assertGreater(len(pieces), 1)
        self.assertTrue(all(len(piece) <= t.MESSAGE_LIMIT for piece in pieces))
        self.assertEqual('\n'.join(pieces).split('\n'), text.split('\n'))

    def test_a_pre_block_is_closed_and_opened_again(self):
        text = '<pre>\n' + '\n'.join('y' * 100 for _ in range(120)) + '\n</pre>\nend'
        pieces = t.split_message(text)
        self.assertGreater(len(pieces), 1)
        for piece in pieces:
            self.assertEqual(piece.count('<pre>'), piece.count('</pre>'), piece[:30])
        self.assertTrue(pieces[-1].endswith('end'))

    def test_one_endless_line_is_cut(self):
        pieces = t.split_message('z' * 10000)
        self.assertTrue(all(len(piece) <= t.MESSAGE_LIMIT for piece in pieces))
        self.assertEqual(''.join(pieces), 'z' * 10000)


class Text(unittest.TestCase):
    def test_ago(self):
        self.assertEqual(t.ago(None), 'never')
        self.assertEqual(t.ago(30), 'just now')
        self.assertEqual(t.ago(3 * 3600), '3 h ago')
        self.assertEqual(t.ago(3 * 86400), '3 days ago')

    def test_esc(self):
        self.assertEqual(t.esc('<b>&'), '&lt;b&gt;&amp;')


if __name__ == '__main__':
    unittest.main()
