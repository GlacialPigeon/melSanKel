"""The device side of the reading commands: logs without secrets, sizes, the network, Pi-hole and WUD calls (5.1)."""
from __future__ import annotations

import io
import json
import sys
import unittest
import urllib.error
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'src')]
import bot_device as device
import wud_api


class Logs(unittest.TestCase):
    def test_secrets_and_colours_are_gone(self):
        text, cut = device.trim_logs('\x1b[32mok\x1b[0m\nlogin password=hunter2hunter2\nBearer abcdefghijklmnopqrstuvwxyz0123456789\nAGE-SECRET-KEY-1QQQQQQQQQQQ')
        self.assertFalse(cut)
        for secret in ('hunter2hunter2', 'abcdefghijklmnopqrstuvwxyz0123456789', 'AGE-SECRET-KEY-1QQQQQQQQQQQ', '\x1b'):
            self.assertNotIn(secret, text)
        self.assertIn('<redacted>', text)

    def test_only_the_end_is_kept_and_it_starts_on_a_line(self):
        lines = [f'line {n:04d}' for n in range(4000)]
        text, cut = device.trim_logs('\n'.join(lines))
        self.assertTrue(cut)
        self.assertLessEqual(len(text), device.LOG_LIMIT)
        self.assertTrue(text.startswith('line '))
        self.assertTrue(text.endswith('line 3999'))

    def test_empty(self):
        self.assertEqual(device.trim_logs(''), ('', False))


class Sizes(unittest.TestCase):
    def test_from_the_record_of_the_last_backup(self):
        record = {'groups': [{'name': 'core', 'slugs': ['pihole'], 'size': 100, 'stopped_s': 60}, {'name': 'app:blog', 'slugs': ['blog'], 'size': 200, 'stopped_s': 90}]}
        self.assertEqual(device.backup_sizes(record), [('the core', 100, 60), ('blog', 200, 90)])

    def test_an_old_record_has_no_parts(self):
        self.assertEqual(device.backup_sizes({'stopped_s': 5}), [])
        self.assertEqual(device.backup_sizes({}), [])


class FakeHost:
    def __init__(self, code=0, out=''):
        self.code, self.out = code, out

    def server_ip(self):
        return '192.0.2.20'

    def domain(self):
        return 'lab.example.org'

    def uses(self, way):
        return way == 'tailscale'

    def run(self, args, timeout=20):
        return self.code, self.out


class Net(unittest.TestCase):
    def test_running(self):
        facts = device.net_facts(FakeHost(0, json.dumps({'BackendState': 'Running', 'Self': {'TailscaleIPs': ['100.64.0.7', 'fd7a::1']}})))
        self.assertEqual(facts, {'ip': '192.0.2.20', 'domain': 'lab.example.org', 'tailscale': 'Running', 'tailscale_ips': ['100.64.0.7']})

    def test_not_installed_and_not_answering(self):
        self.assertEqual(device.net_facts(FakeHost(127))['tailscale'], 'not installed')
        self.assertEqual(device.net_facts(FakeHost(1, 'garbage'))['tailscale'], 'not answering')


class Opener:
    """A fake of urllib's opener for Pi-hole and WUD."""

    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def open(self, request, timeout=0):
        self.calls.append((request.get_method(), request.full_url, dict(request.header_items())))
        answer = self.answers[(request.get_method(), request.full_url.split('/api', 1)[1])]
        if isinstance(answer, int):
            raise urllib.error.HTTPError(request.full_url, answer, 'x', {}, io.BytesIO(b''))
        return io.BytesIO(json.dumps(answer).encode())


SUMMARY = {'queries': {'total': 1234, 'blocked': 321, 'percent_blocked': 26.01}, 'clients': {'active': 5}, 'gravity': {'domains_being_blocked': 99999}}


class Pihole(unittest.TestCase):
    def test_statistics_and_the_session_is_closed(self):
        opener = Opener({('POST', '/auth'): {'session': {'sid': 'abc', 'valid': True}}, ('GET', '/stats/summary'): SUMMARY, ('DELETE', '/auth'): {}})
        stats = device.pihole_stats('172.18.0.5:80', 'secret', opener)
        self.assertEqual(stats, {'total': 1234, 'blocked': 321, 'percent': 26.01, 'clients': 5, 'blocklist': 99999})
        self.assertEqual([c[0] for c in opener.calls], ['POST', 'GET', 'DELETE'])
        self.assertEqual(opener.calls[1][2].get('Sid'), 'abc')

    def test_blocking_is_read_and_changed(self):
        def opener(answer):
            return Opener({('POST', '/auth'): {'session': {'sid': 's'}}, ('GET', '/dns/blocking'): answer, ('POST', '/dns/blocking'): answer, ('DELETE', '/auth'): {}})
        self.assertEqual(device.pihole_blocking('x:80', 'p', opener({'blocking': 'enabled', 'timer': None})), {'on': True, 'left': None})
        used = opener({'blocking': 'disabled', 'timer': 300})
        self.assertEqual(device.pihole_blocking('x:80', 'p', used, change=(False, 300)), {'on': False, 'left': 300.0})
        self.assertEqual([call[0] for call in used.calls], ['POST', 'POST', 'DELETE'])
        with self.assertRaises(device.PiholeError):
            device.pihole_blocking('x:80', 'p', opener({'blocking': 'failed'}))

    def test_what_was_blocked_and_what_is_allowed(self):
        def opener(answers):
            return Opener({('POST', '/auth'): {'session': {'sid': 's'}}, ('DELETE', '/auth'): {}, **answers})
        found = device.pihole_blocked('x:80', 'p', opener({('GET', '/stats/recent_blocked?count=200'): {'blocked': ['a.example', 'b.example', 'a.example', 'hidden']}}))
        self.assertEqual(found, ['a.example', 'b.example'])
        for rows, added in (([], True), ([{'domain': 'b.example', 'enabled': True}], True), ([{'domain': 'a.example', 'enabled': False}], True),
                            ([{'domain': 'a.example', 'enabled': True}], False)):
            used = opener({('GET', '/domains/allow/exact'): {'domains': rows}, ('PUT', '/domains/allow/exact/a.example'): {}})
            self.assertIs(device.pihole_allow('x:80', 'p', 'a.example', used), added)
            self.assertEqual([call[0] for call in used.calls], ['POST', 'GET', *(['PUT'] if added else []), 'DELETE'])
        with self.assertRaises(device.PiholeError):
            device.pihole_allow('x:80', 'p', 'a.example', opener({('GET', '/domains/allow/exact'): {'domains': []}, ('PUT', '/domains/allow/exact/a.example'): 400}))

    def test_the_password_is_never_in_an_error(self):
        opener = Opener({('POST', '/auth'): {'session': {'valid': False}}})
        with self.assertRaises(device.PiholeError) as caught:
            device.pihole_stats('x:80', 'secret-password', opener)
        self.assertNotIn('secret-password', str(caught.exception))

    def test_http_error_and_no_address(self):
        with self.assertRaises(device.PiholeError):
            device.pihole_stats('x:80', 'p', Opener({('POST', '/auth'): 500}))
        with self.assertRaises(device.PiholeError):
            device.pihole_stats('', 'p')

    def test_an_unexpected_summary(self):
        opener = Opener({('POST', '/auth'): {'session': {'sid': 's'}}, ('GET', '/stats/summary'): {'queries': {}}, ('DELETE', '/auth'): {}})
        with self.assertRaises(device.PiholeError):
            device.pihole_stats('x:80', 'p', opener)


class Wud(unittest.TestCase):
    def test_check_now_posts_to_the_watch_route(self):
        opener = Opener({('POST', '/containers/watch'): {}})
        wud_api.check_now('172.18.0.9:3000', 'admin', 'pw', opener)
        method, url, headers = opener.calls[0]
        self.assertEqual((method, url), ('POST', 'http://172.18.0.9:3000/api/containers/watch'))
        self.assertTrue(headers['Authorization'].startswith('Basic '))

    def test_a_refusal_has_a_readable_reason(self):
        with self.assertRaises(wud_api.WudError) as caught:
            wud_api.check_now('x:3000', 'a', 'p', Opener({('POST', '/containers/watch'): 404}))
        self.assertIn('HTTP 404', str(caught.exception))


class RecentLines(unittest.TestCase):
    def test_one_container_has_no_name_and_its_own_stamp_becomes_the_time(self):
        raw = """mlsk-mailpit  | 2026-12-25T18:21:10.1Z time="2026/12/25 19:21:10" level=info msg="[smtpd] starting on 0.0.0.0:1025 (no encryption)"
mlsk-mailpit  | 2026-12-25T18:21:11.1Z time="2026/12/24 19:22:10" level=warning msg="a \\"quoted\\" word" code=5
mlsk-mailpit  | 2026-12-25T18:21:12.1Z [db] got terminated signal, shutting down
"""
        self.assertEqual(device.recent_lines(raw, '2026-12-25'), """19:21 [smtpd] starting on 0.0.0.0:1025 (no encryption)
2026-12-24 19:22 warning: a "quoted" word code=5
[db] got terminated signal, shutting down""")

    def test_several_containers_are_named_and_put_in_order(self):
        raw = """mlsk-beszel        | 2026-12-25T18:00:02Z third
mlsk-beszel        | 2026-12-25T18:00:00Z first
mlsk-beszel-agent  | 2026-12-25T18:00:01Z second
mlsk-beszel-agent  | 2026-12-25T18:00:03Z 
"""
        self.assertEqual(device.recent_lines(raw, 'x').splitlines(), ['beszel: first', 'beszel-agent: second', 'beszel: third'])

    def test_only_the_newest(self):
        raw = '\n'.join(f'mlsk-x  | 2026-12-25T18:{minute:02}:00Z line {minute}' for minute in range(59))
        self.assertEqual(device.recent_lines(raw, 'x').splitlines(), [f'line {minute}' for minute in range(39, 59)])
        self.assertEqual(device.recent_lines('', 'x'), '')
        self.assertEqual(device.recent_lines('no container here', 'x'), 'no container here')


if __name__ == '__main__':
    unittest.main()
