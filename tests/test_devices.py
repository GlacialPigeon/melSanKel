"""A device of the person, such as a NAS: an address with HTTPS, a monitor and a link, and nothing that runs on this server."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'src'), str(Path(__file__).parent)]
import app_wizard
import backup_inventory
import catalogue
import devices
import homepage_sync
from _sample_config import sample_config
from cli import apps as cli_apps
from cli import proxy as cli_proxy
from cli import services as cli_services
from test_output_rules import shown

DOMAIN = sample_config()['domain']['name']
SERVER = sample_config()['network']['host_ip']
NAS = {'name': 'NAS', 'slug': 'nas', 'subdomain': 'nas', 'scheme': 'http', 'host': '192.168.50.50', 'port': 5000, 'path': '', 'kuma': True,
       'homepage': {'group': 'Applications', 'icon': 'synology', 'description': 'Files and photos'}}


class Address(unittest.TestCase):
    def test_what_the_browser_shows(self):
        for text, target, shown_as in (
                ('http://192.168.50.50:5000', ('http', 5000, ''), 'http://192.168.50.50:5000'), ('192.168.50.50', ('http', 80, ''), 'http://192.168.50.50'),
                ('https://192.168.50.50/', ('https', 443, ''), 'https://192.168.50.50'), ('http://192.168.50.50:8080/admin/', ('http', 8080, '/admin/'), 'http://192.168.50.50:8080/admin/')):
            found = devices.parse(text)
            self.assertEqual((found['scheme'], found['port'], found['path']), target, text)
            self.assertEqual(devices.where(found), shown_as)
        self.assertEqual(devices.parse('100.64.0.7:9000')['host'], '100.64.0.7', 'a device in Tailscale')

    def test_what_cannot_work_is_said_at_the_question(self):
        for text, reason in (('http://nas.local', 'IP address instead of a name'), ('http://nas:5000', 'IP address'), ('http://8.8.8.8', 'not an address in your network'),
                             ('http://127.0.0.1', 'not an address in your network'), ('ftp://192.168.50.50', 'as your browser shows it'), ('http://192.168.50.50:99999', 'not an address'),
                             (f'http://{SERVER}', 'the server itself'), (f'https://{SERVER}', 'the server itself')):
            self.assertIn(reason, app_wizard._device_problem(text, SERVER) or '', text)
        self.assertIsNone(app_wizard._device_problem(f'http://{SERVER}:9090', SERVER), 'another program on this server')


class Wizard(unittest.TestCase):
    def ask(self, choices, answers, there=(True,)):
        with patch.object(app_wizard, 'choice', side_effect=choices), patch.object(app_wizard, 'ask', side_effect=answers) as ask, \
                patch.object(devices, 'answers', side_effect=there), contextlib.redirect_stdout(io.StringIO()) as output:
            return app_wizard.collect('lab.example.org', server=SERVER), ask, output.getvalue()

    def test_a_nas(self):
        found, ask, text = self.ask(('3', '1', '1', '1'), ('NAS', 'nas', 'http://192.168.50.50:5000', 'synology', 'Files and photos'))
        self.assertEqual(found, {'mode': 'device', **NAS})
        self.assertIn('  [3] A device in your network with a web page, such as a NAS\n', text)
        self.assertEqual([call.args[0] for call in ask.call_args_list][:3],
                         ['Name of the device', 'The part of its address before .lab.example.org', 'Its address now, for example http://192.168.1.50:5000'])
        self.assertEqual(ask.call_args_list[1].kwargs['default'], 'nas')

    def test_a_device_that_does_not_answer(self):
        found, _, text = self.ask(('3', '1', '2', '2', '2'), ('NAS', 'nas', '192.168.50.51', '192.168.50.50:5000'), there=(False, False))
        self.assertIn('  http://192.168.50.51 does not answer. Is the device on?\n\n  [1] Write the address again\n  [2] Add it all the same\n', text)
        self.assertEqual((found['host'], found['kuma'], found['homepage']), ('192.168.50.50', False, None))


class Npm:
    """Nginx Proxy Manager with its list of addresses."""
    hosts = []
    refuse = False

    def authenticate(self, **_):
        pass

    def request(self, path, data=None, method=None):
        if method == 'DELETE':
            Npm.hosts = [host for host in Npm.hosts if not path.endswith('/' + str(host['id']))]
            return True
        if data is not None:
            if Npm.refuse:
                raise RuntimeError('refused')
            Npm.hosts.append({'id': len(Npm.hosts) + 1, **data})
            return {}
        return list(Npm.hosts)


class Device(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        catalogue.render(self.root, permissions=False, config=sample_config())
        (self.root / 'autokuma/monitors').mkdir(parents=True, exist_ok=True)
        Npm.hosts, Npm.refuse = [], False
        self.deleted, self.code = [], 0

    def go(self, call, *arguments):
        class Docker:
            stdout = ''

        def guarded():
            try:
                call(*arguments)
            except SystemExit as stop:
                self.code = stop.code
        with patch.object(cli_apps.base, 'ROOT', self.root), patch.object(cli_apps.base, 'DOMAIN', DOMAIN), patch.object(cli_apps.base, 'HOST', SERVER), \
                patch.object(cli_apps.base, 'apply_runtime'), patch.object(cli_apps, 'load_setup', return_value=sample_config()), patch.object(cli_apps.base, 'require_root'), patch.object(cli_apps.base, 'run', return_value=Docker), \
                patch.object(cli_apps.backup_manager, 'operation_lock', contextlib.nullcontext), patch.object(cli_proxy, 'Npm', Npm), \
                patch.object(cli_proxy, 'existing_wildcard', return_value={'id': 7}), patch.object(cli_proxy, 'unknown_addresses'), patch.object(cli_proxy, '_nginx'), \
                patch.object(cli_services, 'is_running', return_value=True), \
                patch.object(cli_services.kuma, 'delete_monitor', side_effect=lambda slug: self.deleted.append(slug) or self.monitor.unlink() or True if self.monitor.exists() else True):
            return shown(guarded)

    @property
    def monitor(self):
        return self.root / 'autokuma/monitors/nas.json'

    def action(self, action, name='nas'):
        return self.go(cli_apps._engine, type('Arguments', (), {'action': action, 'file': name, 'delete_data': False, 'json': False}))

    def links(self):
        path = self.root / 'homepage/config/services.yaml'
        return path.read_text() if path.exists() else ''

    def test_added_listed_and_removed(self):
        text = self.go(cli_apps._add_device, dict(NAS))
        self.assertRegex(text, rf'^  \S+ NAS opens at https://nas\.{DOMAIN}(?: \(\d+ s\))?\n  Its address must stay the same: reserve 192\.168\.50\.50 in your router\.\n$')
        host = next(host for host in Npm.hosts if host['domain_names'] == ['nas.' + DOMAIN])
        self.assertEqual((host['forward_scheme'], host['forward_host'], host['forward_port'], host['certificate_id'], host['ssl_forced']), ('http', '192.168.50.50', 5000, 7, True))
        found = json.loads(self.monitor.read_text())
        self.assertEqual((found['url'], found['active']), (f'https://nas.{DOMAIN}', True))
        self.assertIn('- Applications:\n    - NAS:\n', self.links())
        self.assertIn('icon: "synology"', self.links())
        self.assertIn('description: "Files and photos"', self.links())
        listed = self.go(cli_apps._list, type('Arguments', (), {'json': False}))
        self.assertEqual(listed, f"\nDEVICES IN YOUR NETWORK\n{chr(0x2500) * 23}\n\n  NAS  https://nas.{DOMAIN}  http://192.168.50.50:5000\n")
        self.assertIn('there is nothing to start', self.action('deploy'))
        text = self.action('remove')
        self.assertRegex(text, r'^  \S+ NAS was removed\. The device itself stays as it is(?: \(\d+ s\))?\n$')
        self.assertEqual((devices.read(self.root), self.deleted, [h for h in Npm.hosts if 'nas.' + DOMAIN in h['domain_names']]), ([], ['nas'], []))
        self.assertNotIn('NAS', self.links())

    def test_the_router_itself_needs_no_reservation(self):
        text = self.go(cli_apps._add_device, {**NAS, 'host': sample_config()['network']['gateway'], 'port': 80})
        self.assertNotIn('reserve', text)
        self.assertEqual(len(text.splitlines()), 1)

    def test_only_what_was_asked_for(self):
        self.go(cli_apps._add_device, {**NAS, 'kuma': False, 'homepage': None})
        self.assertFalse(self.monitor.exists())
        self.assertNotIn('NAS', self.links())

    def test_an_address_that_is_taken(self):
        Npm.hosts = [{'id': 1, 'domain_names': ['nas.' + DOMAIN], 'forward_host': 'x', 'certificate_id': 7}]
        self.assertIn('is already used in Nginx Proxy Manager', ' '.join(self.go(cli_apps._add_device, dict(NAS)).split()))
        self.assertEqual((self.code, devices.read(self.root), len(Npm.hosts)), (1, [], 1))

    def test_nothing_stays_when_it_fails(self):
        Npm.refuse = True
        self.go(cli_apps._add_device, dict(NAS))
        self.assertEqual((self.code, devices.read(self.root), self.monitor.exists()), (1, [], False))

    def test_an_address_that_the_person_changed_stays(self):
        self.go(cli_apps._add_device, dict(NAS))
        for host in Npm.hosts:
            host['forward_host'] = '192.168.50.99'
        self.action('remove')
        self.assertTrue(Npm.hosts)

    def test_it_is_in_the_backup_and_comes_back_in_the_proxy(self):
        self.assertIn('devices.json', backup_inventory.CONTROL_FILES)
        devices.save(self.root, dict(NAS))
        self.go(cli_proxy.proxy_sync)
        self.assertIn(['nas.' + DOMAIN], [host['domain_names'] for host in Npm.hosts])
        self.assertEqual(homepage_sync.sync(self.root, devices.homepage_entries(self.root, DOMAIN))[2][-1], 'nas')


if __name__ == '__main__':
    unittest.main()
