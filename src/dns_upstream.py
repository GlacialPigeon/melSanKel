#!/usr/bin/env python3
"""Can Pi-hole resolve public names? (found on a virtual machine whose network allowed DNS only to its gateway)

Pi-hole asks 9.9.9.9 by default. Some networks (virtual switches, strict routers, company networks) drop DNS to
anything but their own server. Then Pi-hole and every container that uses it fail to resolve public names, and
step 6 dies late with a confusing message from pip. This checks it early:

* `repair` (step 4, root): when Pi-hole cannot resolve but one of the DNS servers of this network can, Pi-hole is
  switched to the servers of this network (`mlsk config set dns.upstream`).
  With `quiet` nothing is said when all is well: step 4 has one line for everything it checked about DNS.
* `check` (step 6, as the owner): changes nothing; stops with the exact command when public names do not resolve.

Everything that touches the network goes through `resolves(server)` so the rules are checked offline.
"""
from __future__ import annotations

import ipaddress
import json
import secrets
import socket
import struct
import subprocess
import sys
import time
from pathlib import Path

NAME = 'pypi.org'                      # the first public name a container needs (certbot plugin, step 6)
RESOLV_FILES = ('/run/systemd/resolve/resolv.conf', '/etc/resolv.conf')
ATTEMPTS = 2
TIMEOUT = 3
PTR = 12                               # the type of a question that asks for the name of an address


def build_query(name: str, identifier: int, kind: int = 1) -> bytes:
    question = b''.join(bytes([len(label)]) + label.encode('ascii') for label in name.split('.')) + b'\0' + struct.pack('!HH', kind, 1)
    return struct.pack('!HHHHHH', identifier, 0x0100, 1, 0, 0, 0) + question


def answered(data: bytes, identifier: int) -> bool:
    """True for a successful reply that has at least one answer."""
    try:
        received, flags, _, answers, _, _ = struct.unpack_from('!HHHHHH', data)
    except struct.error:
        return False
    return received == identifier and bool(flags & 0x8000) and (flags & 0x000f) == 0 and answers > 0


def resolves(server: str, name: str = NAME, *, timeout: float = TIMEOUT, attempts: int = 1, kind: int = 1) -> bool:
    for _ in range(attempts):
        identifier = secrets.randbits(16)
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as connection:
                connection.settimeout(timeout)
                connection.sendto(build_query(name, identifier, kind), (server, 53))
                data, peer = connection.recvfrom(65535)
            if peer[0] == server and answered(data, identifier):
                return True
        except (OSError, ValueError):
            pass
    return False


def host_resolvers(files=RESOLV_FILES) -> list[str]:
    """The DNS servers this network gave the host, without loopback (the stub of systemd-resolved) and IPv6."""
    found: list[str] = []
    for path in files:
        try:
            lines = Path(path).read_text().splitlines()
        except OSError:
            continue
        for line in lines:
            parts = line.split()
            if len(parts) >= 2 and parts[0] == 'nameserver':
                address = parts[1]
                try:
                    socket.inet_aton(address)
                except OSError:
                    continue
                if address.count('.') == 3 and not address.startswith(('127.', '0.')) and address not in found:
                    found.append(address)
    return found


def plan(host_ip: str, upstreams: list[str], resolvers: list[str], can=resolves) -> dict:
    """{'state': 'ok'} | {'state': 'pihole'} | {'state': 'replace', 'servers': [...]} | {'state': 'none'}."""
    if can(host_ip, attempts=ATTEMPTS):
        return {'state': 'ok'}
    if any(can(server) for server in upstreams):
        return {'state': 'pihole'}
    usable = [server for server in resolvers if server != host_ip and can(server)]
    if usable:
        return {'state': 'replace', 'servers': usable[:2]}
    return {'state': 'none'}


def _pihole_setting(*value) -> str:
    """Read or change `dns.revServers` with Pi-hole's own command: it stays in the settings of Pi-hole, where the person can change it too."""
    done = subprocess.run(['docker', 'exec', 'mlsk-pihole', 'pihole-FTL', '--config', 'dns.revServers', *value], capture_output=True, text=True, check=False)
    return done.stdout.strip() if done.returncode == 0 else ''


def _prefix(interface: str, host_ip: str) -> int:
    found = subprocess.run(['ip', '-j', '-4', 'addr', 'show', 'dev', interface], capture_output=True, text=True, check=False).stdout
    return next(int(item['prefixlen']) for nic in json.loads(found or '[]') for item in nic.get('addr_info', []) if item.get('local') == host_ip)


def device_names(network: dict, *, can=resolves, prefix=_prefix, setting=_pihole_setting, sleep=time.sleep) -> bool:
    """Pi-hole shows the names of the devices when it can ask the router for them. Not every router knows them, so the router is asked
    first (for this server and for itself). What the person has set stays. True when it was turned on; there is nothing to say otherwise."""
    host, router = network['host_ip'], network['gateway']
    try:
        if not any(can(router, ipaddress.ip_address(address).reverse_pointer, kind=PTR) for address in (host, router)) or setting() != '[]':
            return False
        home = ipaddress.ip_interface(f'{host}/{prefix(network["interface"], host)}').network
        if not home.is_private:
            return False
        for value, result in (([f'true,{home},{router}'], True), ([], False)):
            setting(json.dumps(value))
            for _ in range(10):  # Pi-hole starts again with the new setting, a moment after it was changed
                sleep(3)
                if can(host):
                    return result
    except (OSError, ValueError, StopIteration):
        pass  # names are a convenience, the installation goes on without them
    return False


def _upstreams(stacks: str) -> list[str]:
    import final_summary
    return [part for part in final_summary.pihole_upstream(stacks).split(';') if part]


def run(mode: str, root: str, *, can=resolves, resolvers=None, upstreams=None, host_ip=None, apply=None, quiet=False, names=None) -> int:
    sys.path.insert(0, str(Path(root) / 'src'))
    from terminal_format import Progress, command_block, output as print, status
    if host_ip is None or upstreams is None:
        from setup_config import load
        config = load()
        host_ip = config['network']['host_ip'] if host_ip is None else host_ip
        # `root` is the clone of the installer; Pi-hole's settings live in the data folder.
        upstreams = _upstreams(config['paths']['stacks_dir']) if upstreams is None else upstreams
        names = names or (lambda: device_names(config['network'], can=can))
    resolvers = host_resolvers() if resolvers is None else resolvers
    with Progress('Checking DNS') as progress:
        result = plan(host_ip, upstreams, resolvers, can)
        if mode == 'repair' and result['state'] == 'ok' and names:names()
        progress.clear()
    state = result['state']
    if state == 'ok':
        if not quiet:
            status('  ✓', 'Pi-hole resolves public names', 'success')
        return 0
    if state == 'pihole':
        status('  ✗', 'Pi-hole does not resolve public names, although its upstream servers do.', 'error')
        command_block('mlsk logs pihole', 'bash install.sh continue')
        return 1
    if state == 'none':
        status('  ✗', 'No DNS server of this network resolves public names (' + NAME + ').', 'error')
        print('  The server needs internet access with working DNS. Check the network, then resume:')
        command_block('bash install.sh continue')
        return 1
    servers = ','.join(result['servers'])
    shown = ', '.join(upstreams)
    if mode != 'repair':
        status('  ✗', f'Pi-hole cannot resolve public names: this network does not let it reach {shown}.', 'error')
        print('  The DNS server of this network works. Make Pi-hole use it, then resume:')
        command_block(f'sudo mlsk config set dns.upstream {servers}', 'bash install.sh continue')
        return 1
    status('  !', f'This network does not let Pi-hole reach {shown}. Pi-hole will ask the DNS server of this network instead: {servers}', 'warning')
    apply = apply or (lambda value: subprocess.run(['mlsk', 'config', 'set', 'dns.upstream', value], check=False).returncode == 0)
    if not apply(servers) or not can(host_ip, attempts=ATTEMPTS):
        status('  ✗', 'Pi-hole still does not resolve public names.', 'error')
        command_block('mlsk logs pihole', 'bash install.sh continue')
        return 1
    if names:names()
    if not quiet:
        status('  ✓', f'Pi-hole resolves public names through {servers}', 'success')
    return 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    quiet = argv[2:] == ['quiet']
    if len(argv) != 2 + quiet or argv[0] not in ('repair', 'check'):
        print('usage: dns_upstream.py repair|check ROOT [quiet]', file=sys.stderr)
        return 2
    return run(argv[0], argv[1], quiet=quiet)


if __name__ == '__main__':
    sys.exit(main())
