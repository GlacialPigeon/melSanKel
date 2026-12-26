#!/usr/bin/env python3
"""`mlsk app inspect`: what a Compose file holds, dangerous settings first, and what stops the wizard."""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
import cli.main as cli_main  # noqa: E402

RISKY = """services:
  web:
    image: nginx:1.29
    ports: ["8086:80", {target: 443, published: 8443}]
    expose: ["80", "9000/tcp"]
    volumes: ["./html:/h"]
  worker:
    build: .
    privileged: true
"""


class Inspect(unittest.TestCase):
    def show(self, name, *, stops=False):
        out, err = io.StringIO(), io.StringIO()
        with patch.object(sys, 'argv', ['mlsk', 'app', 'inspect', *([name] if name else [])]), patch.dict('os.environ', {'COLUMNS': '80', 'LC_ALL': 'C.UTF-8'}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            if stops:
                with self.assertRaises(SystemExit):
                    cli_main.main()
            else:
                cli_main.main()
        return err.getvalue() if stops else out.getvalue()

    def folder(self, text):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        (Path(temp.name) / 'compose.yaml').write_text(text)
        return temp.name

    def test_a_simple_file(self):
        folder = self.folder('services:\n  whoami:\n    image: traefik/whoami\n    ports: ["8085:80"]\n')
        for given in (folder, folder + '/compose.yaml'):
            self.assertTrue(self.show(given).endswith("""
  whoami  traefik/whoami
          port 80 in the container

  Nothing here needs a review. Add it with:

    sudo mlsk app wizard
"""), self.show(given))

    def test_the_dangerous_part_comes_first(self):
        folder = self.folder(RISKY)
        (Path(folder) / 'html').mkdir()
        self.assertTrue(self.show(folder).endswith("""
  High risk, these can control the whole server:
    worker  runs privileged

  The wizard also asks you about:
    web     volumes: ./html:/h
    worker  build: .

  Services
    web     nginx:1.29
            ports 80, 443, 9000 in the container
    worker  built from this folder

  Add it with:

    sudo mlsk app wizard
"""), self.show(folder))

    def test_what_is_missing_stops_the_wizard(self):
        text = self.show(self.folder('services:\n  web:\n    image: nginx:1.29\n    env_file: .env\n'))
        self.assertIn('Missing, it cannot be added like this:\n    web env_file: missing file .env\n', text)
        self.assertNotIn('app wizard', text)

    def test_errors_say_what_is_wrong(self):
        self.assertIn('There is no file /nowhere/compose.yaml', self.show('/nowhere/compose.yaml', stops=True))
        self.assertIn('mlsk app inspect ~/apps/whoami', self.show('', stops=True))
        self.assertIn('The Compose file has no services', self.show(self.folder('services: {}\n'), stops=True))
        with tempfile.TemporaryDirectory() as empty:
            self.assertIn('There is no compose.yaml in ' + empty, ' '.join(self.show(empty, stops=True).split()))


class Added(unittest.TestCase):
    """The folder of an application that was added: its real version and its state, and no advice to add it once more."""

    def show(self, state, *, deployment='deployed', update=True):
        import app_registry
        import cli.base as base
        import final_summary
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            (root / 'whoami').mkdir()
            (root / 'whoami/compose.yaml').write_text('services:\n  app:\n    image: traefik/whoami:v1.10.3\n  db:\n    image: postgres:17\n')
            (root / 'whoami/compose.melsankel.yaml').write_text('services:\n  app:\n    image: traefik/whoami:v1.1%s@sha256:abc\n  db:\n    image: postgres:17\n' % ('2.0' if update else '0.3'))
            entry = {'slug': 'whoami', 'name': 'Whoami', 'deployment': deployment}
            out = io.StringIO()
            with patch.object(sys, 'argv', ['mlsk', 'app', 'inspect', str(root / 'whoami')]), patch.dict('os.environ', {'COLUMNS': '80', 'LC_ALL': 'C.UTF-8'}), \
                    patch.object(base, 'apply_runtime'), patch.object(base, 'ROOT', root), patch.object(app_registry, 'read_user_apps', return_value=[{'entry': entry}]), \
                    patch.object(final_summary, 'service_states', return_value={'whoami': state}), contextlib.redirect_stdout(out):
                cli_main.main()
            return out.getvalue().split('────\n', 1)[1]

    def test_the_version_that_runs(self):
        self.assertEqual(self.show('RUNNING'), """
  app  traefik/whoami:v1.12.0, added as v1.10.3
  db   postgres:17

  Whoami is added already and runs.
""")
        self.assertIn('  app  traefik/whoami:v1.10.3\n', self.show('RUNNING', update=False))

    def test_what_to_do_when_it_does_not_run(self):
        self.assertTrue(self.show('STOPPED').endswith('  Whoami is added already, but it does not run. Start it with:\n\n    mlsk start whoami\n'))
        self.assertTrue(self.show('ERROR').endswith('  Whoami is added already. How it is now:\n\n    mlsk app list\n'))
        self.assertTrue(self.show('', deployment='prepared').endswith('  Whoami is added already, but not started. Start it with:\n\n    sudo mlsk app deploy whoami\n'))


if __name__ == '__main__':
    unittest.main()
