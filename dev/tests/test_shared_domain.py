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
    def follow(self, zone, hosts, gone=(), opened=None):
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
        for target in ('t.cfargotunnel.com', ''):
            self.follow(zone, ['vault.' + DOMAIN], opened={'vault.' + DOMAIN: target})
            self.assertEqual(zone.shown(), [('vault.' + DOMAIN, 'CNAME', 't.cfargotunnel.com', 'melSanKel')])
        self.follow(zone, ['vault.' + DOMAIN])
        self.assertEqual(zone.shown(), [('vault.' + DOMAIN, 'A', HOST, 'melSanKel')], 'and gets its own address back when the tunnel is gone')

    def test_records_that_were_deleted_come_back(self):
        """Finding 127: somebody cleaned up at Cloudflare after the removal, and then the backup came back."""
        home, vault = 'home.' + DOMAIN, 'vault.' + DOMAIN
        zone = Zone(*WEBSITE)
        self.assertEqual(self.follow(zone, [home, vault], opened={vault: 't.cfargotunnel.com'}), ([], ''))
        ours = [r for r in zone.shown() if r[3] == 'melSanKel']
        self.assertEqual(ours, [(home, 'A', HOST, 'melSanKel'), (vault, 'CNAME', 't.cfargotunnel.com', 'melSanKel')])
        self.assertTrue(next(r for r in zone.records if r['name'] == vault)['proxied'])
        number = zone.number
        self.follow(zone, [home, vault], opened={vault: 't.cfargotunnel.com'})
        self.assertEqual(zone.number, number, 'what is right is not written again')

    def test_where_an_open_name_leads(self):
        import base64
        import cli.base as base
        tunnel = '0f0e0d0c-0b0a-4908-8706-050403020100'
        with tempfile.TemporaryDirectory() as folder, patch.object(base, 'ROOT', Path(folder)):
            (Path(folder) / 'cloudflared').mkdir()
            file = Path(folder) / 'cloudflared/.env'
            name = plugins.get('services', 'cloudflared').OPEN
            for token, wanted in ((base64.b64encode(json.dumps({'a': 'account', 't': tunnel, 's': 'x'}).encode()).decode(), tunnel + '.cfargotunnel.com'), ('broken', ''), ('', '')):
                file.write_text(f'TUNNEL_TOKEN={token}\n{name}=vault.{DOMAIN}\n')
                self.assertEqual(way.targets(), {'vault.' + DOMAIN: wanted})

    def test_a_domain_only_for_this_server(self):
        import cli.proxy as proxy
        provider, seen = plugins.get('providers', 'cloudflare'), []
        with patch.object(provider, 'set_address', lambda *what: seen.append(what) or ''), patch.object(provider, 'follow_names', lambda *what: seen.append(what) or (['vault.' + DOMAIN], '')):
            self.assertEqual(proxy._whole_domain(provider, 'SECRET', {}), '')
            self.assertIn('already has a record for vault.' + DOMAIN, proxy._whole_domain(provider, 'SECRET', {'vault.' + DOMAIN: 't'}))
            self.assertIn('its token was not found', proxy._whole_domain(provider, '', {}))
        self.assertEqual(len(seen), 3)
        self.assertEqual(seen[2][3:], (['vault.' + DOMAIN], [], {'vault.' + DOMAIN: 't'}))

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


class Token(unittest.TestCase):
    """Where Nginx Proxy Manager keeps the token: in a file until August 2026, since then only in its database (finding 129)."""
    def read(self, number, file=None, database=None):
        import cli.proxy as proxy
        with tempfile.TemporaryDirectory() as folder:
            tools = Path(folder)
            for name, data in (('file', file), ('database', database)):
                if data is not None:
                    (tools / name).write_bytes(data)
            (tools / 'docker').write_text(f'''#!/bin/sh
case "$*" in
  "exec mlsk-nginx-proxy-manager cat /etc/letsencrypt/credentials/credentials-7") exec cat {tools}/file ;;
  "exec mlsk-nginx-proxy-manager cat /data/database.sqlite") exec cat {tools}/database ;;
esac
exit 1
''')
            (tools / 'docker').chmod(0o755)
            with patch.dict(os.environ, {'PATH': f"{tools}:{os.environ['PATH']}"}):
                return proxy._domain_token(number)

    def database(self, meta, deleted=0):
        import sqlite3
        with contextlib.closing(sqlite3.connect(':memory:')) as made:
            made.execute('CREATE TABLE certificate (id INTEGER PRIMARY KEY, is_deleted INTEGER, meta JSON)')
            made.execute('INSERT INTO certificate VALUES (7, ?, ?)', (deleted, meta))
            made.commit()
            return bytes(made.serialize())

    def test_both_places(self):
        meta = json.dumps({'dns_challenge': True, 'dns_provider': 'cloudflare', 'dns_provider_credentials': 'dns_cloudflare_api_token=SECRET\n'})
        self.assertEqual(self.read(7, file=b'dns_cloudflare_api_token=SECRET\n'), 'SECRET')
        self.assertEqual(self.read(7, database=self.database(meta)), 'SECRET')
        for number, database in ((8, self.database(meta)), (7, self.database(meta, deleted=1)), (7, self.database('{}')), (7, self.database('broken')), (7, b'no database'), (7, None)):
            self.assertEqual(self.read(number, database=database), '')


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
