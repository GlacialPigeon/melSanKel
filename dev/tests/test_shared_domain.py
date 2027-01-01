"""A domain that a website or mail uses already (src/shared_domain.py): only the names of the services are ours. Nothing goes on the network."""
import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'src'), str(Path(__file__).parent)]
import catalogue
import plugins
import setup_config
import shared_domain
from _sample_config import sample_config

DOMAIN, HOST = 'example.com', '192.0.2.20'
cloudflare = plugins.get('providers', 'cloudflare')
way = plugins.get('access_ways', 'cloudflare')
CONFIG = {**sample_config(domain=DOMAIN), 'domain': {'name': DOMAIN, 'provider': 'cloudflare', 'in_use': True}}


class Reply(io.BytesIO):
    status = 200


class Zone:
    """The records at Cloudflare, in memory."""
    def __init__(self, *records):
        self.records, self.number = [{'id': f'r{n}', 'proxied': False, 'comment': None, **record} for n, record in enumerate(records)], 100

    def __call__(self, request, timeout=None):
        url = urllib.parse.urlparse(request.full_url)
        query = urllib.parse.parse_qs(url.query)
        if url.path.endswith('/zones'):
            return Reply(json.dumps({'result': [{'id': 'z1', 'status': 'active', 'name': DOMAIN, 'account': {'id': 'a1'}}]}).encode())
        number = url.path.rsplit('/', 1)[1]
        if request.method == 'GET':
            return Reply(json.dumps({'result': [r for r in self.records if r['name'] == query['name'][0]]}).encode())
        if request.method in ('DELETE', 'PUT'):
            self.records = [r for r in self.records if r['id'] != number]
        if request.method in ('POST', 'PUT'):
            self.number += 1
            self.records.append({'id': f'n{self.number}', **json.loads(request.data)})
        return Reply(b'{"result": {}}')

    def shown(self):
        return sorted((r['name'], r['type'], r['content'], r['comment']) for r in self.records)


WEBSITE = ({'name': DOMAIN, 'type': 'A', 'content': '203.0.113.5', 'proxied': True}, {'name': 'www.' + DOMAIN, 'type': 'CNAME', 'content': DOMAIN},
           {'name': 'mail.' + DOMAIN, 'type': 'A', 'content': '203.0.113.6'}, {'name': DOMAIN, 'type': 'MX', 'content': 'mail.' + DOMAIN})


class Records(unittest.TestCase):
    def follow(self, zone, hosts, gone=(), opened=()):
        return cloudflare.follow_names(DOMAIN, HOST, 'SECRET', hosts, gone, opened, zone)

    def test_the_first_time_only_names_of_services(self):
        zone = Zone(*WEBSITE)
        before = zone.shown()
        self.assertEqual(cloudflare.set_address(DOMAIN, HOST, 'SECRET', zone, names=['vault.' + DOMAIN, 'home.' + DOMAIN]), '')
        self.assertEqual([r for r in zone.shown() if r not in before], [('home.' + DOMAIN, 'A', HOST, 'melSanKel'), ('vault.' + DOMAIN, 'A', HOST, 'melSanKel')])
        self.assertTrue(set(before) <= set(zone.shown()), 'the website and the mail stay')

    def test_one_more_and_one_less(self):
        zone = Zone(*WEBSITE, {'name': 'old.' + DOMAIN, 'type': 'A', 'content': HOST, 'comment': 'melSanKel'})
        self.assertEqual(self.follow(zone, ['new.' + DOMAIN], ['old.' + DOMAIN]), ([], ''))
        names = [r[0] for r in zone.shown()]
        self.assertIn('new.' + DOMAIN, names)
        self.assertNotIn('old.' + DOMAIN, names)

    def test_a_name_of_somebody_else_stays(self):
        zone = Zone(*WEBSITE)
        before = zone.shown()
        self.assertEqual(self.follow(zone, ['www.' + DOMAIN], ['mail.' + DOMAIN]), (['www.' + DOMAIN], ''))
        self.assertEqual(zone.shown(), before)

    def test_an_open_service_keeps_its_way_through_the_tunnel(self):
        tunnel = {'name': 'vault.' + DOMAIN, 'type': 'CNAME', 'content': 't.cfargotunnel.com', 'comment': 'melSanKel', 'proxied': True}
        zone = Zone(tunnel)
        self.follow(zone, ['vault.' + DOMAIN], opened=['vault.' + DOMAIN])
        self.assertEqual(zone.shown()[0][1], 'CNAME')
        self.follow(zone, ['vault.' + DOMAIN])
        self.assertEqual(zone.shown(), [('vault.' + DOMAIN, 'A', HOST, 'melSanKel')], 'and gets its own address back when the tunnel is gone')

    def test_a_service_that_is_closed_later(self):
        zone = Zone({'name': 'vault.' + DOMAIN, 'type': 'CNAME', 'content': 't.cfargotunnel.com', 'comment': 'melSanKel', 'proxied': True},
                    {'name': 'ntfy.' + DOMAIN, 'type': 'A', 'content': HOST, 'comment': 'melSanKel'})
        with patch.object(shared_domain, 'saved', lambda: True), patch.object(catalogue, 'HOST', HOST):
            account = way.Account(DOMAIN, 'SECRET', zone)
            account.records('t', ['ntfy.' + DOMAIN], ['vault.' + DOMAIN])
        self.assertEqual(zone.shown(), [('ntfy.' + DOMAIN, 'CNAME', 't.cfargotunnel.com', 'melSanKel'), ('vault.' + DOMAIN, 'A', HOST, 'melSanKel')])

    def test_the_token_is_asked_for_only_when_something_changed(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / '_lab').mkdir()
            asked = []
            provider = type('P', (), {'LABEL': 'Cloudflare', 'foreign_record': staticmethod(lambda name: f'{name} is taken.'),
                                      'follow_names': staticmethod(lambda _d, _a, _t, hosts, gone, _o: (asked.append((list(hosts), gone)) or [h for h in hosts if h == 'www'], ''))})
            go = lambda hosts, token='T', **more: shared_domain.follow(folder, hosts, lambda: token, provider, DOMAIN, HOST, **more)
            self.assertEqual(go(['a', 'b']), (['a', 'b'], ''))
            self.assertEqual(go(['b', 'a']), (['b', 'a'], ''))
            self.assertEqual(go(['a', 'www']), (['a'], 'www is taken.'))
            self.assertEqual(asked, [(['a', 'b'], []), (['a', 'www'], ['b'])])
            self.assertIn('its token was not found', go(['c'], token='')[1])


class Names(unittest.TestCase):
    def tearDown(self):
        catalogue.configure(sample_config())

    def test_pihole_answers_only_for_the_services(self):
        for in_use in (True, False):
            config = {**CONFIG, 'domain': {**CONFIG['domain'], 'in_use': in_use}}
            with tempfile.TemporaryDirectory() as folder:
                catalogue.render(Path(folder), permissions=False, config=config)
                setting = catalogue.read_env(Path(folder) / 'pihole/.env')[shared_domain.SETTING]
            if in_use:
                self.assertRegex(setting, r'^address=/([a-z]+\.example\.com/)+192\.0\.2\.\d+$')
                for name in ('vault', 'mailpit', 'proxy', 'home'):
                    self.assertIn(f'/{name}.{DOMAIN}/', setting)
                self.assertNotIn(f'/mail.{DOMAIN}/', setting)
            else:
                self.assertTrue(setting.startswith(f'address=/{DOMAIN}/'))

    def test_an_application_counts_when_it_runs(self):
        apps = [{'always': True, 'url': 'x', 'hostname': 'a'}, {'always': True, 'url': '', 'hostname': 'none'}, {'url': 'x', 'hostname': 'saved', 'deployment': 'prepared'},
                {'url': 'x', 'hostname': 'own', 'deployment': 'deployed', 'routes': [['api', 1, 'http', 'x']]}]
        self.assertEqual(shared_domain.names(apps, ['nas']), ['a', 'api', 'nas', 'own'])

    def test_names_that_are_there_already(self):
        def look(answers, everybody=frozenset()):
            return shared_domain.in_the_way(DOMAIN, ['home', 'vault'], lambda _server, name: answers.get(name, everybody if name.startswith('check-') else set()))
        self.assertEqual(look({'home': {'203.0.113.5'}}), [], 'an address for documentation is not public')
        self.assertEqual(look({'home': {'1.2.3.4'}}), ['home'])
        self.assertEqual(look({'home': {'192.168.1.21'}}), [], 'from an earlier melSanKel')
        self.assertEqual(look({'home': {'1.2.3.4'}, 'vault': {'1.2.3.4'}}, {'1.2.3.4'}), [], 'every name gets this answer, one of its own wins')


class Follow(unittest.TestCase):
    """After every change of the services: the provider first, then Pi-hole, and Pi-hole starts again only when a name changed."""
    def tearDown(self):
        catalogue.configure(sample_config())

    def test_a_new_application(self):
        import cli.base as base
        import cli.proxy as proxy
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            catalogue.render(root, permissions=False, config=CONFIG)
            address = CONFIG['network']['host_ip']
            apps, asked, started = json.loads((root / '_lab/apps.json').read_text()), [], []
            shared_domain.remember(root, shared_domain.names(apps))

            def follow(_domain, _address, token, hosts, gone, opened):
                asked.append((token, 'docs.' + DOMAIN in hosts, gone, list(opened)))
                return [], ''
            # A program of this name instead of a fake `run`: that one took every argument, and the real one did not (finding 126).
            tools = root / 'tools'
            tools.mkdir()
            (tools / 'docker').write_text('#!/bin/sh\ncase "$*" in "exec mlsk-nginx-proxy-manager cat "*/credentials-7) echo dns_cloudflare_api_token=SECRET ;; *) exit 1 ;; esac\n')
            (tools / 'docker').chmod(0o755)
            screen = io.StringIO()
            with patch.object(base, 'ROOT', root), patch.object(base, 'DOMAIN', DOMAIN), patch.object(base, 'HOST', address), patch.object(base, 'apps', lambda: apps), \
                    patch.dict(os.environ, {'PATH': f"{tools}:{os.environ['PATH']}"}), patch.object(base, 'compose_command', lambda *args: list(args)), patch.object(base, 'task', lambda argv, *_: started.append(argv[0])), \
                    patch.object(proxy.devices, 'read', lambda _root: []), patch.object(cloudflare, 'follow_names', follow), contextlib.redirect_stdout(screen):
                proxy.follow_names(7)
                self.assertEqual((asked, started), ([], []), 'nothing changed')
                apps.append({'url': 'https://docs.example.com', 'hostname': 'docs.' + DOMAIN, 'deployment': 'deployed'})
                proxy.follow_names(7)
                self.assertEqual((asked, started), ([('SECRET', True, [], [])], ['pihole']))
                self.assertIn(f'/docs.{DOMAIN}/', catalogue.read_env(root / 'pihole/.env')[shared_domain.SETTING])
                proxy.follow_names(7)
                self.assertEqual((len(asked), started), (1, ['pihole']))
                self.assertEqual(proxy._domain_token(8), '', 'no certificate with this number')
            self.assertNotIn('SECRET', screen.getvalue())


class Setup(unittest.TestCase):
    def test_the_settings(self):
        setup_config.validate(CONFIG)
        for wrong in ({'in_use': 'yes'}, {'in_use': True, 'provider': 'duckdns', 'name': 'x.duckdns.org'}):
            with self.assertRaises(ValueError):
                setup_config.validate({**CONFIG, 'domain': {**CONFIG['domain'], **wrong}})

    def test_the_question(self):
        screen = io.StringIO()
        with patch('builtins.input', side_effect=['2']), contextlib.redirect_stdout(screen):
            self.assertTrue(setup_config._in_use_choice(None, cloudflare))
        text = re.sub(r'\s+', ' ', screen.getvalue())
        self.assertIn('Is this domain already used for a website or for mail? [1] No, it is only for this server (recommended) [2] Yes melSanKel adds only the names '
                      'of its services and leaves everything else as it is.', text)
        self.assertFalse(setup_config._in_use_choice(None, plugins.get('providers', 'duckdns')), 'no question where it makes no sense')

    def test_taken_names_are_said(self):
        for taken, typed, free in (([], [], True), (['home.' + DOMAIN], ['1'], True), (['home.' + DOMAIN], ['2'], False)):
            screen = io.StringIO()
            with patch.object(shared_domain, 'in_the_way', lambda *_: taken), patch('builtins.input', side_effect=typed), contextlib.redirect_stdout(screen):
                self.assertEqual(setup_config._names_are_free(DOMAIN), free)
            self.assertEqual('home.example.com' in screen.getvalue(), bool(taken))

    def test_what_stays_after_the_removal(self):
        import uninstall
        self.assertIn('no others', uninstall._provider_removal(CONFIG))


if __name__ == '__main__':
    unittest.main()
