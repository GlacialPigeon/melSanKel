"""An address of the owner's choice: what is refused at the question, and the move before step 1."""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'dev/tests'))
import answers  # noqa: E402
import dhcp_probe  # noqa: E402
import phase_state  # noqa: E402
import server_address as a  # noqa: E402
import setup_config  # noqa: E402
import plugins  # noqa: E402
import static_ip  # noqa: E402
from _sample_config import sample_config  # noqa: E402
from _shell_fixture import executable, fixture, terminal  # noqa: E402

OLD, NEW, WIFI, ROUTER = '192.0.2.20', '192.0.2.50', '192.0.2.21', '192.0.2.1'
SSH = f'192.0.2.9 50000 {OLD} 22'


def host(neighbours=()):
    """Commands of a server with a cable and Wi-Fi in the same network. `neighbours`: what each look at the table says."""
    looks = list(neighbours)

    def runner(command):
        nics = {'eth0': OLD, 'wlan0': WIFI}
        if command[3] == 'addr':
            chosen = [command[-1]] if 'dev' in command else list(nics)
            data = [{'addr_info': [{'local': nics[name], 'prefixlen': 24, 'scope': 'global'}]} for name in chosen]
        else:
            state = looks.pop(0) if len(looks) > 1 else (looks[0] if looks else 'FAILED')
            data = [{'state': [state]}] if state else []
        return SimpleNamespace(stdout=json.dumps(data), returncode=0)
    return lambda command: runner(command if command[2] == '-4' else [*command[:2], '-4', *command[2:]])


class Address(unittest.TestCase):
    def problem(self, value, used=False):
        return a.problem(value, OLD, 'eth0', ROUTER, host(), lambda *_: used)

    def test_what_is_refused(self):
        self.assertEqual(self.problem(NEW), '')
        self.assertEqual(self.problem(OLD, used=True), '', 'the current address is never "used"')
        self.assertEqual(self.problem(NEW, used=True), f'{NEW} is already used by another device. Enter another address.')
        self.assertEqual(self.problem(ROUTER), f'{ROUTER} is the address of your router. Enter another address.')
        self.assertEqual(self.problem('10.0.0.5'), '10.0.0.5 is not in the network of this server (192.0.2.0/24). Enter another address.')
        for value in ('192.0.2.0', '192.0.2.255'):
            self.assertIn('is reserved in every network', self.problem(value))
        for value in ('192.0.2', '192.0.2.300', 'server', '192.0.2.50/24'):
            self.assertIn('is not an IPv4 address', self.problem(value))

    def used(self, *states, address=NEW):
        return a.in_use(address, 'eth0', host(states), lambda _s: None, lambda _a: None)

    def test_who_answers(self):
        self.assertTrue(self.used('REACHABLE'))
        self.assertTrue(self.used('INCOMPLETE', 'REACHABLE'))
        self.assertFalse(self.used('INCOMPLETE', 'INCOMPLETE', 'FAILED'))
        self.assertFalse(self.used(''))
        self.assertTrue(self.used('STALE', 'DELAY', 'REACHABLE'))
        self.assertFalse(self.used('STALE', 'DELAY', 'PROBE', 'FAILED'), 'a device that is gone')
        self.assertTrue(self.used('FAILED', address=WIFI), 'the address this server has over Wi-Fi')


class Asked(unittest.TestCase):
    def setUp(self):
        answers.reset()
        self.addCleanup(answers.reset)

    def ask(self, typed, reasons=None, dhcp=True, given=()):
        screen = io.StringIO()
        network = {'host_ip': OLD, 'interface': 'eth0', 'gateway': ROUTER}
        with patch.object(a, '_checked', lambda value, *_: (reasons or {}).get(value, '')), patch('builtins.input', side_effect=typed), \
             patch.object(dhcp_probe, 'present', lambda _i: dhcp), \
             patch.object(dhcp_probe, 'gives', lambda _i, address: dhcp and address in given), contextlib.redirect_stdout(screen):
            return a.ask_address(network), screen.getvalue()

    def test_enter_keeps_and_a_refused_address_is_asked_again(self):
        self.assertEqual(self.ask([''])[0], ('', None))
        self.assertEqual(self.ask([OLD])[0], ('', None))
        value, text = self.ask([ROUTER, NEW], {ROUTER: 'This one is the router.'})
        self.assertEqual(value, (NEW, False))
        self.assertIn(f'{NEW} is free, and your router does not give it to other devices.', text)
        self.assertIn('✗ This one is the router.' if '✗' in text else 'This one is the router.', text)
        self.assertIn(f'Choose an address that your router does not give to other devices.\n  Press Enter to keep {OLD}.\n', text)

    def test_an_address_the_router_gives_out(self):
        value, text = self.ask([NEW, '1'], given=[NEW])
        self.assertEqual(value, (NEW, True))
        self.assertIn(f'  Your router can give {NEW} to another device.\n\n  [1] Use it, I will reserve it in the router\n  [2] Enter another address\n', text)
        self.assertEqual(self.ask([NEW, '2', '192.0.2.5'], given=[NEW])[0], ('192.0.2.5', False))
        self.assertEqual(self.ask([NEW, '2', ''], given=[NEW])[0], ('', None))

    def test_without_dhcp_the_router_is_not_mentioned(self):
        value, text = self.ask([''], dhcp=False)
        self.assertEqual(value, ('', False))
        self.assertNotIn('router', text)
        self.assertNotIn('router', self.ask([NEW], dhcp=False)[1])

    def test_prepared(self):
        answers.install(answers.Store({'static_ip': NEW}))
        self.assertEqual(self.ask([])[0], (NEW, False))
        answers.install(answers.Store({'static_ip': NEW}))
        with self.assertRaises(answers.AnswerError):
            self.ask([], {NEW: 'taken'})


class Move(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.config = Path(temp.name) / 'config/config.toml'

    def go(self, results=(), typed=(), *, live=OLD, ssh=SSH, reasons=(), move_to=NEW, config=None):
        config = config or sample_config()
        config['network'].update(host_ip=OLD, stable_ip='installer')
        if move_to:
            config['network']['move_to'] = move_to
        setup_config.save(self.config, config)
        results, typed, reasons, screen, self.changes = list(results), list(typed), list(reasons), io.StringIO(), []

        def change(config, new, old):
            self.changes.append((old, new))
            result = results.pop(0)
            if result:
                raise result
            a._save(config, host_ip=new)

        def answer(_prompt=''):
            if not typed:
                raise EOFError
            return typed.pop(0)
        with patch.dict(os.environ, {'MLSK_CONFIG': str(self.config), 'COLUMNS': '100', 'LC_ALL': 'C.UTF-8'}), \
             patch.object(a, '_change', change), patch.object(a, '_checked', lambda *_: reasons.pop(0) if reasons else ''), \
             patch.object(a, '_wait_for_the_timer', lambda: None), patch.object(setup_config, '_interface_ipv4', lambda _i: live), \
             patch.object(dhcp_probe, 'present', lambda _i: True), patch.object(dhcp_probe, 'gives', lambda _i, address: address.endswith('.60')), \
             patch.object(phase_state, 'keep_finished', lambda save: save()), \
             patch.object(a.pwd, 'getpwnam', lambda name: SimpleNamespace(pw_dir=f'/home/{name}')), \
             patch('builtins.input', answer), contextlib.redirect_stdout(screen), contextlib.redirect_stderr(screen):
            code = a.main(['move', '/home/operator/melSanKel', ssh])
            self.saved = network = setup_config.load()['network']
        self.assertEqual((results, typed), ([], []))
        self.config.unlink()
        return code, network['host_ip'], network.get('move_to'), screen.getvalue()

    def test_over_ssh_the_session_ends_and_the_way_back_in_is_on_the_screen(self):
        code, address, wanted, text = self.go([None], [''])
        self.assertEqual((code, address, wanted), (a.SESSION_OVER, NEW, None))
        self.assertIn(f'The server now moves to {NEW}, and this SSH session stops.\n  Connect again and continue:\n\n'
                      f'    ssh operator@{NEW}\n    cd ~/melSanKel && bash install.sh continue\n', text)
        self.assertIn(f'the server goes back to {OLD}.', text)

    def test_another_connection_goes_on(self):
        for ssh in ('', f'192.0.2.9 50000 {WIFI} 22'):
            code, address, _wanted, text = self.go([None], [''], ssh=ssh)
            self.assertEqual((code, address), (0, NEW))
            self.assertNotIn('SSH session stops', text)

    def test_nothing_to_do(self):
        self.assertEqual(self.go(move_to=None)[:2], (0, OLD))

    def test_an_address_that_is_set_already_is_only_saved(self):
        self.assertEqual(self.go(live=NEW)[:3], (0, NEW, None))
        self.assertEqual(self.changes, [])

    def test_a_failure_can_be_tried_again_changed_or_left(self):
        error = RuntimeError('The server did not answer.')
        error.reverted = True
        code, address, _wanted, text = self.go([error, None], ['', '1'])
        self.assertEqual((code, address), (a.SESSION_OVER, NEW))
        self.assertIn('The previous network settings are back.', text)
        self.assertEqual(self.go([error], ['', '3'])[:3], (0, OLD, None))
        self.assertEqual(self.go([error, None], ['', '2', '192.0.2.60', '1', ''])[:3], (a.SESSION_OVER, '192.0.2.60', None))
        self.assertIs(self.saved['reserve'], True, 'chosen after the first address failed')
        self.assertEqual(self.changes, [(OLD, NEW), (OLD, '192.0.2.60')])
        self.assertEqual(self.go([error], ['', '2', ''])[:3], (0, OLD, None))
        self.assertEqual(self.go([error], ['', '4'])[:3], (3, OLD, NEW), 'paused: the wish stays')

    def test_somebody_took_the_address_meanwhile(self):
        code, address, _wanted, text = self.go([], ['3'], reasons=['It is already used.'])
        self.assertEqual((code, address, self.changes), (0, OLD, []))
        self.assertNotIn('settings are back', text)

    def test_a_restore_keeps_no_other_address(self):
        import restore_install
        with patch.object(restore_install, 'state', lambda: {'archive': 'x'}):
            code, address, _wanted, text = self.go([RuntimeError('No answer.'), None], ['', '1'])
            self.assertEqual((code, address), (a.SESSION_OVER, NEW))
            self.assertIn('  [1] Try again\n  [2] Pause the restore\n', text)
            self.assertNotIn('Keep', text)
            self.assertEqual(self.go([RuntimeError('No answer.')], ['', '2'])[:3], (3, OLD, NEW))

    def test_no_answer_pauses(self):
        self.assertEqual(self.go([], [])[:3], (3, OLD, NEW))


class RealChange(unittest.TestCase):
    """The file, the journal and the settings, with commands that answer like a Raspberry Pi."""

    def test_the_new_address_is_in_the_file_and_step_5_finds_it(self):
        import change_journal
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            config = sample_config()
            config['network'].update(host_ip=OLD, stable_ip='installer', move_to=NEW)
            setup_config.save(base / 'config/config.toml', config)
            (base / 'bin').mkdir()
            target, state = base / 'melsankel-static.nmconnection', base / 'state'
            for name, text in {
                    'ip': f'now={OLD}; [[ ! -f "{target}" ]] || now={NEW}\n'
                          'case "$*" in *addr*) echo "[{\\"addr_info\\":[{\\"family\\":\\"inet\\",\\"scope\\":\\"global\\",\\"local\\":\\"$now\\",\\"prefixlen\\":24}]}]" ;; '
                          '*route*) echo \'[{"gateway":"192.0.2.1"}]\' ;; *) echo "[]" ;; esac',
                    'nmcli': 'echo "Wired connection 1"', 'systemd-run': 'exit 0', 'systemctl': '[[ "$1" != is-active ]]', 'ping': 'exit 0'}.items():
                (base / 'bin' / name).write_text('#!/usr/bin/env bash\n' + text + '\n')
                (base / 'bin' / name).chmod(0o755)
            screen = io.StringIO()
            with patch.dict(os.environ, {'MLSK_CONFIG': str(base / 'config/config.toml'), 'PATH': f"{base / 'bin'}:{os.environ['PATH']}"}), \
                 patch.object(change_journal, '_root'), patch.object(change_journal, 'STATE', state), \
                 patch.object(change_journal, 'JOURNAL', state / 'changes.jsonl'), patch.object(change_journal, 'SNAPSHOTS', state / 'original'), \
                 patch.object(static_ip, 'NEW_FILES', (base / 'a', target, base / 'b')), patch.object(plugins.get('network_systems', 'networkmanager'), 'NEW_FILE', target), \
                 patch.object(a, 'problem', lambda *_: ''), \
                 patch.object(static_ip, 'detect_system', lambda _i: 'networkmanager'), patch.object(phase_state, 'STATUS', base / 'none'), \
                 patch('builtins.input', lambda _p='': ''), contextlib.redirect_stdout(screen), contextlib.redirect_stderr(screen):
                self.assertEqual(a.main(['move', str(ROOT), '']), 0, screen.getvalue())
                network = setup_config.load()['network']
                self.assertEqual((network['host_ip'], 'move_to' in network), (NEW, False))
                self.assertEqual(static_ip._finished_before(NEW), target)
                self.assertEqual(static_ip.main(['apply', str(ROOT)]), 0, screen.getvalue())
            self.assertIn(f'address1={NEW}/24,{ROUTER}', target.read_text())
            self.assertIn(f'The server keeps {NEW}', screen.getvalue())


class Settings(unittest.TestCase):
    def test_only_a_static_address_can_be_another_one(self):
        config = sample_config()
        config['network'].update(move_to=NEW)
        with self.assertRaises(ValueError):
            setup_config.validate(config)
        config['network']['stable_ip'] = 'installer'
        setup_config.validate(config)
        self.assertEqual(setup_config._address_text(config['network']), f'{NEW}, set on this server')

    def test_no_dhcp_no_question(self):
        for present, answers_typed, expected in ((False, [], 'No device in your network gives out addresses (DHCP)'), (True, ['1'], 'How do you want to keep it?'),
                                                 (None, ['1'], 'How do you want to keep it?')):
            screen = io.StringIO()
            with patch.object(static_ip, 'detect_system', lambda _i: 'networkmanager'), patch.object(dhcp_probe, 'present', lambda _i: present), \
                 patch('builtins.input', side_effect=answers_typed), contextlib.redirect_stdout(screen):
                chosen = setup_config._server_address_choice(None, 'eth0', OLD)
            self.assertEqual(chosen, 'installer' if present is False else 'router')
            self.assertIn(expected, screen.getvalue())
            self.assertEqual('How do you want' in screen.getvalue(), present is not False)

    def test_a_reservation_that_does_not_work_is_noticed(self):
        """Found on the Debian VM: the router restarted the network, the server got another address and the step went on."""
        import interaction
        for now, stops in ((OLD, False), (NEW, True), ('', True)):
            screen = io.StringIO()
            with patch.object(static_ip, '_address_now', lambda _i: now), patch('builtins.input', side_effect=['1']), contextlib.redirect_stdout(screen), contextlib.redirect_stderr(screen):
                if stops:
                    with self.assertRaises(interaction.Paused):
                        static_ip._reserve(OLD, 'eth0', True)
                else:
                    static_ip._reserve(OLD, 'eth0', True)
            text = ' '.join(screen.getvalue().split())
            self.assertIn('If your SSH session stops, wait a minute, connect again and run: bash install.sh continue', text)
            self.assertEqual(f'The address of this server is now {now or "missing"}, not {OLD}.' in text, stops)

    def test_step_5_says_only_what_is_still_needed(self):
        for reserve, inside, outside in ((True, 'MAC address', 'start its DHCP range'), (None, 'start its DHCP range', 'MAC address'), (False, 'set in', 'outer')):
            screen = io.StringIO()
            with contextlib.redirect_stdout(screen), patch.object(Path, 'read_text', lambda _p: '02:00:00:00:00:01\n'):
                static_ip._show_kept(NEW, Path('/etc/x'), 'eth0', reserve)
            self.assertIn(inside, screen.getvalue())
            self.assertNotIn(outside, screen.getvalue())
            self.assertEqual('router' in screen.getvalue(), reserve is not False)

    def test_the_removal_and_the_checklist_know_the_reservation(self):
        import uninstall
        config = sample_config()
        config['network'].update(host_ip=NEW, stable_ip='installer', reserve=True)
        self.assertIn('Access to the settings of your router', setup_config.prepare_list(config))
        self.assertIn("network.get('reserve') is True", Path(uninstall.__file__).read_text())

    def test_a_virtual_machine_is_told_what_works(self):
        """Found on the Debian VM: its host uses Wi-Fi, so the router never saw the MAC address of the reservation."""
        import host_checks
        line = '      It does not work if the computer that runs this virtual machine uses Wi-Fi.\n'
        for virtual in (True, False):
            for other in (True, False):
                screen = io.StringIO()
                with patch.dict(os.environ, {'COLUMNS': '100'}), patch.object(static_ip, 'detect_system', lambda _i: 'ifupdown'), patch.object(dhcp_probe, 'present', lambda _i: True), \
                     patch.object(host_checks, 'virtual_machine', lambda: virtual), patch('builtins.input', lambda _p='': '1'), contextlib.redirect_stdout(screen):
                    self.assertEqual(setup_config._server_address_choice(None, 'eth0', OLD, other_address=other), 'router')
                self.assertEqual(line in screen.getvalue(), virtual)
                self.assertEqual('  [2] Set it on this server (recommended)\n' in screen.getvalue(), virtual)

    def test_what_a_virtual_machine_is(self):
        import host_checks
        import subprocess
        for code, expected in ((0, True), (1, False)):
            self.assertEqual(host_checks.virtual_machine(lambda *_a, **_o: subprocess.CompletedProcess([], code)), expected)

        def missing(*_a, **_o):
            raise FileNotFoundError
        self.assertFalse(host_checks.virtual_machine(missing))

    def test_a_restore_offers_no_other_address(self):
        for other, expected in ((True, 'You can keep the current address'), (False, 'in part 3')):
            screen = io.StringIO()
            with patch.object(static_ip, 'detect_system', lambda _i: 'networkmanager'), \
                 patch.object(dhcp_probe, 'present', lambda _i: True), patch('builtins.input', lambda _p='': '2'), \
                 contextlib.redirect_stdout(screen):
                setup_config._server_address_choice(None, 'eth0', OLD, other_address=other)
            self.assertIn(expected, screen.getvalue())


class Installer(unittest.TestCase):
    """continue.sh: the move is first, and its answer decides whether the installation goes on in this session."""

    def test_the_move_is_before_step_1(self):
        for code, goes_on, script in ((7, False, 'continue'), (0, True, 'continue'), (7, False, 'restore'), (0, True, 'restore')):
            with tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                env = fixture(root)
                config = setup_config.load(Path(env['MLSK_CONFIG']))
                config['network'].update(stable_ip='installer', move_to=NEW)
                setup_config.save(Path(env['MLSK_CONFIG']), config, replace=True)
                if script == 'restore':
                    (Path(env['MLSK_CONFIG']).parent / 'restore.json').write_text('{"archive": "x"}')
                with (root / 'scripts/common.sh').open('a') as out:
                    out.write(f'\ncheck_host() {{ echo "HOST CHECK" >>"{root}/trace"; exit 0; }}\n')
                executable(root, 'sudo', '[[ "$1" == -n || "$1" == -v ]] && exit 0\nexec "$@"\n')
                executable(root, 'python3', f'case "$1" in */server_address.py) echo "$2 $3 $4" >>"{root}/trace"; exit {code} ;; esac\n'
                                            f'exec "{sys.executable}" "$@"\n')
                status, output = terminal(['bash', str(ROOT / f'scripts/{script}.sh'), str(root)], {**env, 'SSH_CONNECTION': SSH}, '')
                self.assertEqual(status, 0, output)
                self.assertEqual((root / 'trace').read_text().splitlines(), [f'move {root} {SSH}'] + (['HOST CHECK'] if goes_on else []))


if __name__ == '__main__':
    unittest.main()
