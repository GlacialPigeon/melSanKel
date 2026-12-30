"""`mlsk help all` shows every command and everything that can be asked of it. Found on the Debian VM: nobody was told of `mlsk scanner`."""
import argparse
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
import cli.main as main
import cli.registry as registry

# Only for the installation and for timers, or another name for the same.
NOT_SHOWN = {('core-summary', None), ('backup', 'timer'), ('vault', 'connect')}


class Help(unittest.TestCase):
    def setUp(self):
        self.rows = {}
        for _, rows in registry.help_sections(advanced=True):
            for usage, _ in rows:
                plain = usage.removeprefix('sudo ')
                self.rows.setdefault(plain.split()[1], []).append(plain)
        self.parsers = next(action for action in main.build_parser()[0]._actions if isinstance(action, argparse._SubParsersAction)).choices

    def test_every_command_and_action(self):
        missing = []
        for command in registry.visible():
            rows = self.rows.get(command.name, [])
            if not rows and (command.name, None) not in NOT_SHOWN:
                missing.append(command.name)
            for action in self.parsers[command.name]._actions:
                if not rows or not action.choices or action.option_strings:
                    continue
                words = {word for usage in rows for word in re.split(r'[ |\[\]]+', usage)}
                missing += [f'{command.name} {choice}' for choice in action.choices if str(choice) not in words and (command.name, choice) not in NOT_SHOWN]
                if action.nargs == '?' and not any(usage == 'mlsk ' + command.name or usage.startswith(f'mlsk {command.name} [') for usage in rows):
                    missing.append(f'{command.name} without anything')
        self.assertEqual(missing, [])


if __name__ == '__main__':
    unittest.main()
