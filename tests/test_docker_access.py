#!/usr/bin/env python3
"""A session that was open when the user got the group `docker` has no access until the next sign-in; the commands say so."""
import contextlib
import io
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'src'), str(Path(__file__).parent)]
import docker_access
import install_status
import server_view
from cli import base, main, registry


class DockerAccess(unittest.TestCase):
    def older(self, members=('rpi',), groups=(1000,), euid=1000, socket=False):
        with patch.object(os, 'geteuid', return_value=euid), patch.object(os, 'access', return_value=socket), patch.object(os, 'getgroups', return_value=list(groups)), \
                patch.object(os, 'getegid', return_value=1000), patch.object(docker_access.pwd, 'getpwuid', return_value=SimpleNamespace(pw_name='rpi')), \
                patch.object(docker_access.grp, 'getgrnam', return_value=SimpleNamespace(gr_gid=985, gr_mem=list(members))):
            return docker_access.session_is_older()

    def test_only_a_member_whose_session_does_not_know_it_yet(self):
        self.assertTrue(self.older())
        self.assertFalse(self.older(groups=(1000, 985)), 'after the next sign-in')
        self.assertFalse(self.older(members=()), 'not in the group: a new sign-in changes nothing')
        self.assertFalse(self.older(euid=0))
        self.assertFalse(self.older(socket=True))
        with patch.object(os, 'geteuid', return_value=1000), patch.object(os, 'access', return_value=False), patch.object(docker_access.grp, 'getgrnam', side_effect=KeyError):
            self.assertFalse(docker_access.session_is_older(), 'no Docker here')

    def test_a_command_that_needs_docker_says_what_to_do(self):
        config = {'system': {'username': 'rpi'}, 'network': {'host_ip': '192.0.2.20'}}
        for command in (['list'], ['start', 'ntfy'], ['logs', 'wud'], ['app', 'list'], ['selftest']):
            wrong = io.StringIO()
            with patch.object(docker_access, 'session_is_older', return_value=True), patch.object(base, 'load_setup', return_value=config), \
                    patch.object(sys, 'argv', ['mlsk', *command]), contextlib.redirect_stderr(wrong), self.assertRaises(SystemExit) as ended:
                main.main()
            self.assertEqual(ended.exception.code, 1)
            self.assertIn('This SSH session has no access to Docker yet. Connect again: exit ssh rpi@192.0.2.20', ' '.join(wrong.getvalue().split()))
        for name in ('doctor', 'version', 'uninstall', 'backup', 'config'):
            self.assertFalse(registry.get(name).docker, name + ' also helps without Docker')

    def test_status_and_check(self):
        with patch('subprocess.run', side_effect=OSError), \
                patch.object(docker_access, 'session_is_older', side_effect=[True, False]):
            config = {'network': {'host_ip': '192.0.2.20'}}
            self.assertEqual(install_status.server_rows(config)[-1], ('Docker', 'works after you connect over SSH again'))
            self.assertEqual(install_status.server_rows(config)[-1], ('Docker', 'does not answer'))
        with patch.object(server_view.shutil, 'which', return_value='/usr/bin/docker'), patch.object(server_view, '_quiet', return_value=False), \
                patch.object(docker_access, 'session_is_older', return_value=True):
            self.assertEqual(server_view._docker(), ('warning', ('works after you connect over SSH again',)))


if __name__ == '__main__':
    unittest.main()
