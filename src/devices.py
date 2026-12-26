"""Devices of the person with a web page of their own, such as a NAS or a printer (`mlsk app wizard`, the third choice).

Nothing of a device runs here: it gets an address with HTTPS in Nginx Proxy Manager, and when wanted a monitor in Uptime Kuma and a link on
Homepage. So it is no application with a folder; `_lab/devices.json` holds what the person answered."""
from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
import tempfile
from pathlib import Path

import file_owner
from app_generate_autokuma import MONITOR_STATUSES
from app_manifest import DEFAULT_GROUP, PLAIN_ICON

FILE = '_lab/devices.json'
WEB = re.compile(r'(?:(https?)://)?([^\s/:]+)(?::(\d{1,5}))?(/\S*)?')


def read(root) -> list[dict]:
    """[{slug, name, subdomain, scheme, host, port, path, kuma, homepage}]; `homepage` is {group, icon, description} or None."""
    path = Path(root) / FILE
    return json.loads(path.read_text(encoding='utf-8'))['devices'] if path.exists() else []


def _write(root, devices) -> None:
    path = Path(root) / FILE
    fd, temporary = tempfile.mkstemp(prefix='.devices-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump({'version': 1, 'devices': devices}, stream, indent=2, ensure_ascii=False)
            stream.write('\n')
        os.chmod(temporary, 0o640)
        file_owner.as_folder(temporary, path)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def find(root, slug) -> dict | None:
    return next((device for device in read(root) if device['slug'] == slug), None)


def save(root, device) -> None:
    _write(root, [*(other for other in read(root) if other['slug'] != device['slug']), device])


def forget(root, slug) -> None:
    _write(root, [device for device in read(root) if device['slug'] != slug])


def parse(text, server='') -> dict:
    """{scheme, host, port, path} of `http://192.168.1.50:5000`. Raises ValueError with what to write instead. `server`: the address of
    this server, whose own web ports are Nginx Proxy Manager: an address that leads back to itself never answers."""
    match = WEB.fullmatch(text.strip())
    if not match:
        raise ValueError('write it as your browser shows it')
    scheme, host, port, path = match.groups()
    port = int(port) if port else 443 if scheme == 'https' else 80
    try:
        address = ipaddress.IPv4Address(host)
    except ValueError:  # a name such as nas.local is known to the computers at home, not to the containers
        raise ValueError('use its IP address instead of a name') from None
    if address.is_global or address.is_loopback or address.is_unspecified or address.is_multicast or not 1 <= port <= 65535:
        raise ValueError('this is not an address in your network')
    if host == server and port in (80, 443):
        raise ValueError('this is the address of the server itself')
    return {'scheme': scheme or 'http', 'host': host, 'port': port, 'path': path if path and path != '/' else ''}


def answers(target, timeout=5) -> bool:
    try:
        with socket.create_connection((target['host'], target['port']), timeout=timeout):
            return True
    except OSError:
        return False


def where(target) -> str:
    """The address of the device in the network, as a person writes it."""
    usual = {'http': 80, 'https': 443}[target['scheme']]
    return f"{target['scheme']}://{target['host']}" + ('' if target['port'] == usual else f":{target['port']}") + target['path']


def hostname(device, domain) -> str:
    return device['subdomain'] + '.' + domain


def url(device, domain) -> str:
    return 'https://' + hostname(device, domain) + device['path']


def homepage_entries(root, domain) -> list[dict]:
    """The devices as Homepage reads the register of the applications."""
    return [{'slug': device['slug'], 'name': device['name'], 'url': url(device, domain), 'always': False, 'deployment': 'deployed',
             'integrations': {'homepage': True}, 'group': device['homepage'].get('group', DEFAULT_GROUP), 'icon': device['homepage'].get('icon', PLAIN_ICON),
             'description': device['homepage'].get('description', '')}
            for device in read(root) if device['homepage']]


def monitor(device, domain) -> str:
    """The file that AutoKuma makes the monitor from."""
    return json.dumps({'type': 'http', 'name': device['name'], 'url': url(device, domain), 'interval': 60, 'max_retries': 2, 'maxredirects': 0, 'active': True,
                       'accepted_statuscodes': list(MONITOR_STATUSES), 'description': 'melSanKel: a device in your network.'}, indent=2, ensure_ascii=False) + '\n'
