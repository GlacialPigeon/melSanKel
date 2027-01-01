"""A command that is not written right is answered in words, with its own help, and never with the lists of argparse (finding 103)."""
import contextlib
import io
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
import cli.main as main
import cli.registry as registry


class Mistyped(unittest.TestCase):
    def say(self, *typed):
        out, err, code = io.StringIO(), io.StringIO(), 0
        with patch.object(sys, 'argv', ['mlsk', *typed]), patch.dict(os.environ, {'COLUMNS': '100', 'NO_COLOR': '1', 'LC_ALL': 'C.UTF-8'}), \
                patch.object(main.plugins, 'stop_if_broken'), patch.object(main.acting, 'as_root', side_effect=AssertionError('it must not run')), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                main.main()
            except SystemExit as stop:
                code = stop.code
        for text in (out.getvalue(), err.getvalue()):
            self.assertNotIn('usage:', text)
            self.assertNotIn('choose from', text)
        return out.getvalue(), err.getvalue(), code

    def test_help_of_every_command(self):
        for command in registry.visible():
            if command.rows and command.name != 'help':
                wanted = self.say('help', command.name)[0]
                self.assertIn('MLSK ' + command.name.upper(), wanted)
                for asked in (('help',), ('-h',), ('--help',)):
                    self.assertEqual(self.say(command.name, *asked), (wanted, '', 0), (command.name, asked))
        self.assertEqual(self.say('ssh', 'add', '-h')[2], 0)

    def test_every_command_that_gets_something_unknown(self):
        for command in (command for command in registry.visible() if command.name != 'help'):
            out, err, code = self.say(command.name, '--nothing-like-this')
            self.assertEqual((out, code), ('', 2), command.name)
            self.assertIn(f'✗ mlsk {command.name} ', err)

    def test_what_is_said(self):
        self.assertIn('✗ mlsk ssh does not know "ad"\n', self.say('ssh', 'ad')[1])
        self.assertIn('✗ mlsk restart needs more than that\n', self.say('restart')[1])
        users = self.say('users')[1]
        self.assertIn('✗ There is no command "users". Did you mean:\n\n    mlsk people  The list of people', users)
        self.assertIn('    mlsk ssh     Who can sign in', users)
        self.assertTrue(users.endswith('  All commands: mlsk help\n'))
        self.assertIn('mlsk status ', self.say('stauts')[1])
        self.assertEqual(self.say('xyzzy')[1], '  ✗ There is no command "xyzzy".\n\n  All commands: mlsk help\n')

    def test_a_newer_python_says_it_in_other_words(self):
        for message in ("argument action: invalid choice: 'ad', maybe you meant 'add'? (choose from 'setup', 'add', 'remove')",
                        "argument action: invalid choice: 'ad' (choose from setup, add, remove)", "argument action: invalid choice: 'ad' (choose from 'setup', 'add')"):
            err = io.StringIO()
            with contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
                main._say_wrong(['ssh', 'ad'], message)
            self.assertIn(' mlsk ssh does not know "ad"\n', err.getvalue())

    def test_the_other_words_lead_to_something_and_are_no_command(self):
        names = {command.name for command in registry.visible()}
        for command in registry.visible():
            self.assertEqual(names & {*command.also}, set(), command.name)


if __name__ == '__main__':
    unittest.main()
