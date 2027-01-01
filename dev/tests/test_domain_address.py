"""The domain leads to this server: the DNS answers, the records at the provider, and what the person sees in step 5."""
import contextlib
import io
import json
import os
import struct
import sys
import unittest
import urllib.error
import urllib.parse
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
import domain_address as d
import plugins
from cli import base as cli_base

cli_base.require_ready = lambda: None
from cli import proxy
letsencrypt = plugins.get('certificate_ways', 'letsencrypt')

HOST, ROUTER, DOMAIN = '192.0.2.20', '192.0.2.1', 'example.com'
cloudflare, duckdns = plugins.get('providers', 'cloudflare'), plugins.get('providers', 'duckdns')


def packet(identifier, addresses=(), code=0, flags=0x8180):
    question = b'\x07example\x03com\x00' + struct.pack('!HH', 1, 1)
    answers = b''.join(b'\xc0\x0c' + struct.pack('!HHIH', 1, 1, 60, 4) + bytes(map(int, a.split('.'))) for a in addresses)
    return struct.pack('!HHHHHH', identifier, flags | code, 1, len(addresses), 0, 0) + question + answers


class Answers(unittest.TestCase):
    def test_reading(self):
        self.assertEqual(d.read(packet(7, [HOST, '192.0.2.21']), 7), {HOST, '192.0.2.21'})
        for code in (0, 2, 3, 5):  # nothing, SERVFAIL, NXDOMAIN, REFUSED
            self.assertEqual(d.read(packet(7, code=code), 7), set(), code)

    def test_what_is_not_an_answer(self):
        for data in (b'', b'\x00' * 5, packet(8, [HOST]), packet(7, [HOST], flags=0x0100), packet(7, [HOST])[:-3]):
            self.assertIsNone(d.read(data, 7), data)

    def state(self, public, *near):
        table = {**dict.fromkeys(d.PUBLIC, public), **{f'192.0.2.{n}': found for n, found in enumerate(near, 1)}}
        return d.state(DOMAIN, HOST, [f'192.0.2.{n}' for n in range(1, len(near) + 1)], asker=lambda server, _name: table.get(server))

    def test_the_state(self):
        for public, near, wanted in (({HOST}, [{HOST}], 'ok'), ({HOST}, [set()], 'blocked'), ({HOST}, [{'0.0.0.0'}], 'blocked'),
                                     ({HOST}, [set(), {HOST}], 'ok'), (set(), [set()], 'missing'), ({'192.0.2.99'}, [{'192.0.2.99'}], 'missing'),
                                     (None, [{HOST}], 'ok'), (None, [set()], 'unknown'), (None, [None], 'unknown'), ({HOST}, [None], 'unknown')):
            self.assertEqual(self.state(public, *near), wanted, (public, near))

    def test_the_server_itself_is_no_proof(self):
        """Pi-hole on this server knows the name in any case; the phones ask the router."""
        self.assertEqual(d.state(DOMAIN, HOST, [HOST], asker=lambda _s, _n: {HOST}), 'unknown')

    def test_only_a_missing_record_is_waited_for(self):
        slept = []
        for states, pauses in ((['blocked'], 0), (['missing', 'missing', 'ok'], 2), (['missing'], d.WAIT // d.PAUSE)):
            slept.clear()
            with patch.object(d, 'look', lambda *_a, _left=states, **_k: (_left.pop(0) if len(_left) > 1 else _left[0], 'x')):
                self.assertEqual(d.wait(DOMAIN, HOST, [], sleep=slept.append), (states[-1], 'x'))
            self.assertEqual(len(slept), pauses)

    def test_a_router_that_remembers_that_the_name_was_not_there(self):
        """Finding 97: in a domain that is in use the names are always the same, so the router must not be asked too early."""
        import shared_domain
        names = [f'{name}.{DOMAIN}' for name in ('beszel', 'proxy', 'vault')]
        for asked_before, spread, wanted in ((0, 2, ('ok', f'proxy.{DOMAIN}')), (1, 0, ('ok', f'beszel.{DOMAIN}'))):
            turn, memory = [0], {f'proxy.{DOMAIN}': set()} if asked_before else {}

            def asker(server, name):
                if server == ROUTER:
                    return memory.setdefault(name, {HOST} if turn[0] >= spread else set())
                return {HOST} if turn[0] >= spread else set()
            with patch.object(shared_domain, 'saved', lambda: True), patch.object(shared_domain, 'names_now', lambda: names):
                self.assertEqual(d.wait(DOMAIN, HOST, [ROUTER], asker=asker, sleep=lambda _: turn.__setitem__(0, turn[0] + 1)), wanted)
                self.assertEqual(d.look(DOMAIN, HOST, [ROUTER], asker=lambda server, _: set() if server == ROUTER else {HOST}), ('blocked', f'proxy.{DOMAIN}'))

    def test_one_server_outside_may_still_say_no(self):
        self.assertEqual(d.look(DOMAIN, HOST, [ROUTER], asker=lambda server, _: set() if server == d.PUBLIC[0] else {HOST})[0], 'ok')

    def test_every_question_uses_a_new_name(self):
        self.assertNotEqual(d.new_name(DOMAIN), d.new_name(DOMAIN))
        self.assertTrue(d.new_name(DOMAIN).endswith('.' + DOMAIN))


class Reply(io.BytesIO):
    status = 200


class DuckDns(unittest.TestCase):
    def set(self, answer):
        asked = []

        def opener(address, timeout):
            asked.append(urllib.parse.parse_qs(urllib.parse.urlsplit(address).query))
            if isinstance(answer, Exception):
                raise answer
            return Reply(answer)
        return duckdns.set_address('mylab.duckdns.org', HOST, 'SECRET', opener), asked

    def test_the_request_and_the_answers(self):
        self.assertEqual(self.set(b'OK'), ('', [{'domains': ['mylab'], 'token': ['SECRET'], 'ip': [HOST]}]))
        self.assertEqual(self.set(b'KO')[0], 'DuckDNS did not accept this token for mylab.duckdns.org.')
        said = self.set(OSError('https://www.duckdns.org/update?token=SECRET'))[0]
        self.assertEqual(said, 'DuckDNS does not answer. Check the internet connection.')


class Cloudflare(unittest.TestCase):
    def setUp(self):
        self.records, self.changes, self.refuse = {}, [], 0

    def opener(self, request, timeout):
        url = urllib.parse.urlsplit(request.full_url)
        query = urllib.parse.parse_qs(url.query)
        if url.path.endswith('/zones'):
            found = [{'id': 'z1', 'status': 'active'}] if query['name'] == [DOMAIN] else []
            return Reply(json.dumps({'result': found}).encode())
        if request.method == 'GET':
            return Reply(json.dumps({'result': self.records.get(query['name'][0], [])}).encode())
        if self.refuse:
            raise urllib.error.HTTPError(request.full_url, self.refuse, '', None, None)
        body = json.loads(request.data)
        self.changes.append((request.method, url.path.rsplit('/zones/z1/', 1)[1], body['name'], body['content'], body['proxied'], body['comment']))
        return Reply(b'{"result": {}}')

    def set(self, domain=DOMAIN):
        return cloudflare.set_address(domain, HOST, 'SECRET', self.opener)

    def test_new_records_never_go_through_the_proxy(self):
        self.assertEqual(self.set(), '')
        self.assertEqual(self.changes, [('POST', 'dns_records', DOMAIN, HOST, False, 'melSanKel'), ('POST', 'dns_records', '*.' + DOMAIN, HOST, False, 'melSanKel')])

    def test_a_name_below_the_domain(self):
        self.assertEqual(self.set('lab.example.com'), '')
        self.assertEqual([change[2] for change in self.changes], ['lab.example.com', '*.lab.example.com'])

    def test_what_is_right_already_stays_and_ours_is_changed(self):
        self.records = {DOMAIN: [{'id': 'a', 'type': 'A', 'content': HOST, 'proxied': False, 'comment': None}, ],
                        '*.' + DOMAIN: [{'id': 'b', 'type': 'A', 'content': '192.0.2.9', 'proxied': False, 'comment': 'melSanKel'}]}
        self.assertEqual(self.set(), '')
        self.assertEqual([change[:3] for change in self.changes], [('PUT', 'dns_records/b', '*.' + DOMAIN)])

    def test_a_record_of_somebody_else_is_never_changed(self):
        self.records = {'*.' + DOMAIN: [{'id': 'b', 'type': 'CNAME', 'content': 'shop.example.net', 'proxied': True}]}
        self.assertEqual(self.set(), 'Cloudflare already has a record for *.example.com. If you do not need it, delete it there: DNS, Records.')
        self.assertEqual(self.changes, [], 'nothing is changed halfway')

    def test_mail_records_are_not_in_the_way(self):
        self.records = {DOMAIN: [{'id': 'm', 'type': 'MX', 'content': 'mail.example.net'}, {'id': 't', 'type': 'TXT', 'content': 'x'}]}
        self.assertEqual(self.set(), '')
        self.assertEqual([change[0] for change in self.changes], ['POST', 'POST'])

    def test_refusals(self):
        for code, said in ((403, 'This token cannot change example.com.'), (500, 'Cloudflare did not save the record for example.com.')):
            self.refuse = code
            self.assertIn(said, self.set())


class StepFive(unittest.TestCase):
    def leads(self, states, typed, in_use=False):
        screen = io.StringIO()
        states, typed = list(states), list(typed)
        with patch.object(letsencrypt.catalogue, 'DOMAIN', DOMAIN), patch.object(letsencrypt.catalogue, 'HOST', HOST), patch.object(letsencrypt.catalogue, 'ROUTER', ROUTER), \
                patch.object(d, 'wait', lambda *_a, **_k: (states.pop(0), 'proxy.example.com')), patch.object(letsencrypt.shared_domain, 'saved', lambda: in_use), patch('builtins.input', lambda _p='': typed.pop(0)), \
                patch.dict(os.environ, {'COLUMNS': '80', 'LC_ALL': 'C.UTF-8', 'NO_COLOR': '1'}), contextlib.redirect_stdout(screen):
            try:
                letsencrypt._leads_here()
                paused = False
            except proxy.interaction.Paused:
                paused = True
        self.assertEqual((states, typed), ([], []), 'everything was asked and answered')
        self.assertTrue(all(len(line) <= 80 for line in screen.getvalue().splitlines()), screen.getvalue())
        return ' '.join(screen.getvalue().split()), paused

    def test_it_leads_here(self):
        text, paused = self.leads(['ok'], [])
        self.assertIn('✓ Checked with the DNS of your network: example.com leads to 192.0.2.20', text)
        self.assertFalse(paused)

    def test_a_router_that_holds_the_answer_back(self):
        text, _ = self.leads(['blocked', 'ok'], ['1'])
        self.assertIn('✗ Your router does not pass on the address of example.com Many routers block names that lead to a device at home (DNS rebind '
                      'protection). In the router, add example.com to the exceptions. [1] Done, check it [2] My router cannot do this [3] Pause installation', text)
        self.assertIn('✓ Checked with the DNS of your network: example.com leads to', text)

    def test_a_domain_that_is_in_use_names_what_was_tried(self):
        text, _ = self.leads(['blocked', 'ok'], ['1'], in_use=True)
        self.assertIn('✗ Your router does not pass on the address of proxy.example.com', text)
        self.assertIn('In the router, add example.com to the exceptions.', text)
        self.assertIn('✓ Checked with the DNS of your network: proxy.example.com leads to', text)

    def test_a_router_that_cannot_do_it(self):
        text, paused = self.leads(['blocked'], ['2'])
        self.assertTrue(text.endswith('Then set the DNS server of your computer and phones to 192.0.2.20.'), text)
        self.assertFalse(paused)

    def test_a_record_that_is_not_there_yet(self):
        self.assertTrue(self.leads(['missing'], ['2'])[1])
        self.assertFalse(self.leads(['missing', 'ok'], ['1'])[1])

    def test_what_cannot_be_checked_does_not_stop(self):
        text, paused = self.leads(['unknown'], [])
        self.assertIn('could not be checked', text)
        self.assertFalse(paused)


if __name__ == '__main__':
    unittest.main()
