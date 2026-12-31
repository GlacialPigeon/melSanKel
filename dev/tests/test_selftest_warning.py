#!/usr/bin/env python3
"""An open warning of the host checks is a WARNING in the selftest; only a critical one is a FAIL."""
import io
import sys
import types
import unittest
from contextlib import nullcontext, redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
import backup_manager
import selftest
import watch


def state(**checks):
    return {'last_run': 1000, 'checks': {key: {'state': value} for key, value in checks.items()}}


class HostWarnings(unittest.TestCase):
    def results(self, **checks):
        ctx = types.SimpleNamespace(stacks=Path('/nowhere'), clock=lambda: 1060)
        with patch.object(watch, 'load_state', lambda _: state(**checks)):
            return [(r.name, r.status, r.detail) for r in selftest.host_check(ctx)]

    def test_levels(self):
        self.assertEqual(self.results(temperature='ok')[1][1], 'PASS')
        name, status, detail = self.results(temperature='warning')[1]
        self.assertEqual(status, 'WARNING')
        self.assertEqual(detail, 'the server is running hot. See: mlsk watch')
        self.assertEqual(self.results(temperature='critical')[1][1], 'FAIL')

    def test_critical_and_warning_are_separate_rows(self):
        rows = self.results(temperature='warning', disk='critical')
        self.assertEqual([row[1] for row in rows], ['PASS', 'FAIL', 'WARNING'])
        self.assertEqual([row[2] for row in rows[1:]], ['the disk is almost full. See: mlsk watch', 'the server is running hot. See: mlsk watch'])

    def test_an_alert_is_a_sentence_and_not_a_key(self):
        self.assertEqual(watch.alert_title('backup-copy', 'warning'), 'a backup copy is not whole')
        self.assertEqual(watch.alert_title('smart-sda', 'critical'), 'a disk is failing')
        self.assertEqual(watch.alert_title('tailscale-key', 'warning'), 'The Tailscale key expires soon'.replace('The', 'the'))
        self.assertEqual(watch.alert_title('tailscale', 'critical'), 'Tailscale is not running')
        self.assertEqual(watch.alert_title('of-a-plugin', 'critical'), 'a check needs attention')
        for text in watch.TEXT.values():
            self.assertTrue(text[0] and text[1])
        two = self.results(**{'disk-system': 'critical', 'disk-data': 'critical', 'units': 'critical'})[1][2]
        self.assertEqual(two, 'the disk is almost full; an important system service failed. See: mlsk watch')
        found = [selftest.Result(*row) for row in (('Host', 'timer', 'PASS', 'ran just now', 'every 5 minutes'),
                                                   ('Host', 'checks', *self.results(units='critical')[1][1:]))]
        shown = self.run_main(found=found)[1]
        self.assertIn('\n  ✗ Checks: an important system service failed. See which one with: mlsk watch\n', shown)
        self.assertIn('    ✓ Checks  every 5 minutes\n', shown)

    def test_every_alert_has_a_line_of_its_own(self):
        ctx = types.SimpleNamespace(stacks=Path('/nowhere'), clock=lambda: 1060)
        with patch.object(watch, 'load_state', lambda _: state(heat='warning', temperature='warning')):
            found = selftest.host_check(ctx)
        shown = self.run_main(found=found)[1]
        self.assertIn("""
  ! Checks  the server was slowed down by heat
            the server is running hot
            See: mlsk watch
""", shown)

    def run_main(self, *statuses, found=None, options=()):
        found = found or [selftest.Result('Host', 'checks', status, 'detail') for status in statuses]
        out = io.StringIO()
        with patch.object(backup_manager, 'operation_lock', lambda **_: nullcontext()), patch.object(selftest.Context, 'live', lambda: None), \
                patch.object(selftest, 'run_checks', lambda *_, **__: found), redirect_stdout(out), \
                patch.dict('os.environ', {'LC_ALL': 'C.UTF-8', 'COLUMNS': '80'}):
            code = selftest.main(list(options))
        return code, out.getvalue(), selftest.render_plain(found)

    def test_summary_and_exit_code(self):
        code, shown, plain = self.run_main('PASS', 'WARNING')
        self.assertEqual(code, 0)
        self.assertIn('1 passed, 1 warning, 0 failed.', shown)
        self.assertIn('1 passed, 1 warning, 0 failed.', plain)
        self.assertIn('1 passed, 2 warnings, 0 failed.', self.run_main('PASS', 'WARNING', 'WARNING')[1])
        code, shown, _ = self.run_main('PASS', 'FAIL')
        self.assertEqual(code, 1)
        self.assertIn('1 passed, 1 failed.', shown)

    def test_the_short_form_groups_and_the_long_one_shows_every_check(self):
        R, PASS, SKIPPED = selftest.Result, selftest.PASS, selftest.SKIPPED
        found = [R('DNS', 'vault.lab', PASS, 'resolves to 192.0.2.1 through Pi-hole', 'your addresses lead to 192.0.2.1'),
                 R('HTTPS', 'Vaultwarden', PASS, selftest._answer(200)), R('HTTPS', 'Mailpit', PASS, selftest._answer(401)),
                 R('Applications', 'Notes containers', PASS, 'running', 'runs'), R('Applications', 'Notes HTTPS', PASS, 'answers 200', 'answers'),
                 R('Applications', 'Wiki', SKIPPED, 'not started yet (saved)'),
                 R('NPM', 'unknown name over HTTPS', PASS, 'answers 404', selftest.NOT_FOUND), R('NPM', 'server address over HTTP', PASS, 'answers 404', selftest.NOT_FOUND),
                 R('Images', 'pinned', SKIPPED, 'a long reason', 'nothing is pinned'), R('Plugin', 'a new check', PASS, 'works'),
                 R('Backup', 'Local folder', PASS, 'verified 45 min ago'), R('Backup', 'timers', PASS, 'all melSanKel timers are active', 'active'),
                 R('Host', 'timer', PASS, 'ran just now', 'every 5 minutes'), R('Host', 'checks', PASS, 'no open alert')]
        code, shown, _ = self.run_main(found=found)
        self.assertEqual(code, 0)
        self.assertEqual(shown.split('SELFTEST')[1].split('\n', 2)[2], """
  Access
    ✓ DNS           your addresses lead to 192.0.2.1
    ✓ HTTPS         all 2 services answer
    ✓ Proxy         unknown addresses get a 404 page

  Your applications
    ✓ Notes         runs, answers

  Backups
    ✓ Local folder  verified 45 min ago
    ✓ Schedule      active

  Server
    ✓ Checks        every 5 minutes, no open alert

  Other
    ✓ Plugin        works

  Not checked
    Wiki            not started yet (saved)
    Images          nothing is pinned

  12 passed, 0 failed.
  Details: sudo mlsk selftest --all
""")
        _, everything, plain = self.run_main(found=[
            *found, R('NPM', 'unknown name over HTTP', PASS, 'goes to HTTPS, which answers 404', selftest.NOT_FOUND),
            R('Vaultwarden', 'registration', PASS, 'closed', 'closed', lines=('new accounts are closed', 'Add people: sudo mlsk vault signups open')),
            R('Notifications', 'ntfy info', PASS, 'sent', 'info', lines=('info sent',)), R('Notifications', 'ntfy critical', PASS, 'sent', 'critical', lines=('critical sent',))],
            options=['--all'])
        self.assertEqual(everything.split('SELFTEST')[1].split('\n', 2)[2], """
  Access
    ✓ DNS                   resolves to 192.0.2.1 through Pi-hole

  HTTPS
    ✓ Vaultwarden           answers (200)
    ✓ Mailpit               answers, asks for a login (401)

  Proxy
    ✓ Unknown name, HTTPS   answers 404
    ✓ Unknown name, HTTP    goes to HTTPS, which answers 404
    ✓ Server address, HTTP  answers 404

  Services
    ✓ Vaultwarden           new accounts are closed
                            Add people: sudo mlsk vault signups open

  Your applications
    ✓ Notes                 running
                            answers 200

  Backups
    ✓ Local folder          verified 45 min ago
    ✓ Schedule              all melSanKel timers are active

  Server
    ✓ Checks                ran just now
                            no open alert

  Test messages sent
    ✓ ntfy                  info sent
                            critical sent

  Other
    ✓ Plugin                works

  Not checked
    Wiki                    not started yet (saved)
    Images                  a long reason

  16 passed, 0 failed.
""")
        self.assertIn('Vaultwarden registration: closed', ' '.join(plain.split()), 'the report keeps the area, the name and the detail')

    def test_a_failure_comes_first_and_the_area_does_not_say_that_all_is_well(self):
        R, PASS, FAIL = selftest.Result, selftest.PASS, selftest.FAIL
        code, shown, _ = self.run_main(found=[
            R('HTTPS', 'Vaultwarden', PASS, 'answers (200)'), R('HTTPS', 'Beszel', FAIL, 'unreachable'),
            R('Tailscale', 'state', PASS, 'backend is Running', 'connected'), R('Tailscale', 'route', FAIL, '192.0.2.1/32 is not approved', 'route approved')])
        self.assertEqual(code, 1)
        self.assertLess(shown.index('✗ HTTPS, Beszel: unreachable'), shown.index('  Access'))
        self.assertIn('✗ Tailscale, route: 192.0.2.1/32 is not approved', shown)
        self.assertIn('✓ HTTPS      1 services answer', shown)
        self.assertIn('✓ Tailscale  state', shown)
        self.assertNotIn('route approved', shown)

    def test_cloudflare_as_the_internet_sees_it(self):
        way = selftest.plugins.get('access_ways', 'cloudflare')
        ctx = type('C', (), {'config': {'access': {'outside': 'cloudflare'}}})()

        def said(hosts, opens, secure):
            with patch.object(way, 'opened', lambda: hosts), patch.object(way, 'opens', lambda _h: opens), patch.object(way, 'leads_to_https', lambda _h: secure):
                found = selftest.cloudflare_check(ctx)
            return found if isinstance(found, list) else [found]
        self.assertEqual([item.status for item in said(['a.example.com', 'b.example.com'], True, True)], [selftest.PASS] * 2)
        self.assertEqual(said(['a.example.com'], True, None)[0].status, selftest.PASS)
        self.assertIn('does not open from outside', said(['a.example.com'], False, True)[0].detail)
        self.assertIn('turn on Always Use HTTPS', said(['a.example.com'], True, False)[0].detail)
        self.assertEqual(said([], True, True)[0].status, selftest.SKIPPED)
        ctx.config = {'access': {'outside': 'tailscale'}}
        self.assertEqual(said(['a.example.com'], False, False)[0].status, selftest.SKIPPED)

    def test_every_check_has_a_place(self):
        known = [area for _, areas in selftest.GROUPS for area in areas]
        self.assertEqual(sorted(known), sorted({area for area, _ in selftest.CHECKS}))
        own = {area for _, areas in selftest.GROUPS_ALL for area in areas}
        self.assertEqual(own, set(dict(selftest.GROUPS)['Access']), 'with --all these four areas are groups, the others stay as they are')

    def test_a_good_answer_is_explained(self):
        self.assertEqual([selftest._answer(code) for code in (200, 302, 401)],
                         ['answers (200)', 'answers, leads to its first page (302)', 'answers, asks for a login (401)'])


if __name__ == '__main__':
    unittest.main()
