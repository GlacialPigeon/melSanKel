#!/usr/bin/env python3
"""`bash install.sh check` and `detect`: one value per line, a problem with what to do, JSON for programs."""
import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'dev/tests'))
import server_view
import setup_config
from _sample_config import sample_config

FOUND = {'system': {'username': 'me', 'uid': 1000, 'gid': 1000, 'hostname': 'lab', 'timezone': 'Europe/Ljubljana', 'architecture': 'aarch64',
                    'os_id': 'debian', 'os_version': '13', 'os_family': 'debian', 'os_codename': 'trixie', 'os_support': 'supported'},
         'support': {'status': 'supported', 'label': 'Debian GNU/Linux 13 (trixie)', 'architecture': 'arm64'},
         'network': {'interface': 'eth0', 'host_ip': '192.0.2.13', 'gateway': '192.0.2.1'},
         'diagnostics': {'model': 'Raspberry Pi 4', 'docker_installed': True, 'docker_accessible': True, 'docker_group_active': True,
                         'sudo_installed': True, 'sudo_cached': True}}


def shown(call):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), patch.dict(os.environ, {'LC_ALL': 'C.UTF-8', 'COLUMNS': '80'}):
        code = call()
    return code, out.getvalue()


class View(unittest.TestCase):
    def check(self, *, load=None, verify=None, sudo=('success', ('works',)), docker=('success', ('works without sudo',))):
        config = sample_config()
        with patch.object(setup_config, 'load', load or (lambda: config)), patch.object(setup_config, 'verify_host', verify or (lambda: config)), \
                patch.object(setup_config, 'config_path', lambda: Path('/home/me/.config/melsankel/config.toml')), \
                patch.object(server_view, '_sudo', lambda: sudo), patch.object(server_view, '_docker', lambda: docker):
            return shown(server_view.check)

    def test_all_is_well(self):
        domain = sample_config()['domain']['name']
        self.assertEqual(self.check(), (0, f"""  ✓ Settings  valid
              /home/me/.config/melsankel/config.toml
  ✓ Domain    {domain}
  ✓ Server    matches the saved settings
  ✓ sudo      works
  ✓ Docker    works without sudo
"""))

    def test_a_problem_does_not_hide_the_other_answers(self):
        def changed():
            raise RuntimeError('Default gateway changed.')
        code, text = self.check(verify=changed, docker=('warning', ('works after you connect over SSH again',)))
        self.assertEqual(code, 1)
        self.assertIn('  ✗ Server    Default gateway changed.\n', text)
        self.assertIn('  ✓ sudo      works\n  ! Docker    works after you connect over SSH again\n', text)
        self.assertEqual(self.check(docker=('', ('not installed yet, step 2 installs it',)))[0], 0, 'before the installation it is no fault')

        def damaged():
            raise ValueError('config.toml is damaged')
        code, text = self.check(load=damaged)
        self.assertEqual(code, 1)
        self.assertIn('✗ Settings  config.toml is damaged', text)
        self.assertNotIn('Domain', text)

    def test_without_settings(self):
        def missing():
            raise FileNotFoundError
        code, text = self.check(load=missing)
        self.assertEqual(code, 1)
        self.assertIn('There are no settings yet.', text)
        self.assertIn('\n    bash install.sh\n', text)

    def test_detect(self):
        with patch.object(setup_config, 'detect', lambda: FOUND):
            self.assertEqual(shown(server_view.detect), (0, """
THIS SERVER
───────────

  System
    Name       lab
    Model      Raspberry Pi 4
    System     Debian GNU/Linux 13 (trixie), supported
    Processor  arm64
    Time zone  Europe/Ljubljana
    User       me

  Network
    Address    192.0.2.13
    Interface  eth0
    Router     192.0.2.1

  Access
    sudo       works
    Docker     works without sudo
"""))
            self.assertEqual(json.loads(shown(lambda: server_view.detect(True))[1]), FOUND)

    def test_the_commands_that_became_a_part_of_check_are_gone(self):
        for name in ('verify', 'permissions'):
            result = subprocess.run(['bash', str(ROOT / 'install.sh'), name], capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertIn('bash install.sh', result.stderr)


if __name__ == '__main__':
    unittest.main()
