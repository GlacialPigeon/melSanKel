#!/usr/bin/env python3
"""`bash install.sh restore`: what is checked before anything changes, the settings that come from the backup, and the order of the work."""
import contextlib
import hashlib
import io
import ipaddress
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'dev/tests')]
import install_status
import restore_install as r
import setup_config
from _sample_config import sample_config
from _shell_fixture import executable, fixture, terminal

NAME = 'melsankel-20261224T160701Z-full.tar.gz.age'


def archive(folder, name=NAME):
    path = Path(folder) / name
    path.write_bytes(b'encrypted')
    Path(str(path) + '.sha256').write_text(hashlib.sha256(b'encrypted').hexdigest() + '  ' + name + '\n')
    return path


def device(**network):
    config = sample_config()
    return {'system': dict(config['system'], hostname='new-name'), 'support': {}, 'network': {
        'interface': 'eth0', 'host_ip': config['network']['host_ip'], 'gateway': config['network']['gateway'], **network}}


def backup(**changes):
    config = sample_config()
    config['network']['interface'] = 'wlan0'
    config['notifications'] = {'channel': 'both'}
    config.setdefault('images', {'mode': 'latest'})
    system = config['system']
    host = {'os_id': system['os_id'], 'os_version': '13', 'domain': config['domain']['name'], 'username': system['username'],
            'uid': str(system['uid']), 'lan_ip': config['network']['host_ip'], 'architecture': 'aarch64', **changes}
    return {'host': host, 'apps': ['pihole', 'blog'], 'config': config}


class Source(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name).resolve()

    def test_a_file_or_the_choice_in_a_folder(self):
        old = archive(self.folder, 'melsankel-20261101T030000Z-full.tar.gz.age')
        new = archive(self.folder)
        self.assertEqual(r.from_path(str(old)), old)
        asked, screen = [], io.StringIO()
        with patch.object(r, 'choice', lambda numbers: asked.append(list(numbers)) or '2'), contextlib.redirect_stdout(screen):
            self.assertEqual(r.from_path(str(self.folder)), old)
            self.assertEqual(asked, [['1', '2']])
            self.assertIn('The files of large services, such as Nextcloud, are not counted here.', ' '.join(screen.getvalue().split()))
            self.assertIn('[1] 2026-12-24', screen.getvalue(), 'the newest one is the first')
            old.unlink()
            self.assertEqual(r.from_path(str(self.folder)), new)
        self.assertEqual(len(asked), 1, 'a single one is not asked')
        self.assertRegex(screen.getvalue(), r'  Backup: 2026-12-24 \d\d:\d\d\n')

    def test_the_folders_below_are_searched_too(self):
        one, two = self.folder / 'debian_1', self.folder / 'office_2'
        for place in (one, one / 'restic', two):
            place.mkdir()
        archive(one / 'restic')
        found, screen = archive(one), io.StringIO()
        with patch.object(r, 'choice', lambda _: '1'), contextlib.redirect_stdout(screen):
            self.assertEqual(r.from_path(str(self.folder)), found)
            self.assertNotIn('debian_1', screen.getvalue())
            archive(two, NAME.replace('24T', '23T'))
            self.assertEqual(r.from_path(str(self.folder)), found)
        self.assertIn('debian_1', screen.getvalue())
        self.assertIn('office_2', screen.getvalue())

    def test_what_is_refused_says_why(self):
        path = archive(self.folder)
        renamed = self.folder / 'my-backup.age'
        renamed.write_bytes(b'x')
        for text, message in ((str(self.folder / 'none.age'), 'does not exist'), (str(renamed), 'must not be changed')):
            with self.assertRaisesRegex(ValueError, message):
                r.from_path(text)
        path.write_bytes(b'damaged')
        with self.assertRaisesRegex(ValueError, 'checksum'):
            r.from_path(str(path))
        with self.assertRaisesRegex(ValueError, 'checksum'), contextlib.redirect_stdout(io.StringIO()):
            r.from_path(str(self.folder))
        Path(str(path) + '.sha256').unlink()
        with self.assertRaisesRegex(ValueError, 'no complete backup'):
            r.from_path(str(self.folder))

    def test_only_complete_backups_of_a_share_are_listed(self):
        def entry(path, size=4 * 1024 ** 2):
            return {'Path': path, 'Name': path.rsplit('/', 1)[-1], 'Size': size}
        old = 'melSanKel_backups/a_1/melsankel-20261101T030000Z-full.tar.gz.age'
        found = r.listing([entry(old), entry(old + '.sha256'), entry(NAME), entry(NAME + '.sha256'), entry('x/' + NAME.replace('24T', '25T')), entry('RESTORE.txt')])
        self.assertEqual([item['Path'] for item in found], [NAME, old])
        self.assertIn('4 MiB', r.label(found[1]))
        self.assertIn('melSanKel_backups/a_1', r.label(found[1]))

    def test_from_a_share_with_the_real_rclone_calls(self):
        share = self.folder / 'share/backup/melSanKel_backups/server_1'
        share.mkdir(parents=True)
        archive(share)
        calls = []

        def run(args, **options):
            calls.append((args, options.get('input')))
            command, rest = (args[1], args[2:]) if args[1] == 'obscure' else (args[3], args[4:])
            place = lambda text: self.folder / 'share' / text.split(':', 1)[1]
            if command == 'obscure':
                out = 'HIDDEN\n'
            elif command == 'lsjson':
                self.assertEqual(os.stat(args[2]).st_mode & 0o777, 0o600)
                self.assertIn('pass = HIDDEN', Path(args[2]).read_text())
                base = place(rest[rest.index('restic/**') + 1])
                out = json.dumps([{'Path': str(p.relative_to(base)), 'Name': p.name, 'Size': p.stat().st_size} for p in base.rglob('*') if p.is_file()])
            else:
                shutil.copy(place(rest[0]), rest[1])
                out = ''
            return types.SimpleNamespace(returncode=0, stdout=out)
        import plugins
        samba = plugins.get('backup_targets', 'samba')
        typed, last = iter(('//192.0.2.9/backup', 'OFFICE\\me', 'secret')), {}
        screen = io.StringIO()
        with patch.object(samba, 'ask', lambda *_, **__: next(typed)), patch.object(r, 'choice', lambda _: '1'), \
                patch.object(r.subprocess, 'run', run), contextlib.redirect_stdout(screen):
            path = r.from_target(samba, self.folder, last)
        self.assertIn('  Backup: 2026-12-24', screen.getvalue())
        self.assertEqual(path, self.folder / 'melSanKel_restore' / NAME)
        self.assertEqual(last, {'share': '//192.0.2.9/backup', 'user': 'OFFICE\\me'}, 'offered again after a mistake, the password is not')
        self.assertFalse(any('secret' in ' '.join(args) for args, _ in calls), 'the password is never on a command line')
        self.assertFalse(Path(calls[1][0][2]).exists(), 'the login is not kept')


class Settings(unittest.TestCase):
    def test_from_the_backup_with_the_card_of_this_device(self):
        config = r.settings(backup(), device())
        self.assertEqual(config['network']['interface'], 'eth0')
        self.assertEqual(config['system']['hostname'], 'new-name')
        self.assertEqual(config['notifications'], {'channel': 'both'})
        self.assertEqual(config['domain'], backup()['config']['domain'])
        config['network']['stable_ip'] = 'installer'
        setup_config.validate(config)

    def test_what_must_match_and_what_need_not(self):
        self.assertEqual(r.compare(backup(os_version='12', architecture='x86_64'), device()), [])
        for change, word in (({'username': 'other'}, 'Sign in as other'), ({'uid': '1007'}, 'user id 1007'),
                             ({'os_id': 'ubuntu'}, 'Install Ubuntu')):
            facts = backup(**change)
            lines = r.compare(facts, device())
            self.assertEqual(len(lines), 1, change)
            self.assertIn(word, ' '.join(r.advice(lines, facts)))

    def test_a_separate_disk_and_another_format_are_refused(self):
        facts = backup()
        facts['config']['storage'] = {'mountpoint': '/mnt/data'}
        with self.assertRaisesRegex(RuntimeError, 'mlsk backup restore FILE'):
            r.settings(facts, device())
        facts = backup()
        facts['config']['meta'] = {'format_version': 1}
        with self.assertRaisesRegex(RuntimeError, 'another version'):
            r.settings(facts, device())


class Prepare(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.target, self.roots, self.word, self.facts = self.home / 'config/config.toml', [], 'RESTORE', backup()
        self.code = 0

        def root(*args, **_):
            self.roots.append(args[0])
            return types.SimpleNamespace(returncode=self.code if args[0] == 'unpack' else 0, stdout=json.dumps(self.facts))
        items = [patch.object(setup_config, 'config_path', lambda: self.target), patch.object(setup_config, 'detect', device),
                 patch.object(r.os, 'geteuid', lambda: 1000), patch.object(r.sys.stdin, 'isatty', lambda: True, create=True),
                 patch.object(r, '_root', root), patch.object(r, 'ask', lambda *_, **__: self.word),
                 patch.object(setup_config, '_server_address_choice', lambda *_, **_options: 'installer')]
        items += [patch.object(setup_config, name, lambda *_: None) for name in ('_require_supported_system', '_require_clean_host', '_memory_and_disk_notes', 'ensure_tools')]
        for item in items:
            item.start()
            self.addCleanup(item.stop)
        self.archive = archive(self.home)

    def prepare(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = r.prepare(str(self.archive))
        return code, out.getvalue()

    def test_confirmed(self):
        code, text = self.prepare()
        self.assertEqual((code, self.roots), (0, ['unpack', 'facts']))
        self.assertEqual(setup_config.load(self.target)['network']['interface'], 'eth0')
        self.assertEqual(r.state()['archive'], NAME)
        self.assertEqual(r.main(['active']), 0)
        self.assertEqual(self.prepare()[0], 0, 'a second start goes on')
        self.assertEqual(self.roots, ['unpack', 'facts'])

    def test_nothing_is_left_when_it_stops(self):
        for change in ({'word': 'no'}, {'facts': backup(uid='1007')}, {'code': 1}):
            with self.subTest(change=list(change)):
                self.word, self.facts, self.code, self.roots = 'RESTORE', backup(), 0, []
                vars(self).update(change)
                with self.assertRaisesRegex(RuntimeError, '[Nn]othing was changed'):
                    self.prepare()
                self.assertFalse(self.target.exists())
                self.assertFalse(r.marker().exists())
                self.assertEqual(r.main(['active']), 1)
                if not self.code:
                    self.assertEqual(self.roots[-1], 'discard')

    def test_an_installed_server_is_sent_to_the_other_command(self):
        self.target.parent.mkdir()
        self.target.write_text('installed')
        with self.assertRaisesRegex(RuntimeError, 'sudo mlsk backup restore FILE'):
            self.prepare()


    def another_address(self, wanted='192.0.2.99', used=False, system='networkd', answer='1', gives=None):
        import dhcp_probe
        import server_address
        import static_ip
        self.facts, self.roots = backup(lan_ip=wanted), []
        with patch.object(server_address, 'network_of', lambda *_: ipaddress.ip_network('192.0.2.0/24')), patch.object(server_address, 'in_use', lambda *_: used), \
                patch.object(static_ip, 'detect_system', lambda _: system), patch.object(dhcp_probe, 'gives', lambda *_: gives), patch.object(r, 'choice', lambda _: answer):
            return self.prepare()

    def test_the_address_of_the_backup_is_set_on_this_server(self):
        code, text = self.another_address(gives=True)
        now = sample_config()['network']['host_ip']
        self.assertEqual(code, 0)
        self.assertIn(f'The server needs the address from the backup, 192.0.2.99. It has {now} now.', ' '.join(text.split()))
        self.assertIn('192.0.2.99, set on this server', text)
        network = setup_config.load(self.target)['network']
        self.assertEqual((network['host_ip'], network['move_to'], network['stable_ip'], network['reserve']), (now, '192.0.2.99', 'installer', True))

    def test_the_router_or_a_network_that_cannot_be_set(self):
        for options in ({'answer': '2'}, {'system': None}):
            code, text = self.another_address(**options)
            self.assertEqual((code, self.roots[-1], self.target.exists()), (1, 'discard', False))
            self.assertIn('Reserve this address in your router', text)
            self.assertIn('bash install.sh restore', text)
            self.assertEqual('[1] Set it' in text, 'answer' in options)

    def test_an_address_that_is_not_possible(self):
        for options, message in (({'used': True}, 'Another device in your network uses 192.0.2.99. If it is the old server, turn it off'),
                                 ({'wanted': '198.51.100.7'}, 'needs the address 198.51.100.7, but this server is in the network 192.0.2.0/24.')):
            with self.assertRaisesRegex(RuntimeError, message):
                self.another_address(**options)
            self.assertFalse(self.target.exists())
            self.assertEqual(self.roots[-1], 'discard')


class Unpack(unittest.TestCase):
    def test_a_wrong_key_leaves_nothing(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(r, 'STAGE', Path(temp) / 'stage'), contextlib.redirect_stdout(io.StringIO()):
            import backup_restore
            with patch.object(backup_restore, 'extract_checked', side_effect=RuntimeError('three times')), self.assertRaises(RuntimeError):
                r.unpack(Path('/x'))
            self.assertFalse(r.STAGE.exists())
            with patch.object(backup_restore, 'extract_checked'):
                r.unpack(Path('/x'))
            self.assertEqual(r.STAGE.stat().st_mode & 0o777, 0o700)


@unittest.skipUnless(shutil.which('age') and shutil.which('age-keygen'), 'age is required')
class RealArchive(unittest.TestCase):
    def test_from_an_encrypted_archive_to_the_data_of_a_new_device(self):
        """The real archive, key, settings and copy. Docker is the only part that is not real."""
        import backup_manager
        import backup_restore
        import test_backup_restore_apps as apps
        with tempfile.TemporaryDirectory() as temp, contextlib.ExitStack() as stack, contextlib.redirect_stdout(io.StringIO()):
            base = Path(temp).resolve()
            root, key, config, file = apps.build(base)
            setup_config.save(base / 'real.toml', {**sample_config(), 'images': {'mode': 'latest'}})
            shutil.copyfile(base / 'real.toml', file)
            stack.enter_context(backup_manager.context(root, config, file))
            stack.enter_context(patch.object(backup_manager, '_share_with_user'))
            made = backup_manager.archive(inspect=False)
            stack.enter_context(patch.object(r, 'STAGE', base / 'stage'))
            original = backup_restore.extract_checked
            stack.enter_context(patch.object(backup_restore, 'extract_checked', lambda path, target: original(path, target, lambda: key)))
            r.unpack(made)
            facts = r.facts()
            self.assertEqual(facts['config']['images'], {'mode': 'latest'})
            self.assertIn('blog', facts['apps'])
            # the new device: prepared core folders with fresh secrets, no applications
            shutil.rmtree(root)
            (root / '_lab').mkdir(parents=True)
            for slug in apps.CORE:
                apps.make_folder(root, slug, b'fresh')
            import backup_timer
            for item in (patch.object(backup_timer, 'apply'), patch.object(backup_timer, 'write_monitor'), patch.object(backup_restore.restore_images, 'fetch_all', return_value={})):
                stack.enter_context(item)
            host = apps.Host()
            host.running = dict
            manifest, content = r.content()
            backup_restore.replace(host, manifest, content, root, made.name, 'NOW')
            for slug in (*apps.CORE, 'blog'):
                self.assertEqual((root / slug / 'data/state.db').read_bytes(), b'state of ' + slug.encode())
            self.assertEqual([call for call in host.calls if call[0] == 'up'][0], ('up', list(apps.CORE)))
            self.assertTrue((r.STAGE / 'content').is_dir(), 'kept until the restore is finished')
            r.discard()
            self.assertFalse(r.STAGE.exists())


class Names(unittest.TestCase):
    """Finding 127: the records of the domain can be gone since the backup."""
    def shown(self, answer):
        import backup_restore
        import backup_timer
        out = io.StringIO()
        host = types.SimpleNamespace(names=answer) if answer else types.SimpleNamespace()
        with patch.object(backup_timer, 'apply'), patch.object(backup_timer, 'write_monitor'), patch.object(backup_restore.manager, 'settings', dict), \
                patch.dict(os.environ, {'COLUMNS': '100'}), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            backup_restore.finish(host, True)
        return out.getvalue()

    def test_what_is_said(self):
        line = 'The names of your services lead to this server'
        self.assertTrue(self.shown(lambda: True).endswith(f'The backup schedule is set up again\n  {self.mark()} {line}\n'), self.shown(lambda: True))
        self.assertNotIn(line, self.shown(lambda: False))
        self.assertNotIn(line, self.shown(None))

        def broken():
            raise RuntimeError('Nginx Proxy Manager does not answer')
        text = ' '.join(self.shown(broken).split())
        self.assertIn('were not checked: Nginx Proxy Manager does not answer. Try it again with: mlsk repair proxy', text)

    @staticmethod
    def mark():
        import terminal_format
        return terminal_format.symbol('success')


class LastScreen(unittest.TestCase):
    CONFIG = {'system': {'username': 'rpi'}, 'network': {'host_ip': '192.0.2.20'}, 'access': {'outside': 'tailscale'}}

    def shown(self, backed_up, older, memory=False, updates=False, was_safe=False, safe=False):
        import docker_access
        import raspberry_pi
        import ssh_access
        out = io.StringIO()
        with patch.object(setup_config, 'load', return_value=self.CONFIG), patch.object(docker_access, 'session_is_older', return_value=older), patch.object(ssh_access, 'is_on', return_value=safe), \
                patch.object(raspberry_pi, 'waiting', return_value=memory), patch.object(raspberry_pi, 'RESTART', types.SimpleNamespace(exists=lambda: updates)), \
                contextlib.redirect_stdout(out):
            r.complete(backed_up, was_safe)
        return out.getvalue()

    def test_ssh_was_safe(self):
        """Finding 118: the keys belong to a server, so a restore has to say that a password is enough again."""
        self.assertIn("""
  2. SSH was safe on the old server. Here a password is enough again:

       mlsk ssh setup
""", self.shown(True, True, was_safe=True))
        self.assertNotIn('mlsk ssh setup', self.shown(True, True, was_safe=True, safe=True))
        self.assertNotIn('mlsk ssh setup', self.shown(True, True))
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as folder, patch.object(r, 'marker', lambda: Path(folder) / 'restore.json'), contextlib.redirect_stdout(out):
            self.assertEqual(r.main(['ssh']), 0)
            (Path(folder) / 'restore.json').write_text('{"ssh": "safe"}')
            self.assertEqual(r.main(['ssh']), 0)
        self.assertEqual(out.getvalue(), '\nsafe\n')

    def test_the_new_sign_in_is_a_step_and_not_a_last_line(self):
        text = self.shown(True, True)
        self.assertIn("""
  Passwords     those of the backup, sign in everywhere as before
  Recovery key  the one of the backup applies again
  Split DNS     stays as it is in Tailscale
""", text)
        self.assertIn("""
  1. Connect again, this SSH session has no access to Docker yet:

       exit
       ssh rpi@192.0.2.20
""", text)
        self.assertNotIn('backup now', text)
        text = self.shown(False, True)
        self.assertLess(text.index('  1. Connect again'), text.index('  2. Make a first backup:\n\n       sudo mlsk backup now\n'))
        self.assertIn('  1. Make a first backup:', self.shown(False, False))
        self.assertNotIn('STILL TO DO', self.shown(True, False))

    def test_a_restart_that_is_needed_is_the_first_step(self):
        with patch.dict(os.environ, {'COLUMNS': '72'}):
            text = self.shown(False, True, memory=True, updates=True)
        self.assertIn("""
  1. Restart the server. Beszel can then show the memory of your
     services, and your SSH session gets access to Docker:

       sudo reboot

  2. Connect again when the server is back:

       ssh rpi@192.0.2.20

  3. Make a first backup:

       sudo mlsk backup now
""", text)
        self.assertNotIn('exit', text)
        self.assertIn('the memory of your services: sudo reboot', ' '.join(self.shown(True, False, memory=True).split()))
        self.assertIn('Restart the server, the updates of the system need it. Your SSH session then gets access to Docker: sudo reboot',
                      ' '.join(self.shown(True, True, updates=True).split()))


class Flow(unittest.TestCase):
    """The real scripts/restore.sh with everything it calls replaced by a note."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.env = fixture(self.root)
        self.trace = self.root / 'trace'
        (Path(self.env['MLSK_CONFIG']).parent / 'restore.json').write_text('{"archive": "x"}')
        with (self.root / 'scripts/common.sh').open('a') as out:
            out.write('\ncheck_host() { :; }\n')
        executable(self.root, 'sudo', 'if [[ "$1" == -n || "$1" == -v ]]; then exit 0; fi\nexec "$@"\n')
        executable(self.root, 'tailscale', f'echo "tailscale $1" >>"{self.trace}"; echo \'{{"BackendState":"Running"}}\'\n')
        executable(self.root, 'mlsk', f'echo "mlsk $*" >>"{self.trace}"; [[ "$*" != *restore-install || ! -f "{self.root}/fail" ]]\n')
        executable(self.root, 'python3', f'''case "$1 $2" in
 *static_ip.py*) echo static-ip >>"{self.trace}"; exit 0 ;;
 *dns_upstream.py*) exit 0 ;;
 *"restore_install.py finish") echo finish >>"{self.trace}"; exit 0 ;;
esac
exec "{sys.executable}" "$@"
''')
        for name in ('access', 'access-tailscale'):
            (self.root / f'scripts/{name}.sh').write_text((ROOT / f'scripts/{name}.sh').read_text())
        for name in ('preflight', 'system', 'tailscale', 'vault-cli', 'tailscale-route', 'generate', 'watch-timer'):
            (self.root / f'scripts/{name}.sh').write_text(f'echo {name} >>"{self.trace}"\n')

    def run_it(self, script='restore', typed='2\n'):
        code, output = terminal(['bash', str(ROOT / f'scripts/{script}.sh'), str(self.root)], self.env, typed)
        lines = self.trace.read_text().splitlines()
        self.trace.write_text('')
        return code, output, [line for line in lines if not line.startswith('tailscale status')]

    def test_the_order_and_only_what_is_needed(self):
        code, output, lines = self.run_it()
        self.assertEqual(code, 0, output)
        self.assertEqual(lines, ['preflight', 'system', 'vault-cli', 'static-ip', 'tailscale', 'tailscale-route', 'generate',
                                 'mlsk internal restore-install', 'watch-timer', 'finish', 'mlsk selftest', 'mlsk internal changes-write'])
        for phase in [phase for step in install_status.step_phases('ntfy') for phase in step]:
            self.assertTrue((self.root / f'state/{phase}.done').exists(), phase)
        self.assertIn('RESTORE COMPLETE', output)
        self.assertNotIn('second token', output)
        self.assertIn('Make a first backup:', output)
        self.assertNotIn('DuckDNS', output)

    def test_the_first_backup_can_be_made_at_the_end(self):
        code, output, lines = self.run_it(typed='1\n')
        self.assertEqual((code, lines[-3:]), (0, ['mlsk backup now', 'mlsk selftest', 'mlsk internal changes-write']), output)
        self.assertIn('RESTORE COMPLETE', output)
        self.assertNotIn('Make a first backup', output)

    def test_after_a_failure_it_goes_on_where_it_stopped(self):
        (self.root / 'fail').touch()
        code, output, lines = self.run_it()
        self.assertNotEqual(code, 0)
        self.assertIn('bash install.sh continue', output)
        self.assertNotIn('finish', lines)
        self.assertFalse((self.root / 'state/domain-cert.done').exists())
        (self.root / 'fail').unlink()
        (self.root / 'scripts/restore.sh').symlink_to(ROOT / 'scripts/restore.sh')
        code, output, lines = self.run_it('continue')  # `bash install.sh continue` hands over
        self.assertEqual(code, 0, output)
        self.assertEqual(lines[0], 'mlsk internal restore-install')
        self.assertEqual(lines[-1], 'mlsk internal changes-write')


if __name__ == '__main__':
    unittest.main()
