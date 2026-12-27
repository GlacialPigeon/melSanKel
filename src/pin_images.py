#!/usr/bin/env python3
"""`bash install.sh pin-images`: read version tags and digests of the core images from their registries.

Versions and digests are chosen by looking at the registry, not from memory (lesson of branch 4).
Without `--write` nothing is changed: the table and the JSON are shown. With `--write`
`image_audit.json` and `package_pins.json` are updated and the entries are marked verified.
Needs internet access; it is run on the server (the build environment cannot reach the registries).
"""
from __future__ import annotations

import argparse
import datetime
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import core_images

PACKAGE_PINS = HERE / 'package_pins.json'
# Chosen by the owner: not the newest tag but this one (30.6).
PREFERRED_TAG = {'wud/app': '9.7.0'}
# All eleven core images, including the three that arrive with Beszel and Homepage (5d).
CORE = (
    ('vaultwarden/app', 'vaultwarden/server', 'latest'),
    ('uptime-kuma/app', 'louislam/uptime-kuma', '2'),
    ('autokuma/app', 'ghcr.io/bigboot/autokuma', 'latest'),
    ('ntfy/app', 'binwiederhier/ntfy', 'latest'),
    ('wud/app', 'getwud/wud', '9.7.0'),
    ('pihole/app', 'pihole/pihole', 'latest'),
    ('nginx-proxy-manager/app', 'jc21/nginx-proxy-manager', 'latest'),
    ('mailpit/app', 'axllent/mailpit', 'latest'),
    ('beszel/app', 'henrygd/beszel', 'latest'),
    ('beszel/agent', 'henrygd/beszel-agent', 'latest'),
    ('homepage/app', 'ghcr.io/gethomepage/homepage', 'latest'),
    ('cloudflared/app', 'cloudflare/cloudflared', 'latest'),
    # Paperless and what it needs, in the versions that belong together.
    ('paperless/app', 'ghcr.io/paperless-ngx/paperless-ngx', 'latest'),
    ('paperless/db', 'postgres', '18'),
    ('paperless/redis', 'redis', '8'),
    ('paperless/gotenberg', 'gotenberg/gotenberg', '8.38'),
    ('paperless/tika', 'apache/tika', '3.3.1.0'),
    ('scanner/app', 'crazymax/samba', 'latest'),
    ('urbackup/app', 'uroni/urbackup-server', 'latest'),
    ('nextcloud/app', 'nextcloud', '35'),
    ('nextcloud/cron', 'nextcloud', '35'),
    ('nextcloud/db', 'postgres', '18'),
    ('nextcloud/redis', 'redis', '8'),
)
VERSION = re.compile(r'v?(\d+)\.(\d+)\.(\d+)')
ACCEPT = ', '.join((
    'application/vnd.oci.image.index.v1+json',
    'application/vnd.docker.distribution.manifest.list.v2+json',
    'application/vnd.oci.image.manifest.v1+json',
    'application/vnd.docker.distribution.manifest.v2+json'))
NEWEST = 12  # how many of the newest version tags are compared with the moving tag


class RegistryError(RuntimeError):
    pass


def fetch(url: str, headers: dict | None = None, method: str = 'GET') -> tuple[int, dict, bytes]:
    """One HTTPS request. Replaced in the tests."""
    request = urllib.request.Request(url, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, {k.lower(): v for k, v in response.headers.items()}, response.read()
    except urllib.error.HTTPError as error:
        return error.code, {k.lower(): v for k, v in error.headers.items()}, error.read()
    except (urllib.error.URLError, OSError) as error:
        raise RegistryError('Cannot reach ' + urllib.parse.urlsplit(url).netloc + ': ' + str(error)) from None


def split(repository: str) -> tuple[str, str, str]:
    """(registry host, API host, path) for a repository name."""
    if repository.startswith('ghcr.io/'):
        return 'ghcr.io', 'ghcr.io', repository[len('ghcr.io/'):]
    return 'docker.io', 'registry-1.docker.io', repository if '/' in repository else 'library/' + repository


def token(registry: str, path: str) -> str:
    if registry == 'ghcr.io':
        url = 'https://ghcr.io/token?scope=repository:' + path + ':pull'
    else:
        url = 'https://auth.docker.io/token?service=registry.docker.io&scope=repository:' + path + ':pull'
    status, _, body = fetch(url)
    if status != 200:
        raise RegistryError(f'{registry} refused an anonymous token for {path} (HTTP {status}).')
    return json.loads(body)['token']


def manifest(host: str, path: str, reference: str, bearer: str, method: str = 'GET') -> tuple[dict, bytes]:
    status, headers, body = fetch(f'https://{host}/v2/{path}/manifests/{reference}',
                                  {'Authorization': 'Bearer ' + bearer, 'Accept': ACCEPT}, method)
    if status != 200:
        raise RegistryError(f'{path}:{reference} is not available (HTTP {status}).')
    return headers, body


def digest_of(host: str, path: str, tag: str, bearer: str) -> str:
    headers, _ = manifest(host, path, tag, bearer, 'HEAD')
    value = headers.get('docker-content-digest', '')
    if not core_images.DIGEST.fullmatch(value):
        raise RegistryError(f'{path}:{tag} did not report a digest.')
    return value


def platforms_of(host: str, path: str, digest: str, bearer: str) -> list[str]:
    _, body = manifest(host, path, digest, bearer)
    items = json.loads(body).get('manifests', [])
    found = sorted({f"{item['platform']['os']}/{item['platform']['architecture']}" for item in items
                    if item.get('platform', {}).get('os') == 'linux'})
    return found


def newest_versions(tags: list[str], count: int = NEWEST) -> list[str]:
    versions = [t for t in tags if VERSION.fullmatch(t)]
    return sorted(versions, key=lambda t: tuple(int(n) for n in VERSION.fullmatch(t).groups()), reverse=True)[:count]


def list_tags(host: str, path: str, bearer: str) -> list[str]:
    status, _, body = fetch(f'https://{host}/v2/{path}/tags/list?n=10000', {'Authorization': 'Bearer ' + bearer})
    if status != 200:
        raise RegistryError(f'The tags of {path} cannot be listed (HTTP {status}).')
    return json.loads(body).get('tags') or []


def resolve(service: str, repository: str, wanted: str) -> dict:
    """Tag, digest and platforms for one image. A moving tag is replaced by the version tag with the same digest."""
    registry, host, path = split(repository)
    bearer = token(registry, path)
    moving = PREFERRED_TAG.get(service, wanted)
    digest = digest_of(host, path, moving, bearer)
    tag, note = moving, ''
    if not VERSION.fullmatch(moving):
        same = [v for v in newest_versions(list_tags(host, path, bearer)) if digest_of(host, path, v, bearer) == digest]
        if same:
            tag = same[0]
        else:
            note = f'No version tag among the {NEWEST} newest has the digest of "{moving}"; the moving tag stays.'
    return {'service': service, 'repository': repository, 'tag': tag, 'moving_tag': moving, 'digest': digest,
            'platforms': platforms_of(host, path, digest, bearer), 'note': note}


def package_version(package: str = '@bitwarden/cli') -> dict:
    status, _, body = fetch('https://registry.npmjs.org/' + package + '/latest')
    if status != 200:
        raise RegistryError(f'npm does not answer for {package} (HTTP {status}).')
    data = json.loads(body)
    return {'package': package, 'version': data['version'], 'node': data.get('engines', {}).get('node', '')}


def write(results: list[dict], package: dict | None, audit=core_images.AUDIT_PATH, pins=PACKAGE_PINS, today=None) -> None:
    today = today or datetime.date.today().isoformat()
    entries = core_images.load(audit)
    by_service = {item['service']: item for item in results}
    for item in entries:
        found = by_service.get(item['service'])
        if not found:
            continue
        if not set(core_images.PLATFORMS) <= set(found['platforms']):
            raise RegistryError(f"{item['service']}: the registry lists {found['platforms']}; amd64 and arm64 are both needed.")
        item.update({'tag': found['tag'], 'digest': found['digest'], 'platforms': list(core_images.PLATFORMS),
                     'verified': True, 'note': 'Read from the registry on ' + today + '.'})
    found = core_images.problems(entries)
    if found:
        raise RegistryError('; '.join(found))
    Path(audit).write_text(json.dumps(entries, indent=2) + '\n')
    if package:
        Path(pins).write_text(json.dumps({'bitwarden-cli': {'package': package['package'], 'version': package['version'],
                                                            'verified': True, 'note': 'Read from npm on ' + today + '.'}}, indent=2) + '\n')


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='pin-images', description=__doc__)
    parser.add_argument('--write', action='store_true', help='update image_audit.json and package_pins.json')
    parser.add_argument('--json', action='store_true', help='print the result as JSON only')
    args = parser.parse_args(argv)
    results, failures = [], []
    for service, repository, wanted in CORE:
        try:
            results.append(resolve(service, repository, wanted))
        except (RegistryError, ValueError, KeyError) as error:
            failures.append(f'{service}: {error}')
    package = None
    try:
        package = package_version()
    except (RegistryError, ValueError, KeyError) as error:
        failures.append(f'@bitwarden/cli: {error}')
    document = {'images': results, 'bitwarden_cli': package, 'failures': failures}
    if args.json:
        print(json.dumps(document, indent=2))
    else:
        for item in results:
            print(f"{item['service']:<26} {item['repository']}:{item['tag']}")
            print(f"{'':<26} {item['digest']}  {' '.join(item['platforms'])}")
            if item['note']:
                print(f"{'':<26} {item['note']}")
        if package:
            print(f"{'bitwarden-cli':<26} {package['package']}@{package['version']}  (node {package['node'] or '?'})")
        for line in failures:
            print('FAILED  ' + line, file=sys.stderr)
        print('\nSend this output (or run with --json) so the pins can be written.')
    if failures:
        return 1
    if args.write:
        write(results, package)
        print('image_audit.json and package_pins.json updated.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
