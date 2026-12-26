"""`mlsk app list`: a table for a person, JSON only with --json."""
from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
import app_registry  # noqa: E402
import cli.base as base  # noqa: E402
import cli.main as cli_main  # noqa: E402
import final_summary  # noqa: E402


def record(slug, state, hostname=''):
    return {'entry': {'slug': slug, 'name': slug.title(), 'deployment': state, 'hostname': hostname}}


RECORDS = [record('whoami', 'deployed', 'whoami.lab.duckdns.org'), record('worker', 'deployed'),
           record('a-much-longer-name', 'prepared', 'long.lab.duckdns.org'), record('draft', 'saved')]


class AppList(unittest.TestCase):
    def show(self, records, *options):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as temp, patch.object(sys, 'argv', ['mlsk', 'app', 'list', *options]), \
                patch.object(base, 'apply_runtime'), patch.object(base, 'ROOT', Path(temp)), \
                patch.object(final_summary, 'service_states', side_effect=lambda root, apps: {app['slug']: 'STOPPED' if app['slug'] == 'worker' else 'RUNNING' for app in apps}), \
                patch.object(app_registry, 'read_user_apps', return_value=records), contextlib.redirect_stdout(out):
            cli_main.main()
        return out.getvalue()

    def test_a_table(self):
        text = self.show(RECORDS)
        self.assertNotIn('{', text)
        lines = [line for line in text.splitlines() if line.startswith('  ')]
        self.assertEqual(len({line.index(state) for line, state in zip(lines, ('RUNNING', 'STOPPED', 'NOT STARTED', 'NOT STARTED'))}), 1, text)
        self.assertIn('https://whoami.lab.duckdns.org', lines[0])
        self.assertNotIn('https://', lines[1])
        self.assertIn('A-Much-Longer-Name, Draft were added, but not started. Start with:\n\n    sudo mlsk app deploy a-much-longer-name\n    sudo mlsk app deploy draft\n', text)
        self.assertNotIn('https://long', text)

    def test_nothing_yet(self):
        self.assertEqual(self.show([]), '  No applications yet. Add one with:\n\n    sudo mlsk app wizard\n')

    def test_json(self):
        self.assertEqual(json.loads(self.show(RECORDS, '--json'))[0], {'slug': 'whoami', 'name': 'Whoami', 'deployment': 'deployed'})
        self.assertEqual(json.loads(self.show([], '--json')), [])


if __name__ == '__main__':
    unittest.main()
