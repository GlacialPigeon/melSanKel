"""`mlsk ssh`: keys, the list, the questions, and who types a command. With the real SSH server and accounts: dev/experiments/p18_ssh.sh."""
import base64
import contextlib
import io
import json
import os
import pwd
import struct
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
import acting
import ssh_access
import cli.base as base
import cli.ssh as command


def public(number, kind='ssh-ed25519', comment='laptop', body=None):
    parts = (kind.encode(), *(body or (bytes([number]) * 32,)))
    return ' '.join(filter(None, (kind, base64.b64encode(b''.join(struct.pack('>I', len(part)) + part for part in parts)).decode(), comment)))


class Keys(unittest.TestCase):
    def test_public_keys(self):
        key = ssh_access.read_key('  ' + public(1) + '\n')
        self.assertTrue(key['fingerprint'].startswith('SHA256:') and len(key['fingerprint']) == 50)
        self.assertEqual(key['comment'], 'laptop')
        ssh_access.read_key(public(1, 'ssh-rsa', body=(b'\x01\x00\x01', b'\x00' + b'\xff' * 256)))

    def test_what_is_refused(self):
        for text, wanted in (('-----BEGIN OPENSSH PRIVATE KEY-----', 'This is the private key'), ('hello', 'not a public key'), ('ssh-dss AAAA', 'not a public key'),
                             ('command="x" ' + public(1), 'not a public key'), (public(1)[:40], 'not whole'), (public(1).replace('ssh-ed25519', 'ecdsa-sha2-nistp256'), 'not whole'),
                             (public(1, 'ssh-rsa', body=(b'\x01\x00\x01', b'\x00' + b'\xff' * 128)), 'too short')):
            with self.assertRaises(ssh_access.Refused) as raised:
                ssh_access.read_key(text)
            self.assertIn(wanted, str(raised.exception))

    def test_account_names(self):
        self.assertEqual([ssh_access.account_name(name) for name in ('Žiga Čuček', 'Drago', '1 Đuro', '$(reboot)', '李')], ['ziga-cucek', 'drago', 'duro', 'reboot', ''])


class System:
    """The accounts and the SSH of a server, as far as the rules need them."""

    def __init__(self):
        self.accounts, self.keys, self.log, self.ran = {'gregor': ['sudo', 'docker'], 'pi': []}, {'gregor': [], 'pi': []}, [], []
        self.shadow = {}
        self.settings = dict(ssh_access.SETTINGS, authorizedkeysfile='.ssh/authorized_keys .ssh/authorized_keys2', port='22')

    def run(self, *command, text=None, check=True):
        self.ran.append(command)
        if command[0] == 'useradd':
            self.accounts[command[-1]], self.keys[command[-1]] = [], []
        if command[:2] == ('getent', 'shadow'):
            return f'{command[2]}:{self.shadow[command[2]]}\n' if command[2] in self.shadow else ''
        if command[0] == 'journalctl':
            return ''.join(line + '\n' for line in self.log)
        if command[0] == ssh_access.SSHD:
            return ''.join(f'{name} {value}\n' for name, value in self.settings.items())
        return ''

    def join(self, account, group):
        self.accounts[account].append(group)
        return True

    def has(self, *words):
        return any(command[:len(words)] == words for command in self.ran)


class Case(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root, self.system, self.told, self.changed = Path(folder.name), System(), [], []
        system = self.system

        def write(account, lines):
            system.keys[account] = list(lines)
        known = pwd.getpwuid(os.getuid())
        for item in (patch.object(ssh_access, 'CONFIG', self.root / '00-melsankel.conf'), patch.object(ssh_access, 'STATE', self.root / 'state/ssh.json'),
                     patch.object(ssh_access, '_run', system.run), patch.object(ssh_access, '_join', system.join), patch.object(ssh_access, '_lines', lambda account: list(system.keys[account])),
                     patch.object(ssh_access, '_write_keys', write), patch.object(ssh_access, 'exists', lambda account: account in system.accounts),
                     patch.object(ssh_access, 'others', lambda state: ['pi']), patch.object(ssh_access, 'installed', lambda: True), patch.object(ssh_access, 'effective', lambda account: dict(system.settings)),
                     patch.object(ssh_access.pwd, 'getpwnam', lambda account: SimpleNamespace(pw_uid=1000 if account != 'daemon' else 1, pw_dir=known.pw_dir, pw_shell='/usr/sbin/nologin' if account == 'drago' else '/bin/bash')),
                     patch.object(ssh_access.change_journal, 'before_file'), patch.object(ssh_access.change_journal, 'after_file'), patch.object(ssh_access.change_journal, 'rollback_file'),
                     patch.object(command.history, 'add'), patch.object(command.history, 'actor', lambda: {'name': 'gregor'}), patch.object(command.platform, 'node', lambda: 'office'),
                     patch.object(command.notifications, 'notify', lambda *what, **_: self.told.append(what)), patch.object(command.time, 'sleep'), patch.object(command.catalogue, 'HOST', '192.0.2.20'), patch.object(command.catalogue, 'USER', 'gregor'),
                     patch.object(command.acting, 'person', lambda: 'gregor'), patch.object(command.access, 'chosen', lambda config: []), patch.object(command.setup_config, 'load', dict),
                     patch.object(command.service_password, 'modules', lambda slugs: [SimpleNamespace(ID='pihole', LABEL='Pi-hole')]), patch.object(command, '_report'),
                     patch.object(command.passwords, 'change', lambda modules: self.changed.append([module.ID for module in modules]) or modules), patch.object(base, 'save_in_vaultwarden'), patch.object(base, 'apps', list),
                     patch.dict(os.environ, {'COLUMNS': '80', 'NO_COLOR': '1', 'LC_ALL': 'C.UTF-8'})):
            item.start()
            self.addCleanup(item.stop)

    def run_it(self, call, *typed, stops=False):
        screen, typed = io.StringIO(), [*typed]

        def answer(_prompt=''):
            if not typed:
                raise EOFError
            value = typed.pop(0)
            return value() if callable(value) else value
        with patch('builtins.input', answer), contextlib.redirect_stdout(screen), contextlib.redirect_stderr(screen):
            with self.assertRaises(SystemExit) if stops else contextlib.nullcontext():
                call()
        self.assertEqual(typed, [])
        return screen.getvalue()

    def sign_in(self, number=1, account='gregor'):
        self.system.log.append(f'1798800000.123456 office sshd-session[12]: Accepted publickey for {account} from 192.0.2.9 port 5 ssh2: ED25519 {ssh_access.read_key(public(number))["fingerprint"]}')

    def ready(self, *more):
        ssh_access.first_user('gregor')
        self.system.keys['gregor'] = [public(1)]
        for number, name in enumerate(more, 2):
            ssh_access.add_user(name, ssh_access.read_key(public(number)))
        ssh_access.CONFIG.write_text(ssh_access.TEXT)
        self.system.ran.clear()


class Setup(Case):
    def signs_in(self):
        """`Turn it on`, and then the sign-in in the other window."""
        self.sign_in()
        return '1'

    def test_all_of_it(self):
        text = self.run_it(command.setup, '', '-----BEGIN OPENSSH PRIVATE KEY-----', public(1), self.signs_in)
        for part in ('ssh-keygen -t ed25519', 'Press Enter when it asks for the file.', '✗ The key: This is the private key', 'Turn it on. After that only these can sign in:  gregor\n     Not any more:  pi\n     Passwords and root are off.',
                     '✓ It is on. Keep this window open', 'ssh gregor@192.0.2.20', '\n\n  ✓ gregor signed in with the key\n  ✓ SSH is safe now'):
            self.assertIn(part, text)
        self.assertEqual(ssh_access.CONFIG.read_text(), ssh_access.TEXT)
        self.assertIsNone(ssh_access.load()['trial'])
        ssh_access.change_journal.after_file.assert_called_once()
        self.assertIn('It is on already', self.run_it(command.setup))

    def test_a_key_file_with_a_name(self):
        text = self.run_it(command.setup, 'my key', 'gregor.pub', 'config', 'gregor', public(1), self.signs_in)
        self.assertIn('''  1. Choose a name for the key file, for example gregor.
     Useful when more people share this computer.
     Press Enter for the usual name, then ssh finds the key by itself.

''', text)
        for reason in ('only letters from a to z', 'without .pub', 'ssh uses this name for another file'):
            self.assertIn('✗ Name: ' + reason, text)
        self.assertIn('''
  2. On your computer, open a terminal and run:

    Windows       ssh-keygen -t ed25519 -f $env:USERPROFILE\\.ssh\\gregor
    macOS, Linux  ssh-keygen -t ed25519 -f ~/.ssh/gregor

     Enter a passphrase''', text)
        self.assertIn('''    Windows       type $env:USERPROFILE\\.ssh\\gregor.pub
    macOS, Linux  cat ~/.ssh/gregor.pub
''', text)
        self.assertIn('\n  4. Turn it on.', text)
        self.assertIn('''    Windows       ssh -i $env:USERPROFILE\\.ssh\\gregor gregor@192.0.2.20
    macOS, Linux  ssh -i ~/.ssh/gregor gregor@192.0.2.20

  Without a sign-in''', text)

    def test_a_long_command_stays_on_one_line(self):
        with patch.object(ssh_access, 'port', lambda: 22022), contextlib.redirect_stdout(io.StringIO()) as screen:
            command._show_sign_in('drago-example', 'drago-example')
        self.assertIn('ssh -i $env:USERPROFILE\\.ssh\\drago-example -p 22022 drago-example@192.0.2.20\n', screen.getvalue())

    def test_cancel_and_back(self):
        self.system.keys['gregor'] = [public(1)]
        self.assertIn('Nothing was changed', self.run_it(command.setup, '1', '2'))
        self.assertFalse(ssh_access.is_on())
        with patch.object(command.time, 'sleep', side_effect=KeyboardInterrupt):
            self.assertIn('The old settings are back, you sign in as before. Start again with:', ' '.join(self.run_it(command.setup, '1', '1', stops=True).split()))
        self.assertFalse(ssh_access.is_on() or ssh_access.load()['trial'])
        ssh_access.change_journal.rollback_file.assert_called_once()

    def test_nobody_signs_in(self):
        self.system.keys['gregor'] = [public(1)]
        with patch.object(command.time, 'sleep', lambda _: ssh_access.CONFIG.unlink()):
            self.assertIn('Nobody signed in with the key for 5 minutes.', ' '.join(self.run_it(command.setup, '1', '1', stops=True).split()))
        self.assertIsNone(ssh_access.load()['trial'])

    def test_another_setting_that_wins(self):
        self.system.keys['gregor'] = [public(1)]
        self.system.settings['permitrootlogin'] = 'yes'
        self.assertIn('wins over the safe one: permitrootlogin yes', ' '.join(self.run_it(command.setup, '1', '1', stops=True).split()))
        self.assertFalse(ssh_access.is_on())
        self.assertIsNone(ssh_access.load()['trial'])

    def test_how_somebody_signed_in(self):
        self.system.keys['gregor'] = [public(1)]
        for line, wanted in (('Accepted password for gregor from 192.0.2.9 port 5 ssh2', 'password'), ('Accepted publickey for gregor from 192.0.2.9 port 5 ssh2: ED25519 SHA256:other', None),
                             ('Accepted publickey for gregorx from 192.0.2.9 port 5 ssh2: ED25519 ' + ssh_access.read_key(public(1))['fingerprint'], None)):
            self.system.log = ['1798800000.123456 office sshd[7]: ' + line]
            self.assertEqual(ssh_access.signed_in('gregor', 0), wanted)

    def test_a_restart_during_the_trial(self):
        ssh_access.save({**ssh_access.load(), 'trial': int(time.time()) + 100})
        ssh_access.CONFIG.write_text('')
        self.assertFalse(ssh_access.overdue())
        ssh_access.save({**ssh_access.load(), 'trial': int(time.time()) - 1})
        self.assertTrue(ssh_access.overdue())
        self.assertTrue(ssh_access.go_back())
        self.assertFalse(ssh_access.is_on() or ssh_access.overdue() or ssh_access.go_back())


class Users(Case):
    def test_add(self):
        self.assertIn('Make SSH safe first', self.run_it(lambda: command.add('Drago'), stops=True))
        self.ready()
        text = self.run_it(lambda: command.add('Drago'), '1', '', public(1), public(2))
        self.assertIn('! Drago will control the whole server, also all files and passwords on it.', text)
        self.assertLess(text.index('gregor uses this key'), text.index(r'ssh-keygen -t ed25519 -f $env:USERPROFILE\.ssh\drago'))
        self.assertIn("""  Drago makes the key on their own computer:

    ssh-keygen -t ed25519

  If it asks whether to overwrite a key, answer n and use the one that is there.
  Then Drago shows the public part and sends you the whole line:

    Windows       type $env:USERPROFILE\\.ssh\\id_ed25519.pub
    macOS, Linux  cat ~/.ssh/id_ed25519.pub
""", text)
        self.assertIn('If the key has a name of its own:  ssh -i FILE drago@192.0.2.20', text)
        self.assertIn('closes the window. Then Drago signs in again.', ' '.join(text.split()))
        self.assertRegex(text, r'First password for sudo:  (\w{4}-){3}\w{4}\n')
        self.assertEqual(self.system.accounts['drago'], ['sudo', 'docker', ssh_access.GROUP])
        self.assertTrue(self.system.has('chage', '-d', '0', 'drago'))
        self.assertNotIn('First password', self.run_it(lambda: command.add('drago'), public(3)))
        self.assertEqual(self.told, [('warning', 'New SSH user on office', 'Drago, added by gregor. Controls the whole server.\nNot expected? Check it on the server: mlsk ssh')])
        self.assertEqual(len(self.system.keys['drago']), 2)
        data = ssh_access.as_data()
        self.assertEqual([(user['account'], user['type'], len(user['keys'])) for user in data['users']], [('gregor', 'admin', 1), ('drago', 'admin', 2)])
        self.assertNotIn('laptop', json.dumps(data))

    def test_add_with_a_name_for_the_key_file(self):
        self.ready()
        text = self.run_it(lambda: command.add('Nina'), '1', 'nina', public(5))
        self.assertIn('''  Choose a name for the key file, for example nina.
  Useful when more people share a computer.
''', text)
        self.assertIn('ssh-keygen -t ed25519 -f ~/.ssh/nina\n\n  If it asks', text)
        self.assertIn('''  ✓ Nina can sign in:

    Windows       ssh -i $env:USERPROFILE\\.ssh\\nina nina@192.0.2.20
    macOS, Linux  ssh -i ~/.ssh/nina nina@192.0.2.20

  First password''', text)
        self.assertNotIn('has a name of its own', text)

    def test_an_account_of_the_system(self):
        self.ready()
        self.system.accounts['daemon'] = []
        with self.assertRaises(ssh_access.Refused):
            ssh_access.add_user('Daemon', ssh_access.read_key(public(2)))

    def test_remove(self):
        self.ready()
        self.assertIn('You cannot remove yourself', self.run_it(lambda: command.remove('gregor'), stops=True))
        self.ready('Drago')
        before = ssh_access.find(ssh_access.load(), 'Drago')['id']
        self.assertIn('Nothing was changed', self.run_it(lambda: command.remove('Drago'), '2'))
        text = self.run_it(lambda: command.remove('Drago'), '1', '2')
        self.assertIn('New passwords for Pi-hole?', text)
        self.assertIn('mlsk password change pihole', text)
        self.assertEqual(self.system.keys['drago'], [])
        for wanted in (('usermod', '--lock'), ('usermod', '--expiredate', '1'), ('gpasswd', '-d', 'drago', 'sudo'), ('loginctl', 'terminate-user', 'drago'), ('systemctl', 'reset-failed', 'user@1000.service')):
            self.assertTrue(self.system.has(*wanted), wanted)
        self.assertFalse(self.system.has('pkill'), 'nothing was left that has to be stopped hard')
        self.assertEqual([user['name'] for user in ssh_access.load()['users']], ['gregor'])
        user, password = ssh_access.add_user('Drago', ssh_access.read_key(public(5)))
        self.assertTrue(password and user['id'] == before)

    def test_an_account_that_an_earlier_installation_closed(self):
        """Finding 124: the list is gone after a removal, the closed account is still there."""
        self.ready()
        self.system.accounts['drago'], self.system.keys['drago'] = [], []
        self.system.shadow['drago'] = '!$y$x:20454:0:99999:7::1:'
        text = self.run_it(lambda: command.add('Drago'), '1', '', public(2))
        self.assertIn('First password for sudo:', text)
        self.assertTrue(self.system.has('usermod', '--expiredate', '', '--shell', '/bin/bash', 'drago') and self.system.has('chage', '-d', '0', 'drago'))
        self.assertTrue(ssh_access.find(ssh_access.load(), 'Drago')['made'])
        # An account that somebody else made and uses keeps its password.
        self.system.accounts['pia'], self.system.keys['pia'] = [], []
        self.system.shadow['pia'] = '$y$x:20454:0:99999:7:::'
        self.assertIn('The account was here already, so it keeps its password for sudo.', ' '.join(self.run_it(lambda: command.add('Pia'), '1', '', public(3)).split()))
        self.assertFalse(self.system.has('usermod', '--expiredate', '', '--shell', '/bin/bash', 'pia'))

    def test_passwords_that_the_person_changes_later(self):
        """Finding 130: no sign-in to Vaultwarden, and nothing was changed."""
        self.ready('Drago')
        with patch.object(command.passwords, 'change_and_save', lambda modules: None):
            self.assertIn('Do it soon, and only with these commands', ' '.join(self.run_it(lambda: command.remove('Drago'), '1', '1').split()))

    def test_only_one_key(self):
        self.ready('Drago')
        ssh_access.add_key('drago', ssh_access.read_key(public(7, comment='old laptop')))
        self.assertIn('[3] Only the key old laptop', self.run_it(lambda: command.remove('Drago'), '3'))
        self.assertEqual(self.system.keys['drago'], [public(2)])
        self.assertEqual(len(ssh_access.load()['users']), 2)

    def test_the_account_of_the_installation(self):
        self.ready('Drago')
        with patch.object(command.acting, 'person', lambda: 'drago'):
            self.assertIn('melSanKel itself goes on working with this account', self.run_it(lambda: command.remove('gregor'), '1', '1'))
            self.assertEqual(self.changed, [['pihole']])
            self.assertIn('You cannot remove yourself', self.run_it(lambda: command.remove('Drago'), stops=True))
        self.assertTrue(self.system.has('usermod', '--lock', 'gregor'))
        self.assertFalse(self.system.has('usermod', '--expiredate') or self.system.has('gpasswd', '-d', 'gregor', 'docker'))

    def test_the_overview_and_the_removal(self):
        self.assertIn('Everybody with a password of this server can sign in', self.run_it(command.show))
        self.ready('Drago Example')
        self.sign_in()
        self.system.log.append('1798790000.000001 office sshd[7]: Accepted password for gregor from 192.0.2.9 port 5 ssh2')
        when = command.format_time(1798800000)
        self.assertIn(f'  gregor                        1 key  last sign-in {when}\n  Drago Example  drago-example  1 key  no sign-in seen\n', self.run_it(command.show))
        self.system.log.clear()  # the log of the system is gone, the time stays
        self.assertIn(f'last sign-in {when}', self.run_it(command.show))
        self.assertEqual([user['last_sign_in'] for user in ssh_access.as_data()['users']], ['2027-01-01T10:40:00Z', None])
        self.assertEqual(ssh_access.staying(), ['drago-example'])
        ssh_access.undo()
        self.assertFalse(self.system.has('groupdel'), 'the file is still there and needs the group')
        ssh_access.CONFIG.unlink()
        ssh_access.undo()
        self.assertTrue(self.system.has('groupdel', ssh_access.GROUP) and list(ssh_access.STATE.parent.iterdir()) == [])


class Acting(unittest.TestCase):
    """Another administrator has no settings of melSanKel in the own home folder."""

    def ask(self, arguments, uid, **env):
        owner = SimpleNamespace(pw_name='gregor', pw_uid=1000, pw_gid=1000)
        with patch.object(acting.pwd, 'getpwuid', lambda number: owner if number == 1000 else SimpleNamespace(pw_name='drago', pw_uid=number)), patch.object(acting.os, 'getuid', lambda: uid), \
                patch.object(acting.Path, 'stat', lambda path: SimpleNamespace(st_uid=1000)), patch.dict(os.environ, env, clear=True):
            return acting.command(Path('/opt/stacks/_lab/labctl.py'), arguments, uid=uid), dict(os.environ)

    def test_who_runs_what(self):
        self.assertIsNone(self.ask(['status'], 1000)[0])
        self.assertEqual(self.ask(['status', '--json'], 1001)[0][:7], ['sudo', '-H', '-u', 'gregor', '--', 'env', 'MLSK_PERSON=drago'])
        for quiet in ([], ['help'], ['internal', 'complete', '--', 'st']):
            self.assertIsNone(self.ask(quiet, 1001)[0])
        self.assertEqual(self.ask(['ssh', 'setup'], 1001)[0][:2], ['sudo', '--'])
        self.assertIsNone(self.ask(['ssh', 'setup'], 1000)[0], 'the command is read first')
        self.assertIsNone(self.ask(['ssh', 'help'], 1001)[0])
        for arguments, uid, wanted in ((['ssh', 'setup'], 1000, 1), (['ssh'], 0, 0), (['status'], 1000, 0)):
            with patch.object(acting.os, 'geteuid', lambda: uid), patch.object(acting.os, 'execvp') as go:
                acting.as_root(arguments)
            self.assertEqual(go.call_count, wanted, arguments)

    def test_with_sudo(self):
        other, env = self.ask(['backup', 'now'], 0, SUDO_USER='drago', SUDO_UID='1001')
        self.assertIsNone(other)
        self.assertEqual((env['MLSK_PERSON'], env['SUDO_USER'], env['SUDO_UID']), ('drago', 'gregor', '1000'))
        self.assertNotIn('MLSK_PERSON', self.ask(['backup', 'now'], 0, SUDO_USER='gregor')[1])
        self.assertNotIn('MLSK_PERSON', self.ask(['internal', 'watch-run'], 0)[1], 'a timer')


if __name__ == '__main__':
    unittest.main()
