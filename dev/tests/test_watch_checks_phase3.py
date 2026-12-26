"""The host checks of phase 3 in `mlsk watch`: server address, Tailscale key, Split DNS, desktop sleep."""
import datetime
import json
import sys
import unittest
import unittest.mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import host_checks
import watch
import watch_settings

NOW = datetime.datetime(2026, 12, 1, 12, 0, tzinfo=datetime.timezone.utc).timestamp()


class Host(watch.Host):
    def __init__(self, ip="192.0.2.20", domain="lab.duckdns.org"):
        super().__init__("/nonexistent")
        self.ip, self.domain_name, self.answers = ip, domain, {}

    def server_ip(self):
        return self.ip

    def domain(self):
        return self.domain_name

    def uses(self, way):
        return way == "tailscale"

    def run(self, args, timeout=20):
        args = [str(a) for a in args]
        best = None
        for prefix in self.answers:
            if args[:len(prefix)] == list(prefix) and (best is None or len(prefix) > len(best)):
                best = prefix
        return self.answers[best] if best else (127, "")


def context(host):
    return watch.Context(host, watch_settings.defaults(), watch.new_state(), NOW, readonly=True)


def status_json(expiry=None):
    me = {"KeyExpiry": expiry} if expiry else {}
    return json.dumps({"BackendState": "Running", "Self": me})


def iso(days):
    return datetime.datetime.fromtimestamp(NOW + days * 86400, datetime.timezone.utc).isoformat().replace("+00:00", "Z")


class Address(unittest.TestCase):
    def test_same_address_is_ok(self):
        host = Host()
        host.answers[("ip", "-4", "-o", "addr", "show")] = (0, "2: eth0    inet 192.0.2.20/24 brd 192.0.2.255 scope global eth0\n")
        self.assertEqual(watch.check_address(context(host))[0].state, "ok")

    def missing(self, host, minutes):
        ctx = context(host)
        ctx.tracker("address")["since"] = NOW - minutes * 60
        return watch.check_address(ctx)[0]

    def test_an_address_that_is_missing_twice_in_a_row_warns(self):
        host = Host()
        host.answers[("ip", "-4", "-o", "addr", "show")] = (0, "2: eth0    inet 192.0.2.77/24 scope global eth0\n")
        reading = self.missing(host, 4.9)
        self.assertEqual(reading.state, "warning")
        self.assertEqual(reading.detail, "This server has not had the address 192.0.2.20 for 5 minutes, so nothing finds your services.")
        self.assertEqual(reading.advice, "Check the network cable and the router. If they are fine: sudo reboot")
        with unittest.mock.patch.object(host, "address_reserved", return_value=True):
            self.assertEqual(self.missing(host, 12).advice, "Check the address reservation in your router, then: sudo reboot")
        self.assertIn("for 12 minutes", self.missing(host, 12).detail)

    def test_a_cable_that_is_out_for_a_moment_says_nothing(self):
        host, there = Host(), "2: eth0    inet 192.0.2.20/24 scope global eth0\n"
        state, sent = watch.new_state(), []
        for minute, answer in enumerate(("", there, "", there, "", "", "", there)):
            host.answers[("ip", "-4", "-o", "addr", "show")] = (0, answer)
            now = NOW + minute * 300
            ctx = watch.Context(host, watch_settings.defaults(), state, now)
            sent += [(minute, message["title"]) for message in watch.apply(watch.check_address(ctx), state, now)]
        self.assertEqual(sent, [(5, "The server address is missing"), (7, "The server address is back")])

    def test_a_longer_address_is_not_a_match(self):
        host = Host(ip="192.0.2.2")
        host.answers[("ip", "-4", "-o", "addr", "show")] = (0, "2: eth0    inet 192.0.2.20/24 scope global eth0\n")
        self.assertEqual(self.missing(host, 5).state, "warning")

    def test_unknown_address_or_missing_ip_command_is_skipped(self):
        self.assertEqual(watch.check_address(context(Host(ip="")))[0].state, "skipped")
        self.assertEqual(watch.check_address(context(Host()))[0].state, "skipped")


class TailscaleKey(unittest.TestCase):
    def check(self, expiry):
        host = Host()
        host.answers[("tailscale", "status", "--json")] = (0, status_json(expiry))
        return watch.check_tailscale_key(context(host))[0]

    def test_no_expiry_is_ok(self):
        self.assertEqual(self.check(None).state, "ok")

    def test_far_away_is_ok(self):
        self.assertEqual(self.check(iso(120)).state, "ok")

    def test_warning_then_critical_then_expired(self):
        self.assertEqual(self.check(iso(20)).state, "warning")
        self.assertEqual(self.check(iso(5)).state, "critical")
        expired = self.check(iso(-1))
        self.assertEqual(expired.state, "critical")
        self.assertIn("expired", expired.detail)
        self.assertIn("sudo tailscale up", expired.advice)

    def test_unreadable_status_is_skipped(self):
        self.assertEqual(watch.check_tailscale_key(context(Host()))[0].state, "skipped")

    def test_the_limits_are_settings_in_order(self):
        values = watch_settings.defaults()
        self.assertIsNone(watch_settings.order_problem(values))
        values["tailscale.critical"] = 40
        self.assertIn("tailscale", watch_settings.order_problem(values))


class SplitDns(unittest.TestCase):
    def check(self, text, code=0):
        host = Host()
        host.answers[("tailscale", "dns", "status")] = (code, text)
        return watch.check_split_dns(context(host))[0]

    def test_route_to_this_server_is_ok(self):
        text = "Tailscale DNS: enabled\n\nSplit DNS Routes:\n  * lab.duckdns.org -> 192.0.2.20\n\nSearch Domains:\n  * tail.ts.net\n"
        self.assertEqual(self.check(text).state, "ok")

    def test_route_to_another_server_warns(self):
        text = "Split DNS Routes:\n  * lab.duckdns.org -> 192.0.2.99\n"
        reading = self.check(text)
        self.assertEqual(reading.state, "warning")
        self.assertIn("192.0.2.20", reading.detail)

    def test_no_route_warns(self):
        self.assertEqual(self.check("Split DNS Routes:\n  (none)\n").state, "warning")

    def test_old_tailscale_or_unknown_format_is_skipped(self):
        self.assertEqual(self.check("", code=1).state, "skipped")
        self.assertEqual(self.check("Tailscale DNS: enabled\n").state, "skipped")


class DesktopSleep(unittest.TestCase):
    def warn(self, default, enabled, login_screen="loaded"):
        def run(args):
            if args[:2] == ["systemctl", "get-default"]:
                return 0, default + "\n"
            if args[:2] == ["systemctl", "show"]:
                return 0, login_screen + "\n"
            return 1, enabled
        return host_checks.desktop_sleep_warning(run)

    def test_server_edition_is_never_warned(self):
        self.assertIsNone(self.warn("multi-user.target", "enabled\n" * 4))

    def test_ubuntu_server_with_the_graphical_target_is_never_warned(self):
        # Ubuntu Server starts graphical.target by default although it has no desktop (found on an Ubuntu 26.04 VM).
        self.assertIsNone(self.warn("graphical.target", "static\n" * 4, login_screen="not-found"))

    def test_desktop_with_sleep_on_is_warned_with_the_command(self):
        self.assertIn("can go to sleep", self.warn("graphical.target", "static\nstatic\nstatic\nstatic\n"))
        self.assertIn("sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target", host_checks.SLEEP_ADVICE)

    def test_desktop_with_all_targets_masked_is_fine(self):
        self.assertIsNone(self.warn("graphical.target", "masked\n" * 4))

    def test_one_target_not_masked_is_still_a_warning(self):
        self.assertIsNotNone(self.warn("graphical.target", "masked\nmasked\nmasked\nstatic\n"))

    def test_watch_reading(self):
        host = Host()
        host.answers[("systemctl", "get-default")] = (0, "graphical.target\n")
        host.answers[("systemctl", "is-enabled")] = (1, "static\n" * 4)
        host.answers[("systemctl", "show")] = (0, "loaded\n")
        self.assertEqual(watch.check_sleep(context(host))[0].state, "warning")
        self.assertEqual(watch.check_sleep(context(Host()))[0].state, "ok")


class Registered(unittest.TestCase):
    def test_new_checks_are_in_the_run_and_have_titles(self):
        for function in (watch.check_address, watch.check_tailscale_key, watch.check_split_dns, watch.check_sleep):
            self.assertIn(function, watch.CHECKS)
        for key in ("address", "tailscale-key", "split-dns", "sleep"):
            self.assertEqual(len(watch.TEXT[key]), 3)


if __name__ == "__main__":
    unittest.main()
