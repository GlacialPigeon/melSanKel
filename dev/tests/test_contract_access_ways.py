"""Contract for every way to reach the services from outside (src/access_ways/), the choice of it, and `mlsk access`."""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
import access
import plugins
import setup_config
from _sample_config import sample_config
from _shell_fixture import executable, fixture

WAYS = plugins.load('access_ways')


class Contract(unittest.TestCase):
    def test_each_way(self):
        for way in WAYS:
            with self.subTest(way.ID):
                self.assertRegex(way.ID, r'^[a-z0-9]+$')
                self.assertTrue(all(len(line) < 74 and line.endswith('.') for line in way.NOTE.split('\n')), way.NOTE)
                self.assertRegex(way.STEP_NOTE, r'^About \d+ minutes?\. .*\.$')
                self.assertRegex(getattr(way, 'RESTORE_NOTE', way.STEP_NOTE), r'^About \d+ minutes?\. .*\.$')
                self.assertFalse(way.MANUAL_STEP.endswith('.'))
                self.assertTrue((ROOT / f'scripts/access-{way.ID}.sh').is_file(), 'the steps of the way')
                if hasattr(way, 'PROVIDER'):
                    plugins.get('providers', way.PROVIDER)

    def test_the_choice(self):
        for value in ('none', *(way.ID for way in WAYS), ','.join(way.ID for way in WAYS)):
            self.assertTrue(access.valid(value), value)
        for value in ('', 'nothing', 'none,tailscale', 'tailscale,tailscale', 'tailscale,', None, 5):
            self.assertFalse(access.valid(value), value)
        self.assertEqual(access.with_added('none', 'tailscale'), 'tailscale')
        self.assertEqual(access.with_added('tailscale', 'tailscale'), 'tailscale')
        self.assertEqual(access.with_added('a', 'b'), 'a,b')

    def test_a_configuration_with_an_unknown_way_is_refused(self):
        config = sample_config()
        config['access'] = {'outside': 'carrier-pigeon'}
        with self.assertRaises(ValueError):
            setup_config.validate(config)
        config['access'] = {'outside': 'none'}
        setup_config.validate(config)
        self.assertEqual(access.chosen(config), [])
        self.assertFalse(access.uses(config, 'tailscale'))

    def test_a_way_of_one_provider_is_offered_only_there(self):
        from types import SimpleNamespace
        both = [SimpleNamespace(ID='a', PROVIDER='cloudflare'), SimpleNamespace(ID='b')]
        with patch.object(plugins, 'load', lambda _kind: both):
            self.assertEqual([way.ID for way in access.offered('cloudflare')], ['a', 'b'])
            self.assertEqual([way.ID for way in access.offered('duckdns')], ['b'])


class Script(unittest.TestCase):
    def test_every_chosen_way_runs_and_nothing_without_one(self):
        for outside, wanted in (('none', []), ('tailscale', ['way ', 'way restore']), ('only', ['way '])):
            with self.subTest(outside), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                env = fixture(root)
                config = sample_config()
                config['access'] = {'outside': 'none' if outside == 'only' else outside}
                setup_config.save(Path(env['MLSK_CONFIG']), config, replace=True)
                with (root / 'scripts/common.sh').open('a') as out:
                    out.write('\ncheck_host() { :; }\n')
                (root / 'scripts/access-tailscale.sh').write_text(f'echo "way ${{2:-}}" >>"{root}/trace"\n')
                executable(root, 'sudo', 'exec "$@"\n')
                for extra in ([['', 'tailscale']] if outside == 'only' else ([], ['restore'])):
                    done = subprocess.run(['bash', str(ROOT / 'scripts/access.sh'), str(root), *extra], env=env, capture_output=True, text=True)
                    self.assertEqual(done.returncode, 0, done.stderr)
                trace = root / 'trace'
                self.assertEqual(trace.read_text().splitlines() if trace.exists() else [], wanted)


class Command(unittest.TestCase):
    def show(self, outside, typed, provider='duckdns', names=()):
        from cli import access as command
        config, ran, out = sample_config(), [], io.StringIO()
        config['access'] = {'outside': outside}
        if provider == 'cloudflare':
            config['domain'] = {'name': 'example.com', 'provider': provider}
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'private/config.toml'
            setup_config.save(path, config)
            with patch.object(setup_config, 'config_path', lambda: path), patch.object(setup_config, 'load', lambda _p=None, _load=setup_config.load: _load(path)), \
                    patch.object(command, '_set_up', lambda way, ready=lambda: None: (ready(), ran.append(way.ID))), \
                    patch.object(command, '_script', lambda name: (name, '/clone')), patch.object(command.subprocess, 'run', lambda argv, **_k: ran.append(' '.join(argv))), \
                    patch.object(plugins.get('access_ways', 'cloudflare'), 'open_names', lambda: list(names)), patch.object(command.base, 'compose', lambda *a: ran.append(' '.join(a))), patch.object(command.base, 'env_update', lambda slug, values: ran.append(values)), \
                    patch('builtins.input', lambda _p='': typed.pop(0)), \
                    patch.dict(os.environ, {'COLUMNS': '80', 'NO_COLOR': '1', 'LC_ALL': 'C.UTF-8'}), contextlib.redirect_stdout(out):
                command.show()
                return out.getvalue(), ran, access.saved(setup_config.load())

    def test_adding_a_way_later(self):
        text, ran, saved = self.show('none', ['1'])
        self.assertIn('  Your services work only in this network.\n', text)
        self.assertIn('  [1] Add Tailscale\n      Private, for all services. Every device needs the Tailscale app.\n', text)
        self.assertEqual((ran, saved), (['tailscale'], 'tailscale'))

    def test_doing_it_again_and_changing_nothing(self):
        text, ran, saved = self.show('tailscale', ['1'])
        self.assertIn('[1] Set up Tailscale again', text)
        self.assertEqual((ran, saved), (['tailscale'], 'tailscale'))
        self.assertEqual(self.show('none', ['2'])[1:], ([], 'none'))

    def test_turning_cloudflare_off(self):
        text, ran, saved = self.show('cloudflare,tailscale', ['2'], 'cloudflare')
        self.assertIn('  [1] Set up Cloudflare again\n  [2] Turn off access through Cloudflare\n      No service is open on the internet any more. In your network everything\n      works as before.\n  [3] Set up Tailscale again\n  [4] Change nothing\n', text)
        self.assertEqual(ran, ['cloudflared down', {'TUNNEL_TOKEN': '', 'OPEN_FROM_OUTSIDE': ''}, 'sudo bash generate.sh /clone'], 'it stops first')
        self.assertEqual(saved, 'tailscale')
        self.assertIn('✓ Your services can no longer be reached through Cloudflare In Cloudflare, delete the tunnel melSanKel example.com and the records that lead to it. Until then these services open in your network only on devices that use Pi-hole for DNS.', ' '.join(text.split()))
        self.assertEqual(self.show('cloudflare', ['2'], 'cloudflare')[2], 'none')

    def test_the_menu_says_what_is_open(self):
        text, ran, _ = self.show('cloudflare', ['4'], 'cloudflare', ('Vaultwarden', 'ntfy'))
        self.assertIn('  Cloudflare     on\n  Open services  Vaultwarden, ntfy\n\n  [1] Choose which services are open\n'
                      '      Open one more or close one. You need a new Cloudflare token for this.\n', text)
        self.assertEqual(ran, [])

    def test_only_the_way_that_is_added_is_set_up(self):
        """Found on the Debian VM: adding Tailscale asked for the services of Cloudflare again, and the checks reported a
        Tailscale that was not installed yet."""
        from cli import access as command
        config, order = sample_config(), []
        config['access'] = {'outside': 'cloudflare'}
        way = plugins.get('access_ways', 'tailscale')
        for code, saved in ((0, ['run', 'cloudflare,tailscale']), (3, ['run'])):
            order.clear()
            with patch.object(command, '_script', lambda name: (name, '/clone')), patch.object(command, '_save', lambda _c, outside: order.append(outside)), \
                    patch.object(command.history, 'add', lambda *_a, **_k: None), contextlib.redirect_stdout(io.StringIO()), \
                    patch.object(command.subprocess, 'run', lambda argv, **_k: order.append('run') or self.assertEqual(argv, ['bash', 'access.sh', '/clone', '', 'tailscale']) or subprocess.CompletedProcess(argv, code)):
                if code:
                    with self.assertRaises(SystemExit):
                        command._add(config, way)
                else:
                    command._add(config, way)
            self.assertEqual(order, saved)

    def test_the_page_on_the_homepage_follows(self):
        """Found on the Debian VM: Tailscale that was added later had no link."""
        import homepage_sync
        link = plugins.get('access_ways', 'tailscale').LINK
        own = '- Links:\n    - Router:\n        - icon: x\n          href: http://192.0.2.1\n'
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder, 'homepage/config/bookmarks.yaml')
            self.assertFalse(homepage_sync.set_link(folder, link), 'no Homepage')
            file.parent.mkdir(parents=True)
            file.write_text(own)
            self.assertEqual((homepage_sync.set_link(folder, link), homepage_sync.set_link(folder, link)), (True, False))
            self.assertEqual([next(iter(item)) for item in yaml.safe_load(file.read_text())[0]['Links']], ['Tailscale Admin', 'Router'])
            self.assertTrue(homepage_sync.set_link(folder, link, False))
            self.assertEqual(file.read_text(), own)
            file.write_text('- Mine:\n    - A: []\n')
            self.assertFalse(homepage_sync.set_link(folder, link), 'a list of somebody else stays')


if __name__ == '__main__':
    unittest.main()
