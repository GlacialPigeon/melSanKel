"""The DNS servers of Pi-hole's own container (found on a Debian VM that was reached over Tailscale)."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
import catalogue  # noqa: E402
from services import pihole  # noqa: E402


class ContainerDns(unittest.TestCase):
    def test_tailscale_magic_dns_is_left_out(self):
        self.assertEqual(pihole.container_dns(['100.100.100.100']), ['9.9.9.9', '149.112.112.112'])

    def test_the_whole_tailscale_range_is_left_out(self):
        self.assertEqual(pihole.container_dns(['100.64.0.1', '100.127.255.254', '192.168.1.1'])[0], '192.168.1.1')
        self.assertNotIn('100.64.0.1', pihole.container_dns(['100.64.0.1']))

    def test_the_servers_of_the_network_come_first(self):
        self.assertEqual(pihole.container_dns(['192.168.1.1']), ['192.168.1.1', '9.9.9.9', '149.112.112.112'])

    def test_the_server_itself_is_never_asked(self):
        self.assertNotIn(catalogue.HOST, pihole.container_dns([catalogue.HOST, '192.168.1.1']))

    def test_no_duplicates_and_at_most_three(self):
        result = pihole.container_dns(['9.9.9.9', '10.0.0.1', '10.0.0.2', '10.0.0.3'])
        self.assertEqual(len(result), 3)
        self.assertEqual(len(set(result)), 3)

    def test_nothing_found_gives_the_public_servers(self):
        self.assertEqual(pihole.container_dns([]), list(pihole.FALLBACK_DNS))

    def test_the_compose_file_of_pihole_carries_it(self):
        before = len(catalogue.APPS)
        pihole.build({})
        app = catalogue.APPS.pop()
        del catalogue.APPS[before:]
        self.assertEqual(app.slug, 'pihole')
        self.assertEqual(app.compose['services']['app']['dns'], pihole.container_dns())


if __name__ == '__main__':
    unittest.main()
