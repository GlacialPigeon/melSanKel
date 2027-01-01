"""Access from outside through Cloudflare (src/access_ways/cloudflare.py): what is asked, what Cloudflare is told, and what the person sees."""
import contextlib
import io
import json
import os
import sys
import unittest
import urllib.error
import urllib.parse
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
import catalogue
import plugins
from _sample_config import sample_config
from cli import base, proxy, services

way = plugins.get('access_ways', 'cloudflare')
provider = plugins.get('providers', 'cloudflare')
DOMAIN, VAULT, NTFY = 'example.com', 'vault.example.com', 'ntfy.example.com'
APPS = [{'slug': 'vaultwarden', 'name': 'Vaultwarden', 'hostname': VAULT}, {'slug': 'pihole', 'name': 'Pi-hole', 'hostname': 'pihole.example.com'},
        {'slug': 'ntfy', 'name': 'ntfy', 'hostname': NTFY}]


class Reply(io.BytesIO):
    status = 200


class Cloudflare:
    """Answers like the API and remembers what was changed."""
    def __init__(self, records=(), tunnels=(), refuse=''):
        self.records, self.tunnels, self.refuse, self.config, self.changes, self.tokens = [dict(r) for r in records], list(tunnels), refuse, None, [], set()

    def __call__(self, request, timeout=20):
        url = urllib.parse.urlsplit(request.full_url)
        path, query = url.path.split('/client/v4', 1)[1], urllib.parse.parse_qs(url.query)
        body, method = json.loads(request.data) if request.data else None, request.method
        self.tokens.add(request.headers['Authorization'])
        if self.refuse and self.refuse in path:
            raise urllib.error.HTTPError(request.full_url, 403, '', None, None)
        if method != 'GET':
            self.changes.append((method, path))
        return Reply(json.dumps({'success': True, 'result': self.answer(method, path, query, body)}).encode())

    def answer(self, method, path, query, body):
        if path == '/zones':
            return [{'id': 'z1', 'name': DOMAIN, 'status': 'active', 'account': {'id': 'a1'}}] if query['name'] == [DOMAIN] else []
        if path == '/accounts/a1/cfd_tunnel':
            if method == 'POST':
                self.tunnels.append({'id': 't1', **body})
                return self.tunnels[-1]
            return [t for t in self.tunnels if t['name'] == query['name'][0]]
        if path.endswith('/configurations'):
            self.config = body
            return {}
        if path.endswith('/token'):
            return 'TUNNEL-SECRET'
        name = path.rsplit('/', 1)[1]
        if method == 'GET':
            return [r for r in self.records if r['name'] == query['name'][0]]
        self.records = [r for r in self.records if r['id'] != name]
        if method != 'DELETE':
            self.records.append({'id': name if method == 'PUT' else f'new{len(self.records)}', **body})
        return {}


class Tunnel(unittest.TestCase):
    def run_step(self, cloud, typed, tokens=('PERSON-SECRET',), opens=(True, True), apps=APPS, now=(), https=True, in_use=False):
        """(screen, .env of the tunnel, started services, paused)"""
        screen, typed, tokens, opens, env, started = io.StringIO(), list(typed), list(tokens), list(opens), {}, []
        real = way.Account
        with patch.object(base, 'apps', lambda: apps), patch.object(catalogue, 'DOMAIN', DOMAIN), patch.object(way, 'Account', lambda d, t: real(d, t, cloud)), \
                patch.object(base, 'env_update', lambda slug, values: env.setdefault(slug, {}).update(values)), patch.object(services, 'start', started.append), \
                patch.object(way.shared_domain, 'saved', lambda: in_use), patch.object(way, 'opened', lambda: list(now)), patch.object(way, 'leads_to_https', lambda _h: https), \
                patch.object(way, 'wait_until_open', lambda _h: opens.pop(0)), patch('builtins.input', lambda _p='': typed.pop(0)), patch('getpass.getpass', lambda _p: tokens.pop(0)), \
                patch.dict(os.environ, {'COLUMNS': '80', 'NO_COLOR': '1', 'LC_ALL': 'C.UTF-8'}), contextlib.redirect_stdout(screen), contextlib.redirect_stderr(screen):
            try:
                way.step()
                paused = False
            except proxy.interaction.Paused:
                paused = True
        self.assertEqual((typed, tokens), ([], []))
        self.assertNotIn('SECRET', screen.getvalue())
        return screen.getvalue(), env, started, paused

    def test_both_services(self):
        cloud = Cloudflare()
        text, env, started, paused = self.run_step(cloud, ['1 2'])
        self.assertFalse(paused)
        self.assertIn('  Which services do you want to open from outside?\n  You can enter more numbers, for example 1 2.\n\n  [1] Vaultwarden\n  [2] ntfy\n  [3] Pause installation\n', text)
        self.assertIn('''OPEN TO EVERYONE
────────────────

  Everyone on the internet can open the login pages of these services.
  We strongly recommend two-factor authentication. Turn it on here:

    Vaultwarden  Settings, Security, Two-step login
    ntfy         not available

  Now melSanKel connects this server to Cloudflare, so no router ports are
  opened.
  The first token can only change your domain, so this needs a second token.
  melSanKel uses it once and does not save it.

    https://dash.cloudflare.com/profile/api-tokens

  1. Choose Create token, then Start from scratch, then Start with an Account
     policy
''', text)
        self.assertIn('  5. At Token expiration choose 7 days. Leave everything else as it is.\n', text)
        self.assertIn('  Cloudflare may advise you to turn on Bot Fight Mode.\n  Leave it off: it can block the apps on your phone and computer.\n', text)
        self.assertIn('  From the internet     Vaultwarden, ntfy\n  Only in your network  all other services, also when they have the same domain\n', text)
        self.assertNotIn('Always Use HTTPS', text)
        self.assertIn('  ✓ The tunnel to Cloudflare is connected\n  ✓ vault.example.com opens from outside\n  ✓ ntfy.example.com opens from outside\n', text)
        self.assertEqual((env, started), ({'cloudflared': {'TUNNEL_TOKEN': 'TUNNEL-SECRET', 'OPEN_FROM_OUTSIDE': f'{VAULT},{NTFY}'}}, ['cloudflared']))
        rules = cloud.config['config']['ingress']
        self.assertEqual([rule.get('hostname') for rule in rules], [VAULT, NTFY, None])
        self.assertEqual(rules[0], {'hostname': VAULT, 'service': 'https://nginx-proxy-manager:443', 'originRequest': {'originServerName': VAULT}})
        self.assertEqual(rules[-1], {'service': 'http_status:404'}, 'every other name ends here')
        self.assertEqual({(r['name'], r['type'], r['content'], r['proxied'], r['comment']) for r in cloud.records},
                         {(host, 'CNAME', 't1.cfargotunnel.com', True, 'melSanKel') for host in (VAULT, NTFY)})

    def test_a_page_that_browsers_may_call_dangerous(self):
        """Finding 112: with the website of the company in the same domain it is the decision of the person, without a recommendation."""
        told = 'Your website uses the same domain and can get the warning too.'
        text, *_ = self.run_step(Cloudflare(), ['1 2'])
        self.assertNotIn(told, text)
        self.assertIn('If that happens, tell Google that it is a mistake:\n\n    https://search.google.com/search-console\n', text.replace('that it\n  is', 'that it is').replace('is a\n  mistake', 'is a mistake'))
        for answer, wanted in (('1', [VAULT, NTFY]), ('2', [NTFY])):
            text, env, *_ = self.run_step(Cloudflare(), ['1 2', answer], opens=(True,) * len(wanted), in_use=True)
            self.assertIn(told, ' '.join(text.split()))
            self.assertIn('\n  [1] Open it from outside\n  [2] Keep it in your network only\n', text)
            self.assertEqual(env['cloudflared']['OPEN_FROM_OUTSIDE'], ','.join(wanted))
        text, env, *_ = self.run_step(Cloudflare(), ['1', '2', '2'], opens=(True,), in_use=True)
        self.assertIn('Then nothing is open.', text)
        self.assertEqual(env['cloudflared']['OPEN_FROM_OUTSIDE'], NTFY)
        text, env, *_ = self.run_step(Cloudflare(), ['1', '1', '2'], tokens=(), opens=(), now=[NTFY], in_use=True)
        self.assertIn('Nothing was changed.', text)
        self.assertEqual(env, {})
        self.assertNotIn(told, self.run_step(Cloudflare(), ['2', '1'], opens=(True,), now=[VAULT, NTFY], in_use=True)[0], 'it is open already')

    def test_only_what_may_be_open_is_offered(self):
        text, *_ = self.run_step(Cloudflare(), ['1'], opens=(True,), apps=APPS[:2])
        self.assertIn('  [1] Vaultwarden\n  [2] Pause installation\n', text)
        self.assertEqual({m.ID for m in plugins.load('services') if hasattr(m, 'FROM_OUTSIDE')}, {'vaultwarden', 'ntfy', 'paperless', 'nextcloud'}, 'nothing that manages the server')

    def test_an_application_of_the_user(self):
        own = [{'slug': 'gitea', 'name': 'Gitea', 'hostname': 'git.example.com', 'deployment': 'deployed'},
               {'slug': 'draft', 'name': 'Draft', 'hostname': 'draft.example.com', 'deployment': 'prepared'},
               {'slug': 'deep', 'name': 'Deep', 'hostname': 'a.b.example.com', 'deployment': 'deployed'}]
        cloud = Cloudflare()
        text, *_ = self.run_step(cloud, ['3'], opens=(True,), apps=[*APPS, *own])
        self.assertIn('  [2] ntfy\n  [3] Gitea (your own app)\n  [4] Pause installation\n', text)
        self.assertIn('  ! Everybody on the internet can open the login page of Gitea.\n    Turn off open registration in it and use strong passwords.\n', text)
        self.assertEqual([r['name'] for r in cloud.records], ['git.example.com'])

    def test_opening_and_closing_later(self):
        """Found on the Debian VM: choosing one more service would have closed all the others."""
        nextcloud = {'slug': 'nextcloud', 'name': 'Nextcloud', 'hostname': 'nextcloud.example.com'}
        cloud = Cloudflare()
        self.run_step(cloud, ['1 2'])
        text, env, *_ = self.run_step(cloud, ['2 3', '1'], apps=[*APPS, nextcloud], now=(VAULT, NTFY))
        self.assertIn('''  [1] Vaultwarden  open
  [2] ntfy         open
  [3] Nextcloud    closed
  [4] Change nothing

  Which ones do you want to change? An open one is closed, a closed one is
  opened.
  You can enter more numbers, for example 1 2.

''', text)
        self.assertIn('  Close      ntfy\n  Open       Nextcloud\n  Stay open  Vaultwarden\n\n  [1] Yes, continue\n  [2] Choose again\n', text)
        self.assertNotIn('Pause installation', text)
        self.assertIn('Turn it on here:\n\n    Nextcloud  your picture', text)
        self.assertNotIn('Bot Fight Mode', text)
        self.assertNotIn('5 minutes', text, 'not in the installation')
        with patch.dict(os.environ, {'MLSK_ACCESS': '1'}):
            for typed, new in ((['3', '1'], True), (['2', '1'], False)):  # Nextcloud is opened, ntfy is closed
                said, *_ = self.run_step(Cloudflare(), typed, apps=[*APPS, nextcloud], now=(VAULT, NTFY), opens=(True,) * (3 if new else 1))
                self.assertEqual('A device that opened one of these addresses shortly before can need up to 5 minutes.' in ' '.join(said.split()), new)
        self.assertEqual(sorted(r['name'] for r in cloud.records), ['nextcloud.example.com', VAULT])
        self.assertEqual(env['cloudflared']['OPEN_FROM_OUTSIDE'], f'{VAULT},nextcloud.example.com')

    def test_changing_nothing_and_choosing_again(self):
        cloud = Cloudflare()
        text, env, started, paused = self.run_step(cloud, ['1', '2', '3'], tokens=(), now=(VAULT,))
        self.assertEqual((env, started, paused, cloud.changes), ({}, [], False, []))
        self.assertEqual(text.count('Which ones do you want to change?'), 2)

    def test_an_application_that_is_gone_is_closed(self):
        cloud = Cloudflare(records=[{'id': 'g', 'name': 'git.example.com', 'type': 'CNAME', 'content': 'x', 'comment': 'melSanKel'}])
        self.run_step(cloud, ['2', '1'], now=(VAULT, 'git.example.com'))
        self.assertEqual(sorted(r['name'] for r in cloud.records), [NTFY, VAULT])

    def test_http_that_stays_http_is_said(self):
        text, *_ = self.run_step(Cloudflare(), ['1'], opens=(True,), https=False)
        self.assertIn('! An address with http:// does not lead to https:// here: vault.example.com In Cloudflare choose your domain, SSL/TLS, Edge Certificates, '
                      'and turn on Always Use HTTPS.', ' '.join(text.split()))
        self.assertNotIn('Always Use HTTPS', self.run_step(Cloudflare(), ['1'], opens=(True,), https=None)[0])

    def test_where_http_leads(self):
        import domain_address
        import http.client
        for status, location, expected in ((301, 'https://vault.example.com/', True), (200, None, False), (302, '/login', False), (301, 'http://x/', False)):
            reply = unittest.mock.Mock(status=status, getheader=lambda _n, location=location: location)
            with patch.object(domain_address, 'ask', lambda *_: {'192.0.2.200'}), patch.object(http.client, 'HTTPConnection') as connection:
                connection.return_value.getresponse.return_value = reply
                self.assertIs(way.leads_to_https(VAULT), expected)
                self.assertEqual(connection.call_args.args, ('192.0.2.200', 80))
        with patch.object(domain_address, 'ask', lambda *_: None):
            self.assertIsNone(way.leads_to_https(VAULT))
        self.assertIn('return 301 https://$host$request_uri;', proxy.TO_HTTPS)
        self.assertIn('CF_VISITOR', proxy.TO_HTTPS.upper(), 'X-Forwarded-Proto is not reliable through a tunnel')

    def test_a_second_time_closes_what_is_not_chosen_and_makes_no_second_tunnel(self):
        cloud = Cloudflare()
        self.run_step(cloud, ['1 2'])
        cloud.changes.clear()
        self.run_step(cloud, ['1'], opens=(True,))
        self.assertEqual([r['name'] for r in cloud.records], [VAULT])
        self.assertEqual(len(cloud.tunnels), 1)
        self.assertNotIn(('POST', '/accounts/a1/cfd_tunnel'), cloud.changes)

    def test_a_record_of_somebody_else_stays(self):
        theirs = {'id': 'x', 'name': VAULT, 'type': 'CNAME', 'content': 'shop.example.net', 'comment': None}
        cloud = Cloudflare(records=[theirs])
        text, *_, paused = self.run_step(cloud, ['1 2', '2'])
        self.assertIn('Cloudflare already has a record for vault.example.com.', ' '.join(text.split()))
        self.assertTrue(paused)
        self.assertEqual(cloud.records, [theirs])
        self.run_step(cloud, ['2'], opens=(True,))  # Vaultwarden is not chosen: its record is not ours, so it is not deleted either
        self.assertIn(theirs, cloud.records)

    def test_a_token_without_the_permission(self):
        text, env, started, paused = self.run_step(Cloudflare(refuse='cfd_tunnel'), ['1', '2'])
        self.assertIn('✗ This token cannot create a tunnel. Add the permission Account, Cloudflare Tunnel, Edit.', ' '.join(text.split()))
        self.assertIn('  [1] Enter the token again\n  [2] Pause installation\n', text)
        self.assertEqual((env, started, paused), ({}, [], True))
        self.assertIn('This token cannot change example.com', self.run_step(Cloudflare(refuse='dns_records'), ['1', '2'])[0])

    def test_a_name_that_the_certificate_does_not_cover(self):
        with self.assertRaisesRegex(provider.Problem, 'does not cover vault.lab.example.com, only names such as vault.example.com'):
            way.Account('lab.example.com', 'x', Cloudflare())

    def test_it_does_not_open_yet(self):
        text, *_, paused = self.run_step(Cloudflare(), ['1', '1', '2'], opens=(False, False))
        self.assertEqual(text.count('does not open from outside yet'), 2)
        self.assertFalse(paused)

    def test_the_look_from_outside_does_not_ask_this_server(self):
        import domain_address
        import pinned_https
        asked = []
        with patch.object(domain_address, 'ask', lambda server, host: {'192.0.2.200'}), \
                patch.object(pinned_https, 'request', lambda url, address: asked.append((url, address)) or (200, '')):
            self.assertTrue(way.opens(VAULT))
        self.assertEqual(asked, [('https://vault.example.com/', '192.0.2.200')])
        with patch.object(domain_address, 'ask', lambda *_: None):
            self.assertFalse(way.opens(VAULT))

    def test_the_container_is_there_only_when_it_is_chosen(self):
        config = sample_config()
        config['domain'] = {'name': DOMAIN, 'provider': 'cloudflare'}
        self.addCleanup(catalogue.configure, sample_config())
        for outside, there in (('none', False), ('tailscale', False), ('cloudflare', True), ('cloudflare,tailscale', True)):
            config['access'] = {'outside': outside}
            catalogue.configure(config)
            app = next((a for a in catalogue.selected_apps() if a.slug == 'cloudflared'), None)
            self.assertEqual(app is not None, there, outside)
        service = app.compose['services']['app']
        self.assertNotIn('ports', service)
        self.assertEqual(service['environment']['TUNNEL_TOKEN'], '${TUNNEL_TOKEN}')
        self.assertNotIn('TOKEN', ' '.join(service['command']), 'the token is not in the list of processes')
        self.assertIn('ready', service['healthcheck']['test'])
        module = plugins.get('services', 'cloudflared')
        self.assertIsNone(module.not_ready({'TUNNEL_TOKEN': 'x'}))
        self.assertEqual(module.not_ready({'TUNNEL_TOKEN': ''})[1], 'mlsk access')

    def test_what_stays_after_an_uninstall(self):
        import uninstall
        self.assertEqual(uninstall._ways_removal({'access': {'outside': 'cloudflare'}, 'domain': {'name': DOMAIN}}),
                         [('Cloudflare', 'delete the tunnel melSanKel example.com and the records that lead to it')])


if __name__ == '__main__':
    unittest.main()
