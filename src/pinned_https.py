"""HTTPS request to a fixed address, with the real host name for TLS and the Host header.

The device that runs melSanKel does not have to use Pi-hole for its own lookups.
Checks and notifications therefore connect to the device address directly and
still verify the certificate for the application name, like any other client.
"""
from __future__ import annotations

import http.client
import socket
import urllib.parse

import certificates


class _Connection(http.client.HTTPSConnection):
    def __init__(self, host, address, port, timeout, context):
        super().__init__(host, port, timeout=timeout, context=context)
        self._address = address

    def connect(self):
        sock = socket.create_connection((self._address, self.port), self.timeout)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


def request(url, address, *, method='GET', headers=None, data=None, timeout=10, limit=65536):
    """(status, text) of one request; redirects are not followed.

    Failures are OSError (including ssl.SSLError); HTTP protocol errors are
    turned into OSError so callers handle a single family.
    """
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != 'https' or not parts.hostname:
        raise ValueError('Use an https:// address.')
    path = (parts.path or '/') + ('?' + parts.query if parts.query else '')
    connection = _Connection(parts.hostname, address, parts.port or 443, timeout, certificates.context())
    try:
        connection.request(method, path, body=data, headers=headers or {})
        reply = connection.getresponse()
        return reply.status, reply.read(limit).decode('utf-8', 'replace')
    except http.client.HTTPException as exc:
        raise OSError(exc.__class__.__name__) from exc
    finally:
        connection.close()
