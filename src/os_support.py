#!/usr/bin/env python3
"""Which systems melSanKel installs on (R13, 10.3, 11.3), and the package sources that follow from the system.

The list of releases is `supported_systems.json` and nothing else. A system is

- `supported`    a listed release (Debian 13, Ubuntu 26.04 LTS),
- `derivative`   a system whose base (ID_LIKE and the base codename) is a listed release, such as Raspberry Pi OS,
- `untested`     a Debian or Ubuntu release that is not listed: it works only after the owner confirms it,
- `unsupported`  anything else, and every processor or userland that is not ARM64 or AMD64. The setup stops.

Command line (used by the scripts):

    os_support.py check              exit 1 with the reason when the system is not usable
    os_support.py source docker      print the repository family and codename: `debian trixie`
    os_support.py fingerprint NAME   print the pinned fingerprint of a signing key
    os_support.py verify-key NAME FILE   exit 1 unless FILE holds the pinned key
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import packages

HERE = Path(__file__).resolve().parent
MACHINES = {'aarch64': 'arm64', 'arm64': 'arm64', 'x86_64': 'amd64', 'amd64': 'amd64'}
FAMILIES = ('ubuntu', 'debian')


def releases() -> dict:
    return json.loads((HERE / 'supported_systems.json').read_text())


def supported_text() -> str:
    data = releases()
    names = [release['name'] for family in data['releases'].values() for release in family.values()]
    architectures = ' and '.join(data['architectures'].values())
    return f"{' and '.join(names)} on {architectures}"


def parse(text: str) -> dict[str, str]:
    values = {}
    for line in text.splitlines():
        if '=' in line and not line.lstrip().startswith('#'):
            key, value = line.split('=', 1)
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def read(path: str = '/etc/os-release') -> dict[str, str]:
    try:
        return parse(Path(path).read_text(encoding='utf-8'))
    except OSError:
        return {}


def userland_architecture() -> str:
    """The architecture of the installed packages (`dpkg`), not of the kernel: a 64-bit kernel can run a 32-bit system."""
    try:
        return subprocess.run(packages.ARCHITECTURE, capture_output=True, text=True,
                              timeout=10).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return ''


def classify(release: dict[str, str]) -> dict:
    """`status`, `family` (debian or ubuntu, the repository family), `codename`, `label` of a system."""
    ident = release.get('ID', '').lower()
    version = release.get('VERSION_ID', '')
    like = release.get('ID_LIKE', '').lower().split()
    label = release.get('PRETTY_NAME') or f'{ident} {version}'.strip() or 'an unknown system'
    table = releases()['releases']
    if ident in table and version in table[ident]:
        return {'status': 'supported', 'family': ident, 'codename': table[ident][version]['codename'], 'label': label}
    family = ident if ident in FAMILIES else next((word for word in FAMILIES if word in like), '')
    if not family:
        return {'status': 'unsupported', 'family': '', 'codename': '', 'label': label,
                'reason': 'it is not based on Debian or Ubuntu, so the Docker and Tailscale package sources do not fit'}
    # A derivative names the codename of its base: Ubuntu derivatives UBUNTU_CODENAME, others VERSION_CODENAME.
    codename = (release.get('UBUNTU_CODENAME') if family == 'ubuntu' else '') or release.get('VERSION_CODENAME', '')
    codename = codename.lower()
    if not re.fullmatch(r'[a-z][a-z0-9-]*', codename or ''):
        return {'status': 'unsupported', 'family': family, 'codename': '', 'label': label,
                'reason': 'its release name is not known, so the package sources cannot be chosen'}
    if any(entry['codename'] == codename for entry in table.get(family, {}).values()):
        return {'status': 'derivative', 'family': family, 'codename': codename, 'label': label}
    return {'status': 'untested', 'family': family, 'codename': codename, 'label': label}


def assess(release: dict[str, str], machine: str, userland: str) -> dict:
    """The verdict for this server: the system and the architecture of the processor and of the installed system."""
    result = classify(release)
    arch = MACHINES.get(machine, '')
    found = f'{result["label"]} on {userland or machine or "an unknown processor"}'
    problem = ''
    if not arch:
        problem = f'the processor type {machine or "unknown"} is not supported'
    elif userland and userland != arch:
        problem = (f'the kernel is {arch} but the installed system is {userland}. '
                   'A 32-bit system on a 64-bit kernel is not supported; install a 64-bit system')
    elif not userland:
        problem = 'the architecture of the installed packages could not be read'
    if problem:
        result.update(status='unsupported', reason=problem)
    result['found'] = found
    result['architecture'] = arch
    return result


def refusal(result: dict) -> str:
    reason = f' ({result["reason"]})' if result.get('reason') else ''
    return (f'This server runs {result["found"]}{reason}. melSanKel supports {supported_text()}. '
            'Nothing was changed.')


def untested_warning(result: dict) -> str:
    return (f'{result["label"]} is not on the list of tested systems ({supported_text()}). '
            f'The Docker and Tailscale packages for "{result["codename"]}" are used, but melSanKel was not tested on it.')


def current() -> dict:
    import platform
    return assess(read(), platform.machine(), userland_architecture())


# --- Package sources and signing keys (R5, R15) --------------------------------------------------

def fingerprint(name: str) -> str:
    return json.loads((HERE / 'apt_keys.json').read_text())[name]['fingerprint']


def key_fingerprints(path: str) -> list[str]:
    """The fingerprints of the primary keys in a key file, read in a temporary key ring: nothing is created in
    the home folder of the user (R15)."""
    with tempfile.TemporaryDirectory(prefix='melsankel-gpg-') as home:
        out = subprocess.run(['gpg', '--homedir', home, '--batch', '--no-tty', '--show-keys', '--with-colons', path],
                             capture_output=True, text=True, timeout=30)
    found, primary = [], False
    for line in out.stdout.splitlines():
        fields = line.split(':')
        if fields[0] == 'pub':
            primary = True
        elif fields[0] == 'sub':
            primary = False
        elif fields[0] == 'fpr' and primary:
            found.append(fields[9])
            primary = False
    return found


def key_matches(name: str, path: str) -> bool:
    return fingerprint(name) in key_fingerprints(path)


def model() -> str:
    """The name of the board, for example "Raspberry Pi 4 Model B"; empty on an ordinary computer."""
    path = Path('/proc/device-tree/model')
    return path.read_bytes().rstrip(b'\0').decode(errors='replace') if path.exists() else ''


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    action = argv[0] if argv else ''
    if action == 'check':
        result = current()
        if result['status'] == 'unsupported':
            print(refusal(result), file=sys.stderr)
            return 1
        return 0
    if action == 'source' and len(argv) == 2:
        result = current()
        if result['status'] == 'unsupported':
            print(refusal(result), file=sys.stderr)
            return 1
        print(result['family'], result['codename'])
        return 0
    if action == 'fingerprint' and len(argv) == 2:
        print(fingerprint(argv[1]))
        return 0
    if action == 'verify-key' and len(argv) == 3:
        return 0 if key_matches(argv[1], argv[2]) else 1
    print('usage: os_support.py check | source NAME | fingerprint NAME | verify-key NAME FILE', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main())
