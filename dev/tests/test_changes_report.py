#!/usr/bin/env python3
"""A6: the text file with everything that melSanKel changed on the server (src/changes_report.py). Offline."""
import contextlib
import datetime
import io
import json
import os
import re
import stat
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'dev/tests')]
import change_journal as journal
import changes_report as report
import cli.base as base
import cli.changes as command
import plugins
from _sample_config import sample_config

NOW = datetime.datetime(2026, 12, 28, 10, 42).timestamp()
NAMES = {'wud': "What's Up Docker", 'beszel': 'Beszel', 'pihole': 'Pi-hole', 'nginx-proxy-manager': 'Nginx Proxy Manager', 'urbackup': 'UrBackup'}


def container(slug, *ports, docker=False, host_network=False):
    return {'slug': slug, 'ports': set(ports), 'docker': docker, 'host_network': host_network}


FOUND = [container('wud', docker=True), container('beszel'), container('beszel', docker=True, host_network=True), container('pihole', 53),
         container('nginx-proxy-manager', 80, 443), container('urbackup', 55415), container('vaultwarden')]


class Report(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.units, self.snapshots = self.folder / 'units', self.folder / 'snapshots'
        self.units.mkdir()
        self.snapshots.mkdir()
        self.config = sample_config()
        self.config['system']['username'], self.config['access'] = 'mia', {'outside': 'none'}
        for patched in (patch.object(report, 'UNITS', self.units), patch.object(journal, 'SNAPSHOTS', self.snapshots)):
            patched.start()
            self.addCleanup(patched.stop)

    def changed(self, name, after, before=None, why='this server finds its own services', shown=True):
        """A file that was changed: (events, its path)."""
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(after)
        event = {'kind': 'file_before', 'path': str(path), 'existed': before is not None}
        if before is not None:
            (self.snapshots / name.replace('/', '-')).write_text(before)
            event.update(snapshot=name.replace('/', '-'), sha256=journal._digest(before.encode()))
        for patched in (patch.dict(report.WHY, {str(path): why}), patch.object(report, 'SHOWN', (*report.SHOWN, str(path)) if shown else report.SHOWN)):
            patched.start()
            self.addCleanup(patched.stop)
        return [event, {'kind': 'file_after', 'path': str(path), 'sha256': journal._digest(after.encode())}], path

    def text(self, events, found=FOUND, schedule='every day at 03:00'):
        return report.text(self.config, events, found, 'Debian GNU/Linux 13 (trixie)', schedule, NAMES, '/home/mia', NOW)

    def test_where_the_backups_are(self):
        found = report.text(self.config, [], [], 'Debian', '', {}, '/home/mia', NOW, '/mnt/backup/office_3f9a1c07')
        self.assertRegex(found, r'\n  /mnt/backup/office_3f9a1c07  +the backups, they stay after the uninstall\n')
        self.assertNotIn('the backups', self.text([]))

    def test_the_whole_report(self):
        hosts, path = self.changed('hosts', '127.0.0.1 localhost\n\n10.0.2.15 vault.office.home.arpa\n', '127.0.0.1 localhost\n')
        for unit in ('melsankel-watch.timer', 'melsankel-backup.timer'):
            (self.units / unit).write_text('')
        packages = [{'kind': 'package_change', 'package': name, 'previously_installed': here, 'status': status}
                    for name, here in (('curl', True), ('restic', False), ('docker-ce', False)) for status in ('planned', 'applied')]
        events = [*packages, {'kind': 'package_change', 'package': 'nodejs', 'previously_installed': False, 'status': 'planned'},
                  {'kind': 'apt_changes', 'added': ['docker-ce', 'pigz'], 'newly_manual': []}, {'kind': 'bitwarden_cli', 'status': 'applied'},
                  {'kind': 'file_after', 'path': '/etc/apt/sources.list.d/docker.sources', 'sha256': 'x'},
                  {'kind': 'group_change', 'user': 'mia', 'group': 'docker', 'previously_member': False, 'status': 'applied'}, *hosts]
        with patch.dict(report.WHY, {str(self.units / unit): 'a reason' for unit in ('melsankel-watch.timer', 'melsankel-backup.timer')}):
            text = self.text(events)
        self.assertEqual(text, f'''WHAT MELSANKEL CHANGED ON THIS SERVER
2026-12-28 10:42, Debian GNU/Linux 13 (trixie)
All of it is taken back by: bash install.sh uninstall

IMPORTANT FOR SECURITY

  The user mia is now in the group docker
    Why   mlsk has to control the services
    Risk  This account can do everything on this server, as with sudo

  Two services can control Docker
    What's Up Docker  to install updates
    Beszel            to show how much every container uses
    Risk  Who breaks into one of them can control this server

  Open ports in your network
    53       Pi-hole              names for your network
    80, 443  Nginx Proxy Manager  the addresses of all services
    55415    UrBackup             backups of the computers
    Risk  Docker opens them past the firewall ufw

  Not changed: SSH, sudo rules, firewall rules

PROGRAMS
  New           restic, docker-ce, @bitwarden/cli
  With them     pigz
  From          download.docker.com, npm
  Already here  curl

FILES
  changed  {path}
           Why  this server finds its own services
           +    10.0.2.15 vault.office.home.arpa
  new      {self.units}/melsankel-backup.timer
           Why  a reason
  new      {self.units}/melsankel-watch.timer
           Why  a reason

FOLDERS
  {self.config['paths']['stacks_dir']}                  the services and their data
  /home/mia/.config/melsankel  your settings
  /var/lib/melsankel           what was changed, for the uninstall

TASKS THAT RUN BY THEMSELVES
  every 5 minutes     checks of the server
  every day at 03:00  backup
''')
        self.assertTrue(all(len(line) <= 80 for line in text.splitlines() if str(self.folder) not in line))

    def test_only_what_is_so(self):
        text = self.text([{'kind': 'group_change', 'user': 'mia', 'group': 'docker', 'previously_member': True, 'status': 'applied'}], [container('vaultwarden')], '')
        for word in ('group docker', 'control Docker', 'Open ports', 'internet', 'Tailscale', 'New ', 'TASKS'):
            self.assertNotIn(word, text)

    def test_from_outside(self):
        for way in plugins.load('access_ways'):
            self.config['access'] = {'outside': way.ID}
            text = self.text([])
            for part in way.SECURITY:
                self.assertIn(part, ' '.join(text.split()), way.ID)
                self.assertFalse(part.endswith('.'))

    def test_an_own_application(self):
        text = self.text([], [container('blog', 8088, docker=True), container('radio', host_network=True)])
        self.assertIn('  One service can control Docker\n    blog  your own application\n    Risk  Who breaks into it can control this server', text)
        self.assertIn('    8088  blog  your own application', text)
        self.assertIn('  radio uses the network of this server directly', text)

    def test_a_file_that_somebody_changed_or_that_is_gone(self):
        events, path = self.changed('hosts', 'ours\n', '')
        path.write_text('ours\nsecret of somebody else\n')
        text = self.text(events)
        self.assertIn('It was changed again later, not by melSanKel', text)
        self.assertNotIn('secret of somebody else', text)
        path.write_text('')
        self.assertNotIn(str(path), self.text(events), 'as it was before')
        path.unlink()
        self.assertNotIn(str(path), self.text(events))

    def test_a_network_file_is_never_shown(self):
        self.assertFalse([path for path in report.SHOWN if path.startswith(report.NETWORK)])
        events, path = self.changed('90-melsankel-static.yaml', 'password: "wifi of the office"\n', 'network: {}\n', shown=False)
        text = self.text(events)
        self.assertIn(str(path), text)
        self.assertNotIn('wifi', text)

    def test_the_boot_line_and_a_long_file(self):
        events, path = self.changed('hosts', ''.join(f'10.0.2.15 app{number}.example.com\n' for number in range(30)), '')
        text = self.text([*events, *({'kind': 'kernel_options', 'path': '/boot/firmware/cmdline.txt', 'added': ['cgroup_enable=memory', 'cgroup_memory=1'], 'status': status}
                                     for status in ('planned', 'applied'))])
        self.assertIn('  changed  /boot/firmware/cmdline.txt\n           Why  Docker can count the memory of the containers\n           +    cgroup_enable=memory cgroup_memory=1', text)
        self.assertIn('           and 10 more lines', text)

    def test_what_docker_says(self):
        labels = lambda slug, root='/opt/stacks': {'Labels': {'com.docker.compose.project.working_dir': f'{root}/{slug}'}}
        inspected = [
            {'Config': labels('pihole'), 'HostConfig': {'PortBindings': {'53/udp': [{'HostIp': '10.0.2.15', 'HostPort': '53'}], '53/tcp': [{'HostIp': '10.0.2.15', 'HostPort': '53'}]}}, 'Mounts': []},
            {'Config': labels('urbackup'), 'HostConfig': {'PortBindings': {'55414/tcp': [{'HostIp': '127.0.0.1', 'HostPort': '18014'}], '55415/tcp': [{'HostIp': '', 'HostPort': '55415'}]}}, 'Mounts': None},
            {'Config': labels('wud'), 'HostConfig': {'PortBindings': None, 'NetworkMode': 'mlsk_lab'}, 'Mounts': [{'Source': '/var/run/docker.sock'}]},
            {'Config': labels('other', '/srv'), 'HostConfig': {'PortBindings': {'1/tcp': [{'HostIp': '', 'HostPort': '1'}]}}, 'Mounts': []},
            {'Config': {'Labels': None}, 'HostConfig': {}, 'Mounts': []}]
        run = lambda args, **_: types.SimpleNamespace(stdout='a b c d e' if args[1] == 'ps' else json.dumps(inspected))
        self.assertEqual(report.containers('/opt/stacks', run), [container('pihole', 53), container('urbackup', 55415), container('wud', docker=True)])
        self.assertEqual(report.containers('/opt/stacks', lambda *_, **__: types.SimpleNamespace(stdout='')), [])
        def silent(*_, **__):
            raise OSError('no docker')
        self.assertEqual(report.containers('/opt/stacks', silent), [])


class Complete(unittest.TestCase):
    """What the code does and what the report says stay together."""

    def test_every_recorded_file_has_a_reason(self):
        import backup_timer
        import cli.telegram as telegram
        recorded = {str(path) for path in (backup_timer.SERVICE, backup_timer.TIMER, telegram.UNIT_TELEGRAM)}
        for file in (ROOT / 'scripts').glob('*.sh'):
            text = file.read_text(encoding='utf-8')
            values = dict(re.findall(r'^\s*(?:local )?(\w+)="?(/(?:etc|usr|boot)[^\s"]*)', text, re.M))
            for path in re.findall(r'journal file-before "?([^\s";]+)', text):
                path = re.sub(r'^\$(\w+)$', lambda match: values.get(match.group(1), '/etc/apt/sources.list.d/docker.sources' if match.group(1) == 'docker_source' else path), path)
                if path == '$file':
                    path = values.get('CONTAINER_NETWORK_FILE', path)
                recorded |= {path.replace('$file', kind) for kind in ('service', 'timer')} if '$file' in path else {path}
        self.assertGreater(len(recorded), 15)
        self.assertEqual({path for path in recorded if path not in report.WHY}, set())
        storage = (ROOT / 'src/configure_storage.py').read_text(encoding='utf-8')
        for path in ('/etc/docker/daemon.json', '/etc/containerd/config.toml'):
            self.assertIn(path, storage)
            self.assertIn(path, report.WHY)

    def test_every_file_of_a_network_system_is_known_as_such(self):
        for system in plugins.load('network_systems'):
            for name in ('NEW_FILE', 'INTERFACES', 'RESOLV_CONF'):
                if hasattr(system, name):
                    self.assertEqual(report.why(str(getattr(system, name))), report.NETWORK_WHY, system.ID)

    def test_the_other_places_in_the_code(self):
        import prepare_storage
        import raspberry_pi
        for path in (prepare_storage.FSTAB_PATH, raspberry_pi.CMDLINE):
            self.assertIn(str(path), report.WHY)

    def test_ssh_when_it_was_made_safe(self):
        with patch.object(report.ssh_access, 'is_on', lambda: True), patch.object(report.ssh_access, 'staying', lambda: ['drago']):
            text = '\n'.join(report.security({}, [], [], {}))
        self.assertIn('SSH accepts only keys', text)
        self.assertIn('uninstall: drago', text)
        self.assertIn('Not changed: sudo rules, firewall rules', text)

    def test_what_the_telegram_bot_may_do(self):
        for values, wanted in (({'enabled': True, 'actions': True, 'danger': True}, 'update services and reboot the server'), ({'enabled': True, 'actions': True, 'danger': False}, 'restart and update services\n'),
                               ({'enabled': True, 'actions': False, 'danger': True}, None), ({'enabled': False, 'actions': True, 'danger': True}, None)):
            with patch.object(report.telegram_bot, 'settings', lambda _root: values):
                text = '\n'.join(report.security({}, [], [], {}))
            self.assertEqual('The Telegram bot can' in text, bool(wanted))
            self.assertIn(wanted or '', text)

    def test_ssh_sudo_and_the_firewall_are_really_not_changed(self):
        touched = re.compile(r'sshd_config|/etc/ssh/|sudoers|\bufw (?:allow|deny|enable|disable)|\biptables -|\bnft (?:add|insert)|firewall-cmd --')
        for file in (*(ROOT / 'scripts').glob('*.sh'), *(ROOT / 'src').rglob('*.py')):
            found = [line for line in file.read_text(encoding='utf-8').splitlines() if touched.search(line)]
            if file.name == 'host_checks.py':  # the command that it tells the person
                found = [line for line in found if 'sudo ufw allow 53' not in line]
            if file.name not in ('snapshot.py', 'ssh_access.py'):  # one only looks, the other is `mlsk ssh`, which the report tells about
                self.assertEqual(found, [], file.name)

    def test_every_service_with_an_open_port_or_docker_says_why(self):
        for module in plugins.load('services'):
            source = Path(module.__file__).read_text(encoding='utf-8')
            if 'docker.sock:' in source:
                self.assertRegex(module.DOCKER_ACCESS, r'^to [a-z].*[^.]$')
            else:
                self.assertFalse(hasattr(module, 'DOCKER_ACCESS'), module.ID)
            if re.search(r'\{c\.HOST\}:|\$\{HOST_IP\}:|SMTP_PUBLISH', source):
                self.assertTrue(module.PORTS and not module.PORTS.endswith('.'), module.ID)


class File(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.config = sample_config()
        self.config['paths']['stacks_dir'] = str(self.home / 'stacks')
        (self.home / 'stacks/_lab').mkdir(parents=True)
        account = types.SimpleNamespace(pw_dir=str(self.home), pw_uid=os.getuid(), pw_gid=os.getgid(), pw_name='mia')
        for patched in (patch.object(report.pwd, 'getpwnam', return_value=account), patch.object(journal, '_events', return_value=[]), patch.object(report, 'containers', return_value=[]),
                        patch.object(report, 'UNITS', self.home / 'none')):
            patched.start()
            self.addCleanup(patched.stop)
        self.path = self.home / report.NAME

    def test_the_folder_of_the_backups_comes_from_the_settings(self):
        saved = {'schedule': {'every': 'day', 'time': '03:00'}, 'local': {'path': '/mnt/backup/office_3f9a1c07'}, 'remotes': []}
        for local, there in ((saved['local'], True), (None, False)):
            with patch.object(report.backup_settings, 'load', return_value={**saved, 'local': local}):
                self.assertEqual('/mnt/backup/office_3f9a1c07' in report.write(self.config).read_text(), there)

    def test_only_the_owner_reads_it(self):
        elsewhere = self.home / 'elsewhere'
        elsewhere.write_text('mine')
        self.path.symlink_to(elsewhere)
        self.assertEqual(report.write(self.config), self.path)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertFalse(self.path.is_symlink())
        self.assertEqual(elsewhere.read_text(), 'mine')
        self.assertTrue(self.path.read_text().startswith('WHAT MELSANKEL CHANGED ON THIS SERVER\n'))
        self.assertEqual([path.name for path in self.home.glob('.melSanKel*')], [])

    def test_it_is_kept_up_to_date_while_the_person_keeps_it(self):
        report.refresh(self.config)
        self.assertFalse(self.path.exists(), 'who deleted it does not get it again')
        self.path.write_text('old')
        report.refresh(self.config)
        self.assertEqual(self.path.read_text(), 'old')
        os.utime(self.path, (time.time() - 90000,) * 2)
        report.refresh(self.config)
        self.assertNotEqual(self.path.read_text(), 'old')

    def test_it_goes_with_the_uninstall(self):
        self.assertIsNone(report.remove(self.config))
        self.path.write_text('x')
        self.assertEqual(report.remove(self.config), self.path)
        self.assertFalse(self.path.exists())
        self.assertIsNone(report.remove({}))

    def test_the_command(self):
        out = io.StringIO()
        with patch.object(base, 'require_root'), patch.object(base, 'load_setup', return_value=self.config), patch.dict(os.environ, {'COLUMNS': '200', 'LC_ALL': 'C.UTF-8'}), contextlib.redirect_stdout(out):
            command._run_changes(None)
            self.path.unlink()
            self.path.mkdir()
            command._run_changes_write(None)
        self.assertIn(f'Everything that melSanKel changed on this server is in {self.path}\n  Read it with:\n\n    cat ~/{report.NAME}\n', out.getvalue())
        self.assertIn('is a folder, so the report cannot be written', out.getvalue())

    def test_the_installation_writes_it_before_the_summary(self):
        text = (ROOT / 'scripts/continue.sh').read_text()
        self.assertLess(text.index('internal changes-write'), text.index('final_summary.py'))


if __name__ == '__main__':
    unittest.main()
