"""Start order after the device was off, and the notice after it (7.5)."""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
import boot  # noqa: E402


class FakeHost(boot.Host):
    def __init__(self, root, order, running=(), failing=(), dns_after=0, send_failures=0, clean=False):
        super().__init__(root)
        self._order = list(order)
        self.up = set(running)
        self.failing = dict(failing)
        self.dns_after = dns_after
        self.send_failures = send_failures
        self.clean = clean
        self.events = []
        self.now = 1000.0
        self.sent = []
        self.up_for = 90.0
        self.job_text = ''

    def sleep(self, seconds):
        self.now += seconds
        self.events.append(('sleep', seconds))

    def clock(self):
        return self.now

    def uptime(self):
        return self.up_for

    def order(self):
        return self._order

    def running(self, slug):
        return slug in self.up

    def start(self, slug):
        self.events.append(('start', slug))
        if slug in self.failing:
            raise RuntimeError(self.failing[slug])
        self.up.add(slug)

    def dns_answers(self):
        self.events.append(('dns',))
        return self.now >= 1000.0 + self.dns_after

    def notify(self, level, title, body, command=None):
        self.events.append(('notify', level))
        if self.send_failures > 0:
            self.send_failures -= 1
            return {'ntfy': 'FAILED'}
        self.sent.append((level, title, body, command))
        return {'ntfy': 'SENT'}

    def clean_stop(self):
        return self.clean

    def jobs(self):
        return self.job_text


class StartOrder(unittest.TestCase):
    def test_pihole_is_first_whatever_the_numbers_say(self):
        core = [(3, 'mailpit'), (2, 'nginx-proxy-manager'), (1, 'pihole'), (9, 'beszel')]
        self.assertEqual(boot.start_order(core, [], set(), {})[0], 'pihole')
        core = [(5, 'pihole'), (1, 'beszel')]
        self.assertEqual(boot.start_order(core, [], set(), {}), ['pihole', 'beszel'])

    def test_core_order_follows_restart_order(self):
        core = [(9, 'beszel'), (2, 'nginx-proxy-manager'), (1, 'pihole'), (4, 'vaultwarden')]
        self.assertEqual(boot.start_order(core, [], set(), {}), ['pihole', 'nginx-proxy-manager', 'vaultwarden', 'beszel'])

    def test_policy_no_is_left_alone(self):
        core = [(1, 'pihole'), (5, 'ntfy')]
        self.assertEqual(boot.start_order(core, [], set(), {'ntfy': 'no'}), ['pihole'])

    def test_user_apps_come_last_and_only_when_wanted(self):
        core = [(1, 'pihole'), (2, 'nginx-proxy-manager')]
        result = boot.start_order(core, ['wiki', 'blog', 'old'], {'wiki', 'blog'}, {})
        self.assertEqual(result, ['pihole', 'nginx-proxy-manager', 'blog', 'wiki'])


class Marker(unittest.TestCase):
    def test_clean_stop_is_read_once(self):
        with tempfile.TemporaryDirectory() as temp:
            self.assertFalse(boot.consume_marker(temp))
            boot.mark_clean_stop(temp, now=5)
            self.assertTrue(boot.marker_path(temp).exists())
            self.assertTrue(boot.consume_marker(temp))
            self.assertFalse(boot.marker_path(temp).exists())
            self.assertFalse(boot.consume_marker(temp))

    def test_a_damaged_marker_counts_as_a_power_cut(self):
        with tempfile.TemporaryDirectory() as temp:
            boot.marker_path(temp).parent.mkdir(parents=True)
            boot.marker_path(temp).write_text('{broken')
            self.assertFalse(boot.consume_marker(temp))
            self.assertFalse(boot.marker_path(temp).exists())


class Run(unittest.TestCase):
    ORDER = ['pihole', 'nginx-proxy-manager', 'vaultwarden', 'wiki']

    def starts(self, host):
        return [e[1] for e in host.events if e[0] == 'start']

    def test_everything_down_starts_in_order_and_waits_for_dns_first(self):
        host = FakeHost('/x', self.ORDER, dns_after=20)
        level, title, body, command = boot.run(host)
        self.assertEqual(self.starts(host), self.ORDER)
        kinds = [e[0] for e in host.events]
        first_dns = kinds.index('dns')
        self.assertLess(host.events.index(('start', 'pihole')), first_dns)
        self.assertLess(first_dns, host.events.index(('start', 'nginx-proxy-manager')))
        self.assertEqual(level, 'info')
        self.assertIn('All 4 services run again.', body)
        self.assertIn('lost power', body)
        self.assertIsNone(command)
        self.assertEqual(host.sent, [(level, title, body, None)])

    def test_running_services_are_not_started_again(self):
        host = FakeHost('/x', self.ORDER, running=['pihole', 'vaultwarden'])
        boot.run(host)
        self.assertEqual(self.starts(host), ['nginx-proxy-manager', 'wiki'])
        self.assertIn(('dns',), host.events)  # Pi-hole is checked even when Docker already started it

    def test_clean_shutdown_is_named(self):
        host = FakeHost('/x', self.ORDER, clean=True)
        _, _, body, _ = boot.run(host)
        self.assertIn('shut down normally', body)
        self.assertNotIn('lost power', body)

    def test_a_failing_service_does_not_stop_the_others(self):
        host = FakeHost('/x', self.ORDER, failing={'nginx-proxy-manager': 'port is already allocated'})
        level, title, body, command = boot.run(host)
        self.assertEqual(self.starts(host), self.ORDER)
        self.assertEqual(level, 'warning')
        self.assertIn('nginx-proxy-manager did not start: port is already allocated\nTry again: mlsk start nginx-proxy-manager', body)
        self.assertEqual(command, '/services')  # what the bot understands, not a command for the terminal
        self.assertNotIn('All ', body)

    def test_dns_that_never_answers_is_reported_and_waiting_ends(self):
        host = FakeHost('/x', self.ORDER, dns_after=10 ** 6)
        level, _, body, command = boot.run(host)
        self.assertEqual(level, 'warning')
        self.assertIn('If it stays like this: mlsk repair dns', body)
        self.assertEqual(command, '/services')
        waited = sum(e[1] for e in host.events if e[0] == 'sleep')
        self.assertLessEqual(waited, boot.DNS_WAIT_SECONDS + 5)
        self.assertEqual(self.starts(host), self.ORDER)

    def test_pihole_failing_to_start_still_waits_for_nothing_it_cannot_reach(self):
        host = FakeHost('/x', self.ORDER, failing={'pihole': 'no such image'}, dns_after=10 ** 6)
        level, _, body, _ = boot.run(host)
        self.assertEqual(level, 'warning')
        self.assertIn('pihole did not start: no such image', body)
        self.assertEqual(self.starts(host), self.ORDER)

    def test_notice_is_retried_while_the_network_is_still_down(self):
        host = FakeHost('/x', self.ORDER, send_failures=2)
        boot.run(host)
        self.assertEqual(len(host.sent), 1)
        self.assertEqual([e for e in host.events if e[0] == 'notify'], [('notify', 'info')] * 3)

    def test_notice_gives_up_after_the_attempts(self):
        host = FakeHost('/x', self.ORDER, send_failures=99)
        boot.run(host)
        self.assertEqual(host.sent, [])
        self.assertEqual(len([e for e in host.events if e[0] == 'notify']), boot.SEND_ATTEMPTS)

    def test_a_muted_channel_is_not_retried(self):
        host = FakeHost('/x', self.ORDER)
        host.notify = lambda *a, **k: {'ntfy': 'MUTED'}
        boot.run(host)

    def test_a_start_by_hand_long_after_the_boot_does_nothing(self):
        host = FakeHost('/x', self.ORDER)
        host.up_for = boot.FRESH_BOOT_SECONDS + 1
        self.assertIsNone(boot.run(host))
        self.assertEqual(host.events, [])
        self.assertEqual(host.sent, [])

    def test_a_slow_boot_is_still_a_boot(self):
        host = FakeHost('/x', self.ORDER)
        host.up_for = boot.FRESH_BOOT_SECONDS - 1
        self.assertIsNotNone(boot.run(host))

    def test_no_services_at_all(self):
        host = FakeHost('/x', [])
        level, _, body, _ = boot.run(host)
        self.assertEqual(level, 'info')
        self.assertIn('No services are set up yet.', body)


class Stop(unittest.TestCase):
    """ExecStop: the notice that the device is going down (7.5)."""

    def host(self, jobs, root):
        host = FakeHost(root, [])
        host.job_text = jobs
        return host

    def test_the_kind_is_read_from_the_jobs_of_systemd(self):
        self.assertEqual(boot.shutdown_kind('1234 reboot.target start waiting\n1300 systemd-reboot.service start waiting'), 'restart')
        self.assertEqual(boot.shutdown_kind('9 poweroff.target start waiting'), 'shutdown')
        self.assertEqual(boot.shutdown_kind('9 halt.target start waiting'), 'shutdown')
        self.assertEqual(boot.shutdown_kind('9 kexec.target start waiting'), 'restart')
        self.assertIsNone(boot.shutdown_kind(''))
        self.assertIsNone(boot.shutdown_kind('44 some.service stop running'))

    def test_a_restart_is_announced_and_marked_clean(self):
        with tempfile.TemporaryDirectory() as temp:
            host = self.host('1 reboot.target start waiting', temp)
            notice = boot.stop(host)
            self.assertEqual(notice[:2], ('info', 'The server is restarting'))
            self.assertIn('Pi-hole too', notice[2])
            self.assertEqual(host.sent, [notice])
            self.assertTrue(boot.consume_marker(temp))

    def test_a_shutdown_is_announced(self):
        with tempfile.TemporaryDirectory() as temp:
            host = self.host('1 poweroff.target start waiting', temp)
            notice = boot.stop(host)
            self.assertEqual(notice[1], 'The server is shutting down')
            self.assertIn('switched on again', notice[2])

    def test_stopping_the_unit_by_hand_sends_nothing_but_still_marks(self):
        with tempfile.TemporaryDirectory() as temp:
            host = self.host('', temp)
            self.assertIsNone(boot.stop(host))
            self.assertEqual(host.sent, [])
            self.assertTrue(boot.consume_marker(temp))

    def test_a_failing_message_never_stops_a_shutdown(self):
        with tempfile.TemporaryDirectory() as temp:
            host = self.host('1 reboot.target start waiting', temp)
            def broken(*args, **kwargs):
                raise OSError('no network')
            host.notify = broken
            self.assertIsNotNone(boot.stop(host))
            self.assertTrue(boot.consume_marker(temp))

    def test_the_messages_have_no_em_dash(self):
        for kind in ('restart', 'shutdown'):
            self.assertNotIn('\u2014', ' '.join(map(str, boot.shutdown_message(kind))))


class Wiring(unittest.TestCase):
    def test_script_installs_the_unit_with_both_commands(self):
        script = (ROOT / 'scripts/watch-timer.sh').read_text()
        self.assertIn('melsankel-boot.service', script)
        self.assertIn('ExecStart=/usr/local/bin/mlsk internal boot-run', script)
        self.assertIn('ExecStop=/usr/local/bin/mlsk internal boot-stop', script)
        self.assertIn('journal file-before /etc/systemd/system/melsankel-boot.service', script)
        self.assertIn('journal file-after /etc/systemd/system/melsankel-boot.service', script)
        self.assertIn('systemctl enable --now melsankel-boot.service', script)
        self.assertIn('After=docker.service', script)
        self.assertIn('TimeoutStopSec=30', script)

    def test_uninstall_removes_only_a_unit_it_created(self):
        import uninstall
        path = '/etc/systemd/system/melsankel-boot.service'
        self.assertTrue(uninstall._boot_created([{'kind': 'file_before', 'path': path, 'existed': False}]))
        self.assertFalse(uninstall._boot_created([{'kind': 'file_before', 'path': path, 'existed': True}]))
        self.assertFalse(uninstall._boot_created([]))


if __name__ == '__main__':
    unittest.main()
