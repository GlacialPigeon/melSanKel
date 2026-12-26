#!/usr/bin/env python3
"""The recovery key is shown once and is gone from the terminal, and its history, afterwards. Nothing else is erased."""
import io
import os
import re
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import backup_configure
import interaction
import terminal_format
from interaction import Paused

KEY = 'AGE-SECRET-KEY-1' + 'TESTONLY' * 7 + 'AB'  # 74 characters, as long as a real one
ENTER, LEAVE = '\033[?1049h', '\033[?1049l'


class Terminal(io.StringIO):
    def isatty(self):
        return True


def shown(data, lines, columns):
    """The history and the screen of a terminal of this size after `data`: every row, from the oldest one.

    Only what melSanKel writes is known; the separate screen is dropped, and any other sequence is an error.
    """
    history, screen, row, column = [], [''], 0, 0
    data = re.sub(re.escape(ENTER) + '.*?' + re.escape(LEAVE), '', data, flags=re.S)
    for part in re.findall(r'\033\[[0-9;?]*[A-Za-z]|.', data, flags=re.S):
        if part.startswith('\033['):
            if part.endswith('A'):
                row = max(0, row - int(part[2:-1]))
            elif part == '\033[J':
                screen[row:] = [screen[row][:column]]
            elif not part.endswith('m'):
                raise AssertionError(repr(part))
            continue
        if part == '\r':
            column = 0
            continue
        if part == '\n' or column == columns:
            row, column = row + 1, 0
            if row == len(screen):
                screen.append('')
            if len(screen) > lines:
                history.append(screen.pop(0))
                row -= 1
            if part == '\n':
                continue
        screen[row] = screen[row][:column].ljust(column) + part + screen[row][column + 1:]
        column += 1
    return [line.rstrip() for line in history + screen]


class KeyScreen(unittest.TestCase):
    def create(self, out, typed, menu=(), term='xterm-256color', size=(40, 100), before=60):
        typed, menu = iter(typed), iter(menu)

        def read(prompt):
            value = next(typed)
            out.write(prompt)
            if isinstance(value, type):
                raise value
            out.write('\n')
            return value
        with patch.dict(os.environ, {'TERM': term, 'COLUMNS': str(size[1]), 'LINES': str(size[0]), 'LC_ALL': 'C.UTF-8'}), redirect_stdout(out), \
                patch.object(backup_configure.manager, 'generate_key', lambda: (KEY, 'age1public')), \
                patch.object(interaction.getpass, 'getpass', read), \
                patch.object(backup_configure, '_menu', lambda *_, **__: next(menu)):
            for number in range(before):
                terminal_format.output(f'  earlier {number}')
            terminal_format.output('  Choice: 3')
            terminal_format.after_input()
            try:
                return backup_configure.create(rotating=True)
            finally:
                terminal_format.output('  what comes next')

    def after(self, text, size):
        rows = shown(text, *size)
        return rows[rows.index('  Choice: 3'):], rows

    def test_only_the_confirmation_stays(self):
        # a full and a nearly empty screen, wide and exactly 80 columns, and rows that are wrapped
        for size in ((40, 100), (24, 80), (47, 150), (40, 44)):
            for before in (60, 2):
                out = Terminal()
                self.assertEqual(self.create(out, [KEY], size=size, before=before), (KEY, 'age1public'))
                rest, rows = self.after(out.getvalue(), size)
                self.assertEqual(rest[:8], ['  Choice: 3', '', 'NEW RECOVERY KEY', '─' * 16, '', '  ✓ Recovery key confirmed',
                                            '  what comes next', ''], (size, before))
                self.assertEqual([row for row in rows if row.startswith('  earlier')], [f'  earlier {n}' for n in range(before)])
                self.assertNotIn('AGE-SECRET', ''.join(rows))
                self.assertNotIn('\033[2J', out.getvalue())
                self.assertNotIn(ENTER, out.getvalue())

    def test_the_text_says_why_and_that_the_key_goes_away(self):
        out = Terminal()
        self.create(out, [KEY])
        text = out.getvalue()
        for part in ('You need this key to restore your backups.', 'Vaultwarden alone is not enough, because it runs on this server.',
                     'The key is shown only once. It disappears when you confirm it.', 'Enter the key to confirm (hidden): '):
            self.assertIn(part, text)

    def test_a_wrong_or_empty_entry_can_see_the_key_again(self):
        for wrong in ('wrong', ''):
            out = Terminal()
            self.create(out, [wrong, wrong, KEY], ['1', '1'], size=(24, 80))
            self.assertEqual(out.getvalue().count(KEY), 3)
            rest, rows = self.after(out.getvalue(), (24, 80))
            self.assertNotIn('AGE-SECRET', ''.join(rows))
            self.assertEqual(rest.count('  ✗ This is not the same key'), 2)
            self.assertEqual(rest.count('  ✓ Recovery key confirmed'), 1)

    def test_pause_and_interrupt_remove_the_key(self):
        for typed, menu, error in ((['wrong'], ['2'], Paused), ([KeyboardInterrupt], [], KeyboardInterrupt), ([EOFError], [], EOFError)):
            out = Terminal()
            with self.assertRaises(error):
                self.create(out, typed, menu)
            rest, rows = self.after(out.getvalue(), (40, 100))
            self.assertNotIn('AGE-SECRET', ''.join(rows))
            self.assertNotIn('  You need this key to restore your backups.', ' '.join(rest))
            self.assertIn('  what comes next', rest)

    def test_a_very_small_terminal_uses_the_separate_screen(self):
        # what scrolls out of the screen could not be erased any more
        for size in ((12, 100), (20, 50)):
            out = Terminal()
            self.create(out, [KEY], size=size)
            text = out.getvalue()
            self.assertIn(KEY, text.split(ENTER)[1].split(LEAVE)[0])
            rest, rows = self.after(text, size)
            self.assertNotIn('AGE-SECRET', ''.join(rows))
            self.assertIn('  ✓ Recovery key confirmed', rest)

    def test_without_a_capable_terminal_the_key_stays_and_the_text_does_not_promise_more(self):
        for out, term in ((io.StringIO(), 'xterm'), (Terminal(), 'dumb')):
            self.create(out, [KEY], term=term)
            self.assertIn(KEY, out.getvalue())
            self.assertNotIn('\033[?1049', out.getvalue())
            self.assertIn('The key is shown only once.', out.getvalue())
            self.assertNotIn('It disappears', out.getvalue())


if __name__ == '__main__':
    unittest.main()
