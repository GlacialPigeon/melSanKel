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
        self.address_after = 0
        self.watchers = []
        self.at_work = False
        self.lines = []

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

    def has_address(self):
        return self.address_after is not None and self.now >= 1000.0 + self.address_after

    def reporters(self):
        return self.watchers

    def stop(self, slug):
        self.events.append(('stop', slug))
        self.up.discard(slug)

    def starting(self):
        return self.at_work

    def log(self, text):
        self.lines.append(text)

    def notify(self, level, title, body, command=None, only=None):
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


class Started(unittest.TestCase):
    ORDER = ['pihole', 'nginx-proxy-manager', 'vaultwarden', 'wiki']

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = folder.name

    def starts(self, host):
        return [e[1] for e in host.events if e[0] == 'start']


class Run(Started):
    def test_everything_down_starts_in_order_and_waits_for_dns_first(self):
        host = FakeHost(self.root, self.ORDER, dns_after=20)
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
        host = FakeHost(self.root, self.ORDER, running=['pihole', 'vaultwarden'])
        boot.run(host)
        self.assertEqual(self.starts(host), ['nginx-proxy-manager', 'wiki'])
        self.assertIn(('dns',), host.events)  # Pi-hole is checked even when Docker already started it

    def test_clean_shutdown_is_named(self):
        host = FakeHost(self.root, self.ORDER, clean=True)
        _, _, body, _ = boot.run(host)
        self.assertIn('shut down normally', body)
        self.assertNotIn('lost power', body)

    def test_a_failing_service_does_not_stop_the_others(self):
        host = FakeHost(self.root, self.ORDER, failing={'nginx-proxy-manager': 'port is already allocated'})
        level, title, body, command = boot.run(host)
        self.assertEqual(self.starts(host), self.ORDER)
        self.assertEqual(level, 'warning')
        self.assertIn('nginx-proxy-manager did not start: port is already allocated.\nmelSanKel tries again every 5 minutes.', body)
        self.assertEqual(command, '/services')  # what the bot understands, not a command for the terminal
        self.assertNotIn('All ', body)

    def test_dns_that_never_answers_is_reported_and_waiting_ends(self):
        host = FakeHost(self.root, self.ORDER, dns_after=10 ** 6)
        level, _, body, command = boot.run(host)
        self.assertEqual(level, 'warning')
        self.assertIn('If it stays like this: mlsk repair dns', body)
        self.assertEqual(command, '/services')
        waited = sum(e[1] for e in host.events if e[0] == 'sleep')
        self.assertLessEqual(waited, boot.DNS_WAIT_SECONDS + 5)
        self.assertEqual(self.starts(host), self.ORDER)

    def test_pihole_failing_to_start_still_waits_for_nothing_it_cannot_reach(self):
        host = FakeHost(self.root, self.ORDER, failing={'pihole': 'no such image'}, dns_after=10 ** 6)
        level, _, body, _ = boot.run(host)
        self.assertEqual(level, 'warning')
        self.assertIn('pihole did not start: no such image', body)
        self.assertEqual(self.starts(host), self.ORDER)

    def test_notice_is_retried_while_the_network_is_still_down(self):
        host = FakeHost(self.root, self.ORDER, send_failures=2)
        boot.run(host)
        self.assertEqual(len(host.sent), 1)
        self.assertEqual([e for e in host.events if e[0] == 'notify'], [('notify', 'info')] * 3)

    def test_notice_gives_up_after_the_attempts(self):
        host = FakeHost(self.root, self.ORDER, send_failures=99)
        boot.run(host)
        self.assertEqual(host.sent, [])
        self.assertEqual(len([e for e in host.events if e[0] == 'notify']), boot.SEND_ATTEMPTS)

    def test_a_muted_channel_is_not_retried(self):
        host = FakeHost(self.root, self.ORDER)
        host.notify = lambda *a, **k: {'ntfy': 'MUTED'}
        boot.run(host)

    def test_a_start_by_hand_long_after_the_boot_does_nothing(self):
        host = FakeHost(self.root, self.ORDER)
        host.up_for = boot.FRESH_BOOT_SECONDS + 1
        self.assertIsNone(boot.run(host))
        self.assertEqual(host.events, [])
        self.assertEqual(host.sent, [])

    def test_a_slow_boot_is_still_a_boot(self):
        host = FakeHost(self.root, self.ORDER)
        host.up_for = boot.FRESH_BOOT_SECONDS - 1
        self.assertIsNotNone(boot.run(host))

    def test_no_services_at_all(self):
        host = FakeHost(self.root, [])
        level, _, body, _ = boot.run(host)
        self.assertEqual(level, 'info')
        self.assertIn('No services are set up yet.', body)


class WithoutTheNetwork(Started):
    """Finding 138: the router is ready later than the server, and nobody started the services again."""
    ORDER = ['pihole', 'nginx-proxy-manager', 'uptime-kuma', 'wiki']
    LATE = 'Error response from daemon: failed to set up container networking: driver failed programming external connectivity on endpoint mlsk-pihole (4e18f5b0e21e): failed to bind host port 192.0.2.20:53/tcp: cannot assign requested address'

    def host(self, after, **options):
        host = FakeHost(self.root, self.ORDER, running=['uptime-kuma', 'wiki'], **options)
        host.address_after, host.watchers = after, ['uptime-kuma']
        start = host.start

        def needs_it(slug):
            if slug in ('pihole', 'nginx-proxy-manager') and not host.has_address():
                host.events.append(('start', slug))
                raise RuntimeError(self.LATE)
            start(slug)
        host.start = needs_it
        return host

    def test_it_starts_as_soon_as_the_address_is_there(self):
        host = self.host(125)
        notice = boot.run(host)
        self.assertEqual(notice, ('info', 'The server started again', 'It lost power or crashed before.\nIt waited 2 minutes for the router. All 4 services run again.', None))
        self.assertEqual(host.events[0], ('stop', 'uptime-kuma'), 'it would report every service that stands still')
        self.assertEqual(self.starts(host), ['pihole', 'nginx-proxy-manager', 'uptime-kuma'], 'and it starts when all of them run')
        self.assertLess(host.now - 1000, 125 + 10)
        self.assertEqual((host.sent, boot.remembered(self.root)), ([notice], ([], False)))
        self.assertIn('was not there after the boot for 126 seconds', host.lines[0])

    def test_a_moment_is_not_worth_a_word(self):
        self.assertEqual(boot.run(self.host(10))[2], 'It lost power or crashed before.\nAll 4 services run again.')

    def test_the_checks_go_on_when_the_router_needs_longer(self):
        host = self.host(None)
        self.assertEqual(boot.run(host), ('warning', 'The server started again, but the network is not ready',
                                          'It lost power or crashed before.\nYour services start by themselves when the router is ready.', None))
        self.assertEqual(boot.remembered(self.root), (['nginx-proxy-manager', 'pihole', 'uptime-kuma'], True))
        self.assertIn(self.LATE, '\n'.join(host.lines), 'the whole text is in the log')
        host.events.clear()
        self.assertIsNone(boot.again(host))
        self.assertEqual(host.events, [], 'nothing to try without the address')
        host.address_after, host.at_work = 0, True
        self.assertIsNone(boot.again(host), 'the boot step is still at work')
        host.at_work = False
        notice = boot.again(host)
        self.assertEqual(notice, ('recovery', 'All 4 services run again', 'The network is back.', None))
        self.assertEqual(self.starts(host), ['pihole', 'nginx-proxy-manager', 'uptime-kuma'])
        self.assertEqual(host.sent[-1], notice)
        self.assertIsNone(boot.again(host), 'once')

    def test_another_reason(self):
        taken = 'Error response from daemon: driver failed programming external connectivity on endpoint mlsk-wiki (e2d117ccd29b): failed to bind host port 192.0.2.20:445/tcp: address already in use'
        host = FakeHost(self.root, self.ORDER, failing={'wiki': taken})
        self.assertEqual(boot.run(host), ('warning', 'The server started again, but not everything runs',
                                          'It lost power or crashed before.\nwiki did not start: port 445 is already in use.\nmelSanKel tries again every 5 minutes.', '/services'))
        for _ in range(3):
            self.assertIsNone(boot.again(host))
        self.assertEqual(len(host.sent), 1, 'no message while nothing changes')
        host.failing.clear()
        self.assertEqual(boot.again(host), ('recovery', 'All 4 services run again', 'wiki has started.', None))

    def test_a_service_that_a_person_stopped(self):
        host = FakeHost(self.root, self.ORDER, failing={'wiki': 'x', 'pihole': 'y'})
        boot.run(host)
        boot.forget(self.root, 'wiki')
        boot.forget(self.root, 'nginx-proxy-manager')
        self.assertEqual(boot.remembered(self.root), (['pihole'], False))
        host.failing.clear()
        host.events.clear()
        boot.again(host)
        self.assertEqual(self.starts(host), ['pihole'])

    def test_what_docker_says(self):
        for text, wanted in ((self.LATE, boot.NO_ADDRESS),
                             ('Error response from daemon: failed to bind host port for 192.0.2.20:53:172.18.0.3:53/tcp: address already in use', 'port 53 is already in use'),
                             ('Error response from daemon: driver failed programming external connectivity on endpoint x (1f): Bind for 0.0.0.0:80 failed: port is already allocated', 'port 80 is already in use'),
                             ('Error starting userland proxy: listen tcp4 192.0.2.20:443: bind: address already in use', 'port 443 is already in use'),
                             ('Error response from daemon: No such image: example/wiki:2.5', 'No such image: example/wiki:2.5'), ('took longer than five minutes', 'took longer than five minutes')):
            self.assertEqual(boot.reason(text), wanted)

    def test_every_channel_gets_the_message(self):
        """ntfy is on the server and works at once; Telegram needs the internet, which comes later."""
        host, tried = FakeHost(self.root, self.ORDER), []

        def notify(level, title, body, command=None, only=None):
            tried.append(only)
            return {'telegram': 'SENT' if len(tried) > 3 else 'FAILED', **({} if only else {'ntfy': 'SENT'})}
        host.notify = notify
        boot.run(host)
        self.assertEqual(tried, [None, 'telegram', 'telegram', 'telegram'])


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
