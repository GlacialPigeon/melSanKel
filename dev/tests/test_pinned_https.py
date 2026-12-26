#!/usr/bin/env python3
"""Checks and notifications reach the services through the device address, not the system resolver.

Offline: a local TLS server stands in for Nginx Proxy Manager. The certificate is valid only
for the name vault.example.org, and the name does not exist in DNS, so the test passes only if
the connection goes to the given address while the name is still verified.
"""
import http.server
import ssl
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'dev/tests')]
import pinned_https
import selftest

seen = {}


class Handler(http.server.BaseHTTPRequestHandler):
    def _answer(self):
        seen.update(host=self.headers['Host'], path=self.path, agent=self.headers.get('User-Agent'), method=self.command,
                    body=self.rfile.read(int(self.headers.get('Content-Length') or 0)))
        body = b'{"healthy": true}'
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = _answer

    def log_message(self, *args):
        pass


with tempfile.TemporaryDirectory(prefix='melsankel-tls-') as temp:
    cert, key = Path(temp) / 'cert.pem', Path(temp) / 'key.pem'
    subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '2', '-subj', '/CN=vault.example.org',
                    '-addext', 'subjectAltName=DNS:vault.example.org', '-keyout', str(key), '-out', str(cert)],
                   check=True, capture_output=True)
    server = http.server.HTTPServer(('127.0.0.1', 0), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()

    real_default = ssl.create_default_context

    def trusting(*args, **kwargs):
        return real_default(cafile=str(cert))

    ssl.create_default_context = trusting
    try:
        url = f'https://vault.example.org:{port}/path?x=1'
        status, body = pinned_https.request(url, '127.0.0.1', headers={'User-Agent': 'check'})
        assert status == 200 and '"healthy"' in body
        assert seen['host'] == f'vault.example.org:{port}' and seen['path'] == '/path?x=1' and seen['agent'] == 'check'

        status, _ = pinned_https.request(url, '127.0.0.1', method='POST', data=b'hello', headers={'Title': 'T'})
        assert status == 200 and seen['method'] == 'POST' and seen['body'] == b'hello'
        print('PINNED HTTPS OK: connects to the given address, verifies the application name, sends Host, POST body')

        # A certificate for another name is refused even though the address answers.
        try:
            pinned_https.request(f'https://other.example.org:{port}/', '127.0.0.1')
        except ssl.SSLError:
            pass
        else:
            raise AssertionError('A certificate for another name must be refused')
        try:
            pinned_https.request('http://vault.example.org/', '127.0.0.1')
        except ValueError:
            pass
        else:
            raise AssertionError('Plain http must be refused')
        print('PINNED HTTPS OK: wrong name and plain http are refused')

        # The selftest default goes to the device address, never through the resolver.
        calls = []
        real_request = pinned_https.request
        pinned_https.request = lambda url, address, **kw: calls.append((url, address)) or (200, 'ok')
        try:
            ctx = selftest.Context({'domain': {'name': 'example.org'}, 'network': {'host_ip': '192.0.2.20'}}, temp)
            assert ctx.http('https://vault.example.org/') == (200, 'ok')
        finally:
            pinned_https.request = real_request
        assert calls == [('https://vault.example.org/', '192.0.2.20')], calls
        print('SELFTEST OK: HTTPS checks connect to the device address')
    finally:
        ssl.create_default_context = real_default
        server.shutdown()
        server.server_close()
print('PINNED HTTPS TEST OK')
