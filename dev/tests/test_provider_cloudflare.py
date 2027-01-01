#!/usr/bin/env python3
"""Cloudflare as the domain provider: which domains, the check of the token before the certificate, the screens. No network."""
import contextlib
import io
import json
import os
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
import catalogue
import plugins
import setup_config
from _sample_config import sample_config
from cli import base as cli_base

with patch.object(cli_base, 'load_setup', side_effect=lambda: sample_config()):
    cli_base.apply_runtime()
from cli import proxy
import domain_address

cloudflare = plugins.get('providers', 'cloudflare')
TOKEN = 'cf-SECRET-VALUE'


def cloud(zones, *, records=200, status=200):
    """A pretended Cloudflare: {zone name: status}. Remembers what was asked."""
    asked = []

    def opener(request, timeout=None):
        asked.append((request.get_method(), request.full_url))
        assert request.headers['Authorization'] == 'Bearer ' + TOKEN and TOKEN not in request.full_url
        code = records if '/dns_records' in request.full_url else status
        if code != 200:
            raise urllib.error.HTTPError(request.full_url, code, 'no', {}, io.BytesIO(b'{}'))
        name = request.full_url.partition('name=')[2]
        found = [{'id': 'z1', 'status': zones[name]}] if name in zones else []
        answer = io.BytesIO(json.dumps({'success': True, 'result': found}).encode())
        answer.status = 200
        return answer
    opener.asked = asked
    return opener


class Domains(unittest.TestCase):
    def test_own_domains(self):
        for name in ('example.com', 'lab.example.com', 'my-firm.si', 'xn--bcher-kva.example.org', 'a.co.uk', '123456.xyz'):
            self.assertTrue(cloudflare.domain_ok(name), name)

    def test_refused(self):
        for name in ('com', 'server.local', 'nas.lan', 'x.internal', 'mylab.duckdns.org', '192.168.1.8', '-a.com', 'a-.com', 'a..com', 'a_b.com',
                     '*.example.com', 'https://example.com', 'example.com/x', 'a' * 64 + '.com', '.'.join(['a' * 60] * 4) + '.com'):
            self.assertFalse(cloudflare.domain_ok(name), name)


class Token(unittest.TestCase):
    def problem(self, opener, domain='example.com', token=TOKEN):
        return cloudflare.token_problem(token, domain, opener)

    def test_good(self):
        opener = cloud({'example.com': 'active'})
        self.assertEqual(self.problem(opener), '')
        self.assertTrue(all(method == 'GET' for method, _ in opener.asked), 'the check only reads')

    def test_a_name_below_the_domain_finds_the_domain(self):
        self.assertEqual(self.problem(cloud({'example.com': 'active'}), 'pi.lab.example.com'), '')

    def test_refused_token(self):
        for code in (400, 401, 403):
            self.assertEqual(self.problem(cloud({}, status=code)), 'Cloudflare did not accept this token. Copy it again or create a new one.')

    def test_token_of_another_domain(self):
        text = 'This token cannot change example.com. Create one for this domain.'
        self.assertEqual(self.problem(cloud({'other.com': 'active'})), text)
        self.assertEqual(self.problem(cloud({'example.com': 'active'}, records=403)), text)

    def test_not_active_yet(self):
        self.assertEqual(self.problem(cloud({'example.com': 'pending'})), 'example.com is not active in Cloudflare yet. Check the nameservers at your registrar.')

    def test_a_token_that_cannot_be_sent(self):
        for token in ('with space', 'č-token', 'a\tb'):
            self.assertIn('did not accept', self.problem(cloud({}), token=token))

    def test_no_answer_is_not_blamed_on_the_token(self):
        def away(*_a, **_k):
            raise urllib.error.URLError('no route')

        def page(*_a, **_k):
            answer = io.BytesIO(b'<html>')
            answer.status = 200
            return answer
        for opener in (away, page, cloud({}, status=500), cloud({}, status=429)):
            self.assertEqual(self.problem(opener), '')


class Certbot(unittest.TestCase):
    def test_reasons(self):
        why = cloudflare.failure_reason
        self.assertIn('did not accept', why('Error determining zone_id: 9109 Invalid access token.', 'example.com'))
        self.assertIn('did not accept', why('Error determining zone_id: 6003 Invalid request headers.', 'example.com'))
        self.assertIn('cannot change example.com', why('Unable to determine zone_id for example.com using zone names', 'example.com'))


class Screens(unittest.TestCase):
    def test_choice_of_the_provider(self):
        class Progress:
            def menu(self, _key, labels, question, notes, values):
                setup_config._menu(labels, question, notes)
                return str(values.index('cloudflare') + 1)
        screen = io.StringIO()
        with contextlib.redirect_stdout(screen), patch.dict(os.environ, {'COLUMNS': '80', 'NO_COLOR': '1'}), \
                patch.object(setup_config, 'choose_number', return_value='1'):
            self.assertEqual(setup_config._choose_provider(Progress()).ID, 'cloudflare')
        self.assertEqual(screen.getvalue().rstrip('\n'), '''  Which service holds your domain name?

  [1] Cloudflare
      Your own domain. Needed if you want to reach services from outside without
      a VPN.
  [2] DuckDNS
      A name such as mylab.duckdns.org.
  [3] No domain, only this network
      No account needed. You install a certificate on every device.
      Every device must use this server for DNS.''')

    def certificate(self, problems, tokens, typed, leads=('ok',)):
        """Runs the step with a pretended proxy. Returns the screen and the tokens that reached it."""
        sent, certs, screen, leads = [], [], io.StringIO(), list(leads)

        class Client:
            def authenticate(self):
                pass

            def request(self, _path, data=None, timeout=40):
                if data is None:
                    return certs
                sent.append(data['meta']['dns_provider_credentials'])
                certs.append({'provider': 'letsencrypt', 'domain_names': [cli_base.WILDCARD], 'expires_on': '2099-01-01T00:00:00Z', 'id': 1})
                return certs[0]
        import answers
        with patch.object(proxy, 'Npm', Client), patch.object(catalogue, 'PROVIDER', 'cloudflare'), patch.object(catalogue, 'DOMAIN', 'example.com'), \
                patch.object(cloudflare, 'token_problem', lambda _t, _d: problems.pop(0)), patch.object(cloudflare, 'set_address', lambda *_a: ''), \
                patch.object(domain_address, 'look', lambda domain, *_a, **_k: (leads.pop(0) if len(leads) > 1 else leads[0], domain)), patch.object(domain_address, 'PAUSE', 90), patch.object(domain_address.time, 'sleep', lambda _s: None), patch.object(answers, 'lookup', lambda *_a, **_k: None), \
                patch('getpass.getpass', lambda _p: tokens.pop(0)), patch('builtins.input', lambda _p='': typed.pop(0)), \
                patch.dict(os.environ, {'COLUMNS': '80', 'LC_ALL': 'C.UTF-8', 'NO_COLOR': '1'}), \
                contextlib.redirect_stdout(screen), contextlib.redirect_stderr(screen):
            proxy.domain_cert()
        return screen.getvalue(), sent

    def test_a_wrong_token_is_asked_again_without_a_request(self):
        text, sent = self.certificate(['This token cannot change example.com. Create one for this domain.', ''], ['WRONG', 'RIGHT'], ['1'])
        self.assertEqual(sent, ['dns_cloudflare_api_token=RIGHT\n'])
        self.assertIn('This token cannot change example.com', text)
        self.assertNotIn('Full log', text)
        self.assertNotIn('WRONG', text)
        self.assertNotIn('RIGHT', text)
        self.assertIn('  1. Choose Create token, then the template "Edit zone DNS"\n', text)
        self.assertLess(text.index('https://dash.cloudflare.com/profile/api-tokens'), text.index('1. Choose Create token'))
        self.assertLessEqual(max(map(len, text.splitlines())), 90)


if __name__ == '__main__':
    unittest.main()
