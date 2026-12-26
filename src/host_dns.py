#!/usr/bin/env python3
"""Add/update only our managed entries in the host's hosts file.

The host must resolve its configured DuckDNS domain even when its default resolver is the
router or an external DNS. This avoids pointing the host's own resolver at
Pi-hole (which would break DNS whenever Docker/Pi-hole is down).
"""
import json
import os
import re
import sys
import tempfile
from pathlib import Path

from setup_config import load

BEGIN = '# BEGIN melSanKel LOCAL DOMAINS'
END = '# END melSanKel LOCAL DOMAINS'


def update_hosts(original: str, hostnames: list[str], ip: str, domain: str) -> str:
    if original.count(BEGIN) != original.count(END) or original.count(BEGIN) > 1:
        raise ValueError('Invalid melSanKel markers in /etc/hosts.')
    if BEGIN in original:
        a = original.index(BEGIN)
        b = original.index(END) + len(END)
        original = original[:a] + original[b:]
    pattern = re.compile(r'[a-z0-9-]+(?:\.[a-z0-9-]+)*\.' + re.escape(domain))
    names = sorted({name for name in hostnames if pattern.fullmatch(name)})
    block = '\n'.join([BEGIN] + [f'{ip} {name}' for name in names] + [END])
    return original.rstrip('\n') + '\n\n' + block + '\n'


CLOUD_NOTICE = "'manage_etc_hosts' as True"


def cloud_manages(hosts_text: str) -> bool:
    """True when cloud-init rewrites /etc/hosts from its template at every start."""
    return CLOUD_NOTICE in hosts_text


def write_atomic(target: Path, text: str) -> None:
    stat = target.stat()
    fd, tmp = tempfile.mkstemp(prefix='.hosts.melsankel-', dir=str(target.parent))
    try:
        with os.fdopen(fd, 'w') as out:
            out.write(text)
        os.chmod(tmp, stat.st_mode & 0o777)
        if os.geteuid() == 0:
            os.chown(tmp, stat.st_uid, stat.st_gid)
        os.replace(tmp, target)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def main():
    if len(sys.argv) not in (3, 4):
        raise SystemExit('Usage: host_dns.py apps.json /etc/hosts [cloud-init hosts template]')
    app_file, host_file = map(Path, sys.argv[1:3])
    template = Path(sys.argv[3]) if len(sys.argv) == 4 else None
    cfg = load()
    apps = json.loads(app_file.read_text())
    names = []
    from app_registry import is_user_app
    for app in apps:
        if is_user_app(app) and app.get('deployment') != 'deployed':
            continue
        if app.get('url'):
            names.append(app['hostname'])
        for route in app.get('routes', []):
            names.append(route[0])
    ip, domain = cfg["network"]["host_ip"], cfg["domain"]["name"]
    old = host_file.read_text()
    new = update_hosts(old, names, ip, domain)
    if new == old:
        print('  Local DNS on this server: already configured.')
    else:
        write_atomic(host_file, new)
        print(f'  Local DNS on this server: {len(set(names))} domains in /etc/hosts (system DNS unchanged).')
    # cloud-init builds /etc/hosts again from this template at every start and would drop the block.
    if template is not None and template.is_file() and cloud_manages(old):
        template_old = template.read_text()
        template_new = update_hosts(template_old, names, ip, domain)
        if template_new != template_old:
            write_atomic(template, template_new)
            print('  Local DNS on this server: kept after a restart (cloud-init template updated).')


if __name__ == '__main__':
    main()
