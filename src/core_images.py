"""The pinned images of the core services (20.2, 30.6).

`image_audit.json` is the one list. Every entry names a service (`slug/service`), the repository,
the version tag and the digest. Compose gets the literal reference `repository:tag@sha256:...`;
nothing is read from `.env`, so WUD can change the `image:` line of a stack and the generator never
puts the old one back.

`verified` is true only after `bash install.sh pin-images --write` read the entry from the registry.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

AUDIT_PATH = Path(__file__).with_name('image_audit.json')
DIGEST = re.compile(r'sha256:[0-9a-f]{64}')
TAG = re.compile(r'[A-Za-z0-9_][A-Za-z0-9._-]{0,127}')
REPOSITORY = re.compile(r'[a-z0-9]+([._-][a-z0-9]+)*(/[a-z0-9]+([._-][a-z0-9]+)*)+|[a-z0-9]+([._-][a-z0-9]+)*')
SERVICE = re.compile(r'[a-z0-9-]+/[a-z0-9-]+')
PLATFORMS = ('linux/amd64', 'linux/arm64')
MODES = ('verified', 'latest')
# The installation chooses once: the tested versions (default) or the newest ones. catalogue.configure() sets it.
MODE = 'verified'
# The newest version of the series the services are built for. For nearly every image that is `latest`. The `latest`
# tag of Uptime Kuma is still version 1 on Docker Hub (found on a test VM: 1.23.17), while AutoKuma and the monitors
# need version 2, which is published under `2`.
# Nextcloud goes up one major version at a time (`mlsk nextcloud upgrade`). Paperless does not work with Tika 4, and a newer PostgreSQL cannot read the data of an older one.
LATEST_TAG = {'louislam/uptime-kuma': '2', 'postgres': '18', 'redis': '8', 'gotenberg/gotenberg': '8', 'apache/tika': '3.3.1.0', 'nextcloud': '35'}


def set_mode(mode: str) -> None:
    global MODE
    if mode not in MODES:
        raise ValueError('The image mode is verified or latest.')
    MODE = mode


def load(path: Path | None = None) -> list[dict]:
    return json.loads((path or AUDIT_PATH).read_text())


def entry(service: str, entries: list[dict] | None = None) -> dict:
    for item in load() if entries is None else entries:
        if item['service'] == service:
            return item
    raise KeyError('No pinned image for ' + service)


def reference(item: dict, mode: str | None = None) -> str:
    """The literal `image:` value.

    Verified: `repository:tag@digest` (without a digest only the tag is pinned).
    Latest: `repository:latest` (see LATEST_TAG for the exception), nothing is pinned; WUD still watches the digest
    of that tag.
    """
    if (mode or MODE) == 'latest':
        return item['repository'] + ':' + LATEST_TAG.get(item['repository'], 'latest')
    base = item['repository'] + ':' + item['tag']
    return base + '@' + item['digest'] if item.get('digest') else base


def ref(service: str, repository: str | None = None, entries: list[dict] | None = None) -> str:
    item = entry(service, entries)
    if repository is not None and item['repository'] != repository:
        raise ValueError(f'{service}: the service uses {repository} but the pinned image is {item["repository"]}.')
    return reference(item)


def problems(entries: list[dict]) -> list[str]:
    """What is wrong with the list; an empty list means every entry can be used."""
    found, seen = [], set()
    for item in entries:
        name = str(item.get('service', '?'))
        if not SERVICE.fullmatch(name):
            found.append(f'{name}: the service must look like slug/service.')
        if name in seen:
            found.append(f'{name}: listed twice.')
        seen.add(name)
        if not REPOSITORY.fullmatch(str(item.get('repository', ''))):
            found.append(f'{name}: the repository is not valid.')
        if not TAG.fullmatch(str(item.get('tag', ''))):
            found.append(f'{name}: the tag is not valid.')
        digest = item.get('digest')
        if digest is not None and not DIGEST.fullmatch(str(digest)):
            found.append(f'{name}: the digest is not sha256:<64 hex digits>.')
        if digest is None and item.get('verified'):
            found.append(f'{name}: a verified entry needs a digest.')
        if not set(PLATFORMS) <= set(item.get('platforms', [])):
            found.append(f'{name}: both linux/amd64 and linux/arm64 must be listed.')
    return found


def unverified(entries: list[dict] | None = None) -> list[str]:
    return [item['service'] for item in (load() if entries is None else entries) if not item.get('verified')]


def references(platform: str, entries: list[dict] | None = None, mode: str | None = None) -> list[tuple[str, str]]:
    """(service, reference) for every entry that exists for the platform."""
    return [(item['service'], reference(item, mode)) for item in (load() if entries is None else entries)
            if platform in item.get('platforms', [])]


def display_name(service: str) -> str:
    """`Beszel` for `beszel/app`, `Beszel agent` for `beszel/agent`: the label in the service file and the part of it."""
    import plugins
    slug, _, part = service.partition('/')
    name = next((module.LABEL for module in plugins.load('services') if module.ID == slug), slug)
    return name if part in ('', 'app') else f'{name} {part}'


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='core_images')
    sub = parser.add_subparsers(dest='command', required=True)
    listing = sub.add_parser('list')
    listing.add_argument('--platform', required=True, choices=PLATFORMS)
    listing.add_argument('--mode', choices=MODES, default='verified')
    sub.add_parser('check')
    args = parser.parse_args(argv)
    entries = load()
    if args.command == 'list':
        import catalogue
        wanted = catalogue.core_slugs() if catalogue.CONFIGURED else {service.partition('/')[0] for service, _ in references(args.platform, entries)}
        for service, value in references(args.platform, entries, args.mode):
            if service.partition('/')[0] not in wanted:
                continue
            print(f'{service}\t{value}\t{display_name(service)}')
        return 0
    found = problems(entries)
    for line in found:
        print(line, file=sys.stderr)
    return 1 if found else 0


if __name__ == '__main__':
    sys.exit(main())
