"""The certificate that this server makes itself for a local domain (src/certificate_ways/own.py): real openssl, a pretended proxy."""
import contextlib
import datetime
import http.server
import io
import os
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
import catalogue
import certificates
import default_site
import dhcp_probe
import domain_address
import pinned_https
import plugins
from cli import base, proxy

own = plugins.get('certificate_ways', 'own')
DOMAIN, HOST = 'office.home.arpa', '192.0.2.20'


def openssl(*arguments):
    return subprocess.run(['openssl', *map(str, arguments)], capture_output=True, text=True, check=False)


class Client:
    """The certificates and 404 hosts of Nginx Proxy Manager."""
    def __init__(self, refuse=False):
        self.certificates, self.hosts, self.uploads, self.refuse = [], [], [], refuse

    def authenticate(self, **_options):
        pass

    def request(self, path, data=None, method=None, content_type=None, timeout=40):
        if path == '/nginx/certificates' and data is None:
            return self.certificates
        if path == '/nginx/certificates':
            self.certificates.append({'id': 7, 'domain_names': [], **data})
            return {'id': 7}
        if path.endswith('/upload'):
            if self.refuse:
                raise RuntimeError('NPM API HTTP 400')
            self.uploads.append((path, data.decode(), content_type))
            end = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=397)
            self.certificates[0].update(domain_names=['*.' + DOMAIN], expires_on=end.strftime('%Y-%m-%d %H:%M:%S'))
            return {}
        if path == '/nginx/dead-hosts' and data is None:
            return self.hosts
        if path == '/nginx/dead-hosts':
            self.hosts.append({'id': 3, **data})
        else:
            self.hosts[0].update(data)
        return {}


class Own(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / 'nginx-proxy-manager').mkdir()
        self.folder = self.root / 'nginx-proxy-manager/authority'
        self.reloads = []
        for item in (patch.multiple(catalogue, PROVIDER='lan', DOMAIN=DOMAIN, HOST=HOST, ROUTER='192.0.2.1', STACKS=str(self.root), CONFIGURED=True, create=True),
                     patch.multiple(base, ROOT=self.root, WILDCARD='*.' + DOMAIN), patch.object(proxy, '_nginx', lambda *a: self.reloads.append(a)),
                     patch.object(base, 'load_setup', lambda: {'network': {'interface': 'eth0'}}),
                     patch.dict(os.environ, {'COLUMNS': '80', 'NO_COLOR': '1', 'LC_ALL': 'C.UTF-8'})):
            item.start()
            self.addCleanup(item.stop)

    def step(self, client, typed, router=(True,)):
        screen, router = io.StringIO(), list(router)
        typed = list(typed)
        with patch.object(own, 'network_uses_this_server', lambda: router.pop(0)), patch('builtins.input', lambda _p='': typed.pop(0)), \
                contextlib.redirect_stdout(screen):
            try:
                own.step(client)
                paused = False
            except proxy.interaction.Paused:
                paused = True
        self.assertEqual(typed, [])
        return screen.getvalue(), paused

    def test_the_whole_step(self):
        client = Client()
        text, paused = self.step(client, ['1'])
        self.assertFalse(paused)
        self.assertIn('  ✓ Certificate for *.office.home.arpa is ready\n\n  Install the certificate on every device. Open this address on the device:\n\n'
                      '    http://192.0.2.20/certificate\n\n  In your router, set the DNS server to 192.0.2.20.\n'
                      '  If the router cannot do this, set it on every device.\n\n  [1] Done, check it\n  [2] Pause installation\n', text)
        self.assertIn('✓ Checked with the DNS of your network: office.home.arpa leads to 192.0.2.20', text)
        self.assertEqual({path.name: oct(path.stat().st_mode & 0o777) for path in self.folder.iterdir()},
                         {'authority.crt': '0o644', 'certificate.crt': '0o644', 'authority.key': '0o600', 'certificate.key': '0o600'})
        path, body, kind = client.uploads[0]
        self.assertEqual(path, '/nginx/certificates/7/upload')
        self.assertIn('name="certificate_key"', body)
        self.assertNotIn((self.folder / 'authority.key').read_text(), body, 'the key of the authority never leaves the server')
        self.assertTrue(body.endswith('--' + kind.split('boundary=')[1] + '--\r\n'))
        host = client.hosts[0]
        self.assertEqual(host['domain_names'], [HOST])
        self.assertIn((self.folder / 'authority.crt').read_text(), host['advanced_config'])
        self.assertNotIn('PRIVATE', host['advanced_config'])
        self.assertIn('location = /certificate {\n    default_type text/html;', host['advanced_config'])
        self.assertIn('href="/certificate.crt"', host['advanced_config'])
        self.assertIn('location = /certificate.crt {', host['advanced_config'])
        # Again, after an interruption: nothing is made twice, a device that has the authority already keeps it.
        before = {path.name: path.read_text() for path in self.folder.iterdir()}
        self.assertTrue(self.step(client, ['2'])[1])
        self.assertEqual((before, len(client.uploads), len(client.hosts)), ({path.name: path.read_text() for path in self.folder.iterdir()}, 1, 1))

    def test_a_router_that_does_not_do_it(self):
        text, paused = self.step(Client(), ['1', '1', '2'], (False, False))
        self.assertFalse(paused)
        self.assertEqual(' '.join(text.split()).count('Only devices where you set it yourself find your services'), 2)
        self.assertIn('  [1] Check again\n  [2] I set it on every device, continue\n  [3] Pause installation\n', text)
        self.assertTrue(self.step(Client(), ['1', '3'], (False,))[1])

    def test_who_is_trusted(self):
        self.step(Client(), ['1'])
        authority, certificate = self.folder / 'authority.crt', self.folder / 'certificate.crt'
        self.assertEqual(openssl('verify', '-CAfile', authority, '-verify_hostname', 'vault.' + DOMAIN, certificate).returncode, 0)
        self.assertIn('CN', openssl('x509', '-in', certificate, '-noout', '-subject').stdout)
        (self.root / 'ext').write_text('subjectAltName=DNS:bank.example.com\n')
        openssl('req', '-newkey', 'rsa:2048', '-nodes', '-keyout', self.root / 'k', '-out', self.root / 'c', '-subj', '/CN=bank.example.com')
        openssl('x509', '-req', '-in', self.root / 'c', '-CA', authority, '-CAkey', self.folder / 'authority.key', '-set_serial', '5', '-extfile', self.root / 'ext', '-out', self.root / 'bad')
        self.assertTrue((self.root / 'bad').stat().st_size)
        self.assertNotEqual(openssl('verify', '-CAfile', authority, self.root / 'bad').returncode, 0, 'no certificate for another site')

    def test_renewal(self):
        client = Client()
        self.step(client, ['1'])
        authority, first = (self.folder / 'authority.crt').read_text(), (self.folder / 'certificate.crt').read_text()
        with patch.object(proxy, 'Npm', lambda: client):
            own.renew()
            self.assertEqual(len(client.uploads), 1, 'there is time')
            with patch.object(own, 'RENEW', 398):
                client.refuse = True
                proxy.renew_certificate()  # a failure does not stop the checks of the server
                self.assertEqual((self.folder / 'certificate.crt').read_text(), first, 'so that it is tried again')
                client.refuse = False
                proxy.renew_certificate()
        self.assertEqual((len(client.uploads), self.reloads), (2, [('-s', 'reload')]))
        self.assertNotEqual((self.folder / 'certificate.crt').read_text(), first)
        self.assertEqual((self.folder / 'authority.crt').read_text(), authority, 'nothing changes on the devices')

    def test_the_programs_of_this_server_trust_it(self):
        self.step(Client(), ['1'])

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'hello')

            def log_message(self, *_arguments):
                pass
        server = http.server.HTTPServer(('127.0.0.1', 0), Handler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(self.folder / 'certificate.crt', self.folder / 'certificate.key')
        server.socket = context.wrap_socket(server.socket, server_side=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        address = f'https://vault.{DOMAIN}:{server.server_address[1]}/'
        self.assertEqual(pinned_https.request(address, '127.0.0.1'), (200, 'hello'))
        with patch.object(catalogue, 'PROVIDER', 'duckdns'), self.assertRaises(OSError):
            pinned_https.request(address, '127.0.0.1')
        self.assertEqual(certificates.node_environment(), {'NODE_EXTRA_CA_CERTS': str(self.folder / 'authority.crt')})
        with patch.object(catalogue, 'PROVIDER', 'duckdns'):
            self.assertEqual((certificates.node_environment(), certificates.authority()), ({}, None))
        self.assertEqual(certificates.files(self.root, lambda folder, pattern: list(folder.glob(pattern))), [self.folder / 'certificate.crt'])

    def test_uptime_kuma_gets_it(self):
        from types import SimpleNamespace
        for provider, mounts in (('lan', 2), ('duckdns', 1)):
            app = SimpleNamespace(compose={'services': {'app': {'volumes': ['./data:/app/data'], 'environment': {}}}})
            with patch.object(catalogue, 'PROVIDER', provider):
                certificates.trusted_in(app)
            service = app.compose['services']['app']
            self.assertEqual((len(service['volumes']), 'NODE_EXTRA_CA_CERTS' in service['environment']), (mounts, mounts == 2))

    def test_who_uses_the_dns_of_this_server(self):
        for offered, answer, wanted in ((['192.0.2.20'], None, True), (['192.0.2.1'], {HOST}, True), (['192.0.2.1'], set(), False), (None, None, False)):
            with patch.object(dhcp_probe, 'dns_servers', lambda _i, found=offered: found), patch.object(domain_address, 'ask', lambda _s, _n, found=answer: found):
                self.assertEqual(own.network_uses_this_server(), wanted, (offered, answer))

    def test_the_download_can_break_nothing(self):
        with self.assertRaises(ValueError):
            default_site.ensure_download(Client().request, HOST, {'/certificate': ('text/html', "'; return 200")})


if __name__ == '__main__':
    unittest.main()
