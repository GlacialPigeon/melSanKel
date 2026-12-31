"""Step 5: the address of the server is made permanent as chosen in the settings; a question comes only when that fails."""
from __future__ import annotations

import contextlib
import io
import os
import signal
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'dev/tests'))
import change_journal  # noqa: E402
import phase_state  # noqa: E402
import setup_config  # noqa: E402
import plugins  # noqa: E402
import static_ip  # noqa: E402
from _sample_config import sample_config  # noqa: E402

ADDRESS = '192.0.2.20'
FILE = Path('/etc/NetworkManager/system-connections/melsankel-static.nmconnection')


def undone(text):
    error = RuntimeError(text)
    error.reverted = True
    return error


class Step(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.config = Path(temp.name) / 'config/config.toml'
        self.status = Path(temp.name) / 'status'
        self.status.mkdir()

    def save(self, stable_ip, reserve):
        config = sample_config()
        config['network'].update(host_ip=ADDRESS, stable_ip=stable_ip, **({} if reserve is None else {'reserve': reserve}))
        setup_config.save(self.config, config)

    def go(self, stable_ip, results=(), answers=(), system='networkmanager', finished=None, restore=(), reserve=None):
        """`results`: what each attempt gives: a path or an error. Returns the exit code and the screen."""
        self.save(stable_ip, reserve)
        results, answers, screen = list(results), list(answers), io.StringIO()

        def attempt(*_args):
            result = results.pop(0)
            if isinstance(result, BaseException):
                raise result
            return result

        def answer(prompt=''):
            if not answers:
                raise EOFError
            value = answers.pop(0)
            if isinstance(value, BaseException):
                raise value
            return value
        with patch.dict(os.environ, {'MLSK_CONFIG': str(self.config), 'COLUMNS': '80', 'LC_ALL': 'C.UTF-8', 'SUDO_USER': 'owner'}), \
             patch.object(static_ip, '_make_permanent', attempt), patch.object(static_ip, 'detect_system', lambda _i: system), \
             patch.object(static_ip, '_finished_before', lambda _a: finished), \
             patch.object(static_ip, '_address_now', lambda _i: ADDRESS), \
             patch.object(phase_state, 'STATUS', self.status), patch.object(phase_state, '_root_owned', lambda _d: True), \
             patch('os.geteuid', lambda: 0), patch('builtins.input', answer), \
             contextlib.redirect_stdout(screen), contextlib.redirect_stderr(screen):
            for phase in ('system', 'dns-core'):
                phase_state.mark(phase)
            (self.status / 'stale.done').write_text('from other settings')
            code = static_ip.main(['apply', str(ROOT), *restore])
            self.finished = [name for name in ('system', 'dns-core', 'stale') if phase_state.is_done(name)]
            self.saved = setup_config.load()['network']['stable_ip']
        self.assertEqual((results, answers), ([], []), 'every attempt and answer was used')
        return code, screen.getvalue()

    def test_nothing_is_asked_when_it_works(self):
        code, text = self.go('installer', [FILE])
        self.assertEqual((code, self.saved), (0, 'installer'))
        self.assertIn(f'  ✓ The server keeps {ADDRESS}, set in:\n    {FILE}\n\n', text)
        self.assertIn('  Your router must not give this address to another device.\n  Reserve it there, or start its DHCP range after it.\n', text)
        self.assertIn('makes the current address of the server permanent', text)
        self.assertIn('\n    bash install.sh continue\n', text)
        self.assertNotIn('[1]', text)

    def test_an_earlier_attempt_that_succeeded_is_not_repeated(self):
        code, text = self.go('installer', finished=FILE, system='')
        self.assertEqual((code, self.saved), (0, 'installer'))
        self.assertIn(f'✓ The server keeps {ADDRESS}, set in:\n    {FILE}\n\n', text)
        self.assertIn('  Your router must not give this address to another device.\n  Reserve it there, or start its DHCP range after it.\n', text)
        self.assertNotIn('makes the current address', text)

    def test_the_router_keeps_it(self):
        code, text = self.go('router', answers=['1'])
        self.assertEqual((code, self.saved), (0, 'router'))
        self.assertIn('\n  Is the address reserved in your router?\n\n  [1] Yes, continue\n  [2] Pause installation\n', text)
        self.assertRegex(text, f'  Reserve this address in your router, so it never changes:\n    Address +{ADDRESS}\n')
        self.assertNotIn('melSanKel now makes', text)

    def test_the_reservation_waits_for_the_person(self):
        for answers in (['2'], []):
            code, text = self.go('router', answers=answers)
            self.assertEqual(code, 3)
            self.assertIn('Installation paused. Resume with:\n    bash install.sh continue\n', text)
            self.config.unlink()
        code, text = self.go('installer', [FILE], ['1'], reserve=True)
        self.assertEqual(code, 0)
        self.assertLess(text.index('The server keeps'), text.index('Is the address reserved in your router?'))

    def test_the_headings_know_whether_the_router_is_needed(self):
        for reserve, said in ((None, ''), (False, 'False'), (True, 'True')):
            self.save('installer', reserve)
            with patch.dict(os.environ, {'MLSK_CONFIG': str(self.config)}):
                self.assertEqual(setup_config.read_field('network.reserve'), said)
            self.config.unlink()

    def test_a_restore_goes_on_alone(self):
        code, text = self.go('router', restore=['restore'])
        self.assertEqual(code, 0)
        self.assertIn('Reserve this address in your router', text)
        self.assertNotIn('[1]', text)

    def test_a_failure_asks_and_can_be_tried_again(self):
        code, text = self.go('installer', [undone('The server did not answer.'), FILE], ['1'])
        self.assertEqual((code, self.saved), (0, 'installer'))
        self.assertIn('  ✗ The address could not be made permanent: the server did not answer.\n  The previous network settings are back.\n', text)
        self.assertIn('  [1] Try again\n  [2] Reserve it in my router instead\n  [3] Pause installation\n', text)
        self.assertIn('✓ The server keeps', text)

    def test_settings_are_back_is_said_only_when_they_were_changed(self):
        _, text = self.go('installer', [RuntimeError('eth0 does not have exactly one default gateway.')], ['3'])
        self.assertNotIn('settings are back', text)

    def test_the_router_instead_is_saved_and_no_finished_step_is_lost(self):
        code, text = self.go('installer', [undone('The server did not answer.')], ['2', '1'])
        self.assertEqual((code, self.saved), (0, 'router'))
        self.assertIn('Reserve this address in your router', text)
        self.assertEqual(self.finished, ['system', 'dns-core'])

    def test_a_network_that_changed_since_the_settings_goes_to_the_router(self):
        code, text = self.go('installer', answers=['1'], system='')
        self.assertEqual((code, self.saved), (0, 'router'))
        self.assertIn('This network cannot be set up by melSanKel', text)
        self.assertEqual(self.finished, ['system', 'dns-core'])

    def test_pause_and_ctrl_c_say_how_to_resume(self):
        for answers in (['3'], [], [KeyboardInterrupt()]):
            code, text = self.go('installer', [undone('The server did not answer.')], answers)
            self.assertEqual((code, self.saved), (3, 'installer'))
            self.assertIn('Installation paused. Resume with:\n    bash install.sh continue\n', text)
            self.config.unlink()

    def test_ctrl_c_during_the_change(self):
        code, text = self.go('installer', [KeyboardInterrupt()])
        self.assertEqual(code, 3)
        self.assertNotIn('Traceback', text)


class LostSession(unittest.TestCase):
    """The step says: connect again and run `bash install.sh continue`. That has to work wherever the session was lost."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)

    def finished(self, name, text, *, sealed=True, edited=False, new=True, others=None, kept=True):
        if not kept:
            self.base = self.base / 'again'
            self.base.mkdir()
        path = self.base / name
        path.parent.mkdir(exist_ok=True)
        if not new:
            path.write_text('iface eth0 inet dhcp\n')
        state = self.base / 'state'
        with patch.object(change_journal, '_root'), patch.object(change_journal, 'STATE', state), \
             patch.object(change_journal, 'JOURNAL', state / 'changes.jsonl'), patch.object(change_journal, 'SNAPSHOTS', state / 'original'), \
             patch.object(static_ip, 'NEW_FILES', (self.base / 'melsankel-static.nmconnection',)):
            for other, content in (others or {}).items():
                change_journal.before_file(str(self.base / other))
                (self.base / other).write_bytes(content)
                change_journal.after_file(str(self.base / other))
            change_journal.before_file(str(path))
            path.write_text(text)
            if sealed:
                change_journal.after_file(str(path))
            if edited:
                path.write_text(text + '# edited')
            return static_ip._finished_before(ADDRESS)

    def test_a_finished_change_is_found_again(self):
        text = f'address1={ADDRESS}/24'
        self.assertEqual(self.finished('melsankel-static.nmconnection', text), self.base / 'melsankel-static.nmconnection')

    def test_an_existing_file_of_ifupdown(self):
        text = f'{static_ip.MARKERS[0]} (this was: iface eth0 inet dhcp)\n    address {ADDRESS}/24\n'
        self.assertEqual(self.finished('interfaces', text, new=False), self.base / 'interfaces')

    def test_other_files_of_the_journal_are_not_text(self):
        """Found on the Raspberry Pi: the journal also holds the keys of the package sources, which are binary."""
        text = f'address1={ADDRESS}/24'
        self.assertEqual(self.finished('melsankel-static.nmconnection', text, others={'docker.gpg': b'\x99\x02\x0d\x04'}),
                         self.base / 'melsankel-static.nmconnection')
        self.assertIsNone(self.finished('other.conf', text, others={'tailscale.gpg': b'\x99\x02\x0d\x04'}, kept=False))

    def test_what_is_not_a_finished_change(self):
        text = f'address1={ADDRESS}/24'
        for number, options in enumerate((dict(sealed=False), dict(edited=True))):
            self.base = self.base / str(number)
            self.base.mkdir()
            self.assertIsNone(self.finished('melsankel-static.nmconnection', text, **options), options)
        self.assertIsNone(self.finished('other.conf', text))
        self.assertIsNone(self.finished('melsankel-static.nmconnection', 'address1=192.0.2.99/24'))

    def test_the_change_goes_on_without_the_terminal(self):
        with static_ip._without_the_terminal():
            os.kill(os.getpid(), signal.SIGHUP)  # would end this test
        self.assertEqual(signal.getsignal(signal.SIGHUP), signal.SIG_DFL)


class WholeStep(unittest.TestCase):
    """Nothing of the step itself is replaced: a real journal with a binary file in it, and commands that answer like a Raspberry Pi."""

    def test_from_the_settings_to_the_file_and_once_more(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            config = sample_config()
            config['network'].update(host_ip=ADDRESS, interface='eth0', stable_ip='installer')
            setup_config.save(base / 'config/config.toml', config)
            (base / 'bin').mkdir()
            for name, text in {
                    'ip': 'case "$*" in *addr*) echo \'[{"addr_info":[{"scope":"global","local":"%s","prefixlen":24}]}]\' ;; '
                          '*route*) echo \'[{"gateway":"192.0.2.1"}]\' ;; esac' % ADDRESS,
                    'nmcli': 'echo "nmcli $*" >>"%s/calls"; [[ "$*" != *GENERAL.CONNECTION* ]] || echo "Wired connection 1"' % base,
                    'systemd-run': 'echo "systemd-run" >>"%s/calls"' % base, 'systemctl': 'echo "systemctl $*" >>"%s/calls"' % base,
                    'ping': 'exit 0'}.items():
                (base / 'bin' / name).write_text('#!/usr/bin/env bash\n' + text + '\n')
                (base / 'bin' / name).chmod(0o755)
            target, state, key = base / 'melsankel-static.nmconnection', base / 'state', base / 'docker.gpg'
            files = (base / 'netplan.yaml', target, base / 'static.network')
            with patch.dict(os.environ, {'MLSK_CONFIG': str(base / 'config/config.toml'), 'COLUMNS': '200', 'LC_ALL': 'C.UTF-8',
                                         'PATH': f"{base / 'bin'}:{os.environ['PATH']}"}), \
                 patch.object(change_journal, '_root'), patch.object(change_journal, 'STATE', state), \
                 patch.object(change_journal, 'JOURNAL', state / 'changes.jsonl'), patch.object(change_journal, 'SNAPSHOTS', state / 'original'), \
                 patch.object(static_ip, 'NEW_FILES', files), patch.object(plugins.get('network_systems', 'networkmanager'), 'NEW_FILE', target), \
                 patch.object(static_ip, 'detect_system', lambda _i: 'networkmanager'):
                change_journal.before_file(str(key))
                key.write_bytes(b'\x99\x02\x0d\x04')
                change_journal.after_file(str(key))
                screens = []
                for _ in range(2):
                    screen = io.StringIO()
                    with contextlib.redirect_stdout(screen), contextlib.redirect_stderr(screen):
                        self.assertEqual(static_ip.main(['apply', str(ROOT)]), 0, screen.getvalue())
                    screens.append(screen.getvalue())
                statuses = {Path(item['path']).name: item['status'] for item in change_journal.plan()}
            for text in screens:
                self.assertIn(f'✓ The server keeps {ADDRESS}, set in:\n    {target}\n', text)
            self.assertIn('makes the current address of the server permanent', screens[0])
            self.assertNotIn('makes the current address of the server permanent', screens[1])
            self.assertIn(f'address1={ADDRESS}/24,192.0.2.1', target.read_text())
            self.assertEqual(statuses, {'docker.gpg': 'READY_TO_REVERT', target.name: 'READY_TO_REVERT'})
            calls = (base / 'calls').read_text().splitlines()
            self.assertEqual(calls.count('systemd-run'), 1)
            self.assertEqual(calls[-1], 'systemctl stop melsankel-ip-rollback.timer')


class SettingsText(unittest.TestCase):
    def test_the_choice_does_not_promise_a_question(self):
        self.assertNotIn('asks you first', (ROOT / 'src/setup_config.py').read_text())


if __name__ == '__main__':
    unittest.main()
