#!/usr/bin/env python3
"""Izoliran pregled Docker Compose zdruzevanja za melSanKel App Manager.

Ne bere ali spreminja repozitorija, uporabniskih Compose projektov ali Docker
kontejnerjev. Ustvari samo zacasne testne datoteke in izvaja 'docker compose config'.
Ne izpisuje surove zdruzene konfiguracije (ta bi lahko vsebovala skrivnosti).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

BASE = '''services:
  web:
    image: nginx:1.28
    labels:
      example.owner: "user"
    environment:
      LANG: C
      SHARED: base
    ports:
      - "127.0.0.1:18080:80"
    volumes:
      - ./html:/usr/share/nginx/html:ro
  db:
    image: mariadb:11.4
    volumes:
      - db-data:/var/lib/mysql
volumes:
  db-data:
'''
SINGLE = '''services:
  web:
    image: nginx:1.28
'''
LIST_LABELS = BASE.replace('''    labels:
      example.owner: "user"''', '''    labels:
      - "example.owner=user"
      - "example.role=frontend"''')
MANAGED = '''services:
  web:
    labels:
      wud.watch: "true"
      wud.watch.digest: "true"
  db:
    labels:
      wud.watch: "true"
      wud.watch.digest: "true"
'''
MANAGED_SINGLE = '''services:
  web:
    labels:
      wud.watch: "true"
      wud.watch.digest: "true"
'''
OVERRIDE_YAML = '''services:
  web:
    labels:
      example.source: first
    environment:
      SHARED: first
      NEW_VALUE: retained
'''
OVERRIDE_YML = '''services:
  web:
    labels:
      example.source: second
    environment:
      SHARED: second
'''
RESTORE = '''services:
  web:
    image: nginx:1.27
  db:
    image: mariadb:11.3
'''
FALSE_LABEL = '''services:
  web:
    labels:
      wud.watch: "false"
'''
IMAGE_OVERRIDE = '''services:
  web:
    image: nginx:1.27
'''
ORDER = ('compose.yaml', 'compose.override.yaml', 'compose.override.yml',
         'compose.restore.yaml', 'compose.melsankel.yaml')


class CheckFailure(Exception):
    pass


def ensure(condition: bool, message: str) -> None:
    if not condition:
        raise CheckFailure(message)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def create_files(directory: Path, definitions: dict[str, str]) -> dict[str, str]:
    directory.mkdir(parents=True, exist_ok=False)
    (directory / 'html').mkdir()
    (directory / '.env').write_text('', encoding='utf-8')
    result = {}
    for filename, content in definitions.items():
        ensure(filename in ORDER, 'nepričakovano ime testne datoteke')
        path = directory / filename
        path.write_text(content, encoding='utf-8')
        result[filename] = digest(path)
    return result


def docker_config(directory: Path, definitions: dict[str, str], *,
                  include: tuple[str, ...] | None = None) -> dict:
    files = include or tuple(x for x in ORDER if x in definitions)
    cmd = ['docker', 'compose', '--project-directory', str(directory),
           '--env-file', str(directory / '.env')]
    for name in files:
        ensure(name in definitions, 'test zahteva neobstoječo datoteko')
        cmd.extend(['-f', str(directory / name)])
    cmd.extend(['config', '--format', 'json'])
    # Stderr and stdout are deliberately never echoed to the terminal.
    env = dict(os.environ)
    env['COMPOSE_PROJECT_NAME'] = 'mlsk-merge-isolated'
    try:
        completed = subprocess.run(cmd, cwd=directory, env=env,
                                   capture_output=True, timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise CheckFailure('Docker Compose ni izvedel preverjanja: ' + type(exc).__name__) from None
    ensure(completed.returncode == 0, 'docker compose config je zavrnil testno konfiguracijo')
    try:
        result = json.loads(completed.stdout)
    except (UnicodeError, ValueError):
        raise CheckFailure('Docker Compose ni vrnil veljavnega JSON') from None
    ensure(isinstance(result, dict), 'Compose ni vrnil objekta')
    return result


def config(root: Path, title: str, definitions: dict[str, str], *,
           include: tuple[str, ...] | None = None) -> dict:
    folder = root / title
    original = create_files(folder, definitions)
    data = docker_config(folder, definitions, include=include)
    ensure(all(digest(folder / name) == original[name] for name in original),
           'Docker Compose je spremenil vhodno datoteko')
    return data


def services(data: dict) -> dict:
    result = data.get('services')
    ensure(isinstance(result, dict), 'manjkajo storitve')
    return result


def labels(service: dict) -> dict:
    value = service.get('labels')
    ensure(isinstance(value, dict), 'manjkajo normalizirane oznake')
    return value


def wud(service: dict) -> None:
    value = labels(service)
    for name in ('wud.watch', 'wud.watch.digest'):
        ensure(value.get(name) == 'true', 'manjka ali je napačna oznaka ' + name)


def test01(root):
    s = services(config(root, '01-single', {'compose.yaml': SINGLE,
                                              'compose.melsankel.yaml': MANAGED_SINGLE}))
    ensure(set(s) == {'web'}, 'napačne storitve')
    wud(s['web'])


def test02(root):
    s = services(config(root, '02-multi', {'compose.yaml': BASE,
                                             'compose.melsankel.yaml': MANAGED}))
    ensure(set(s) == {'web', 'db'}, 'izgubljena storitev')
    for service in s.values():
        wud(service)


def test03(root):
    s = services(config(root, '03-mapping', {'compose.yaml': BASE,
                                               'compose.melsankel.yaml': MANAGED}))
    ensure(labels(s['web']).get('example.owner') == 'user', 'izgubljena uporabniška oznaka')
    wud(s['web'])


def test04(root):
    s = services(config(root, '04-list', {'compose.yaml': LIST_LABELS,
                                            'compose.melsankel.yaml': MANAGED}))
    ensure(labels(s['web']).get('example.owner') == 'user', 'manjka list oznaka')
    ensure(labels(s['web']).get('example.role') == 'frontend', 'manjka druga list oznaka')
    wud(s['web'])


def test05(root):
    s = services(config(root, '05-override-yaml', {'compose.yaml': BASE,
        'compose.override.yaml': OVERRIDE_YAML, 'compose.melsankel.yaml': MANAGED}))
    ensure(s['web']['environment']['SHARED'] == 'first', 'napačen yaml override')
    ensure(s['web']['environment']['NEW_VALUE'] == 'retained', 'manjka environment')
    wud(s['web'])


def test06(root):
    s = services(config(root, '06-override-yml', {'compose.yaml': BASE,
        'compose.override.yml': OVERRIDE_YML, 'compose.melsankel.yaml': MANAGED}))
    ensure(s['web']['environment']['SHARED'] == 'second', 'napačen yml override')
    wud(s['web'])


def test07(root):
    s = services(config(root, '07-both-overrides', {'compose.yaml': BASE,
        'compose.override.yaml': OVERRIDE_YAML, 'compose.override.yml': OVERRIDE_YML,
        'compose.melsankel.yaml': MANAGED}))
    ensure(s['web']['environment']['SHARED'] == 'second', 'neustrezen vrstni red override')
    ensure(s['web']['environment']['NEW_VALUE'] == 'retained', 'izgubljena starejša okoljska vrednost')
    ensure(labels(s['web']).get('example.source') == 'second', 'neustrezen vrstni red oznak')
    wud(s['web'])


def test08(root):
    s = services(config(root, '08-restore', {'compose.yaml': BASE,
        'compose.restore.yaml': RESTORE, 'compose.melsankel.yaml': MANAGED}))
    ensure(s['web']['image'] == 'nginx:1.27', 'restore slika ni prevladala')
    ensure(s['db']['image'] == 'mariadb:11.3', 'restore slika DB ni prevladala')
    for service in s.values():
        wud(service)


def test09(root):
    s = services(config(root, '09-all-five', {'compose.yaml': BASE,
        'compose.override.yaml': OVERRIDE_YAML,
        'compose.override.yml': OVERRIDE_YML,
        'compose.restore.yaml': RESTORE,
        'compose.melsankel.yaml': MANAGED}))
    ensure(s['web']['image'] == 'nginx:1.27', 'restore slika ima napačno prednost')
    ensure(s['web']['environment']['SHARED'] == 'second', 'override okolje ima napačno prednost')
    ensure(labels(s['web']).get('example.owner') == 'user', 'izgubljena uporabniška oznaka')
    for service in s.values():
        wud(service)


def test10(root):
    """Diagnostični scenarij: brez blokade nasprotne oznake jo zadnji override povozi."""
    s = services(config(root, '10-negative-label', {'compose.yaml': BASE,
        'compose.override.yml': FALSE_LABEL,
        'compose.melsankel.yaml': MANAGED}))
    ensure(labels(s['web']).get('wud.watch') == 'true',
           'nepričakovana prednost oznak; preveri konflikt ročno')
    return 'VARNOSTNA UGOTOVITEV: nasprotna uporabniška oznaka je preglasena; potreben fail-closed preflight'


def test11(root):
    """Diagnostični scenarij: WUD spremeni base image, vendar override še velja."""
    definitions = {'compose.yaml': BASE,
                   'compose.override.yaml': IMAGE_OVERRIDE,
                   'compose.melsankel.yaml': MANAGED}
    first = services(config(root, '11-original', definitions))
    definitions['compose.yaml'] = BASE.replace('nginx:1.28', 'nginx:1.29')
    second = services(config(root, '11-updated-base', definitions))
    ensure(first['web']['image'] == 'nginx:1.27', 'slika iz override ni prevladala')
    ensure(second['web']['image'] == 'nginx:1.27', 'sprememba base ni bila zasenčena')
    return 'VARNOSTNA UGOTOVITEV: sprememba osnovne image ne spremeni učinkovite image iz override'


def test12(root):
    base = services(config(root, '12-original', {'compose.yaml': BASE}))
    merged = services(config(root, '12-with-wud', {'compose.yaml': BASE,
        'compose.melsankel.yaml': MANAGED}))
    for name in ('web', 'db'):
        before = {k: v for k, v in base[name].items() if k != 'labels'}
        after = {k: v for k, v in merged[name].items() if k != 'labels'}
        # Path normalization contains the fixture root; compare only relevant
        # fields independently to avoid false failures from temp path differences.
        for key in ('image', 'environment', 'ports'):
            ensure(before.get(key) == after.get(key), name + ': sprememba ' + key)
        ensure([v['target'] for v in base[name].get('volumes', [])] ==
               [v['target'] for v in merged[name].get('volumes', [])],
               name + ': sprememba mount target')
        wud(merged[name])
    ensure(labels(merged['web'])['example.owner'] == 'user', 'izgubljena uporabniška oznaka')


def test13(root):
    """Z eksplicitnim -f base ne sme biti samodejno dodan override."""
    s = services(config(root, '13-explicit-only', {'compose.yaml': BASE,
        'compose.override.yaml': OVERRIDE_YAML}, include=('compose.yaml',)))
    ensure(s['web']['environment']['SHARED'] == 'base',
           'eksplicitni -f base je vseeno vključil override')
    ensure('example.source' not in labels(s['web']), 'override oznaka vključena brez -f')


TESTS = (
    ('01 en kontejner', test01),
    ('02 več kontejnerjev', test02),
    ('03 oznake kot slovar', test03),
    ('04 oznake kot seznam', test04),
    ('05 compose.override.yaml', test05),
    ('06 compose.override.yml', test06),
    ('07 obe uporabniški override datoteki', test07),
    ('08 compose.restore.yaml', test08),
    ('09 vseh pet Compose datotek', test09),
    ('10 nasprotna oznaka (diagnostika)', test10),
    ('11 preglasitev image (diagnostika)', test11),
    ('12 nespremenjeni ports/volumes/environment', test12),
    ('13 eksplicitni -f brez samodejnega override', test13),
)


def fixtures_only() -> int:
    # Sanity checks on the fixture inventory, without pretending to use Docker.
    ensure(len(TESTS) == len({name for name, _ in TESTS}), 'podvojeno ime scenarija')
    ensure(len(ORDER) == len(set(ORDER)), 'podvojena Compose pot')
    for item in (BASE, SINGLE, LIST_LABELS, MANAGED, MANAGED_SINGLE,
                 OVERRIDE_YAML, OVERRIDE_YML, RESTORE, FALSE_LABEL, IMAGE_OVERRIDE):
        ensure('services:' in item, 'manjka glavni razdelek fixtures')
    try:
        import yaml
    except ImportError:
        print('Priprava testov: 13 scenarijev; PyYAML ni nameščen, preverjanje YAML prepuščeno Compose.')
        return 0
    for item in (BASE, SINGLE, LIST_LABELS, MANAGED, MANAGED_SINGLE,
                 OVERRIDE_YAML, OVERRIDE_YML, RESTORE, FALSE_LABEL, IMAGE_OVERRIDE):
        obj = yaml.safe_load(item)
        ensure(isinstance(obj, dict) and isinstance(obj.get('services'), dict),
               'neveljaven testni YAML')
    print('Priprava testov: 13 scenarijev; 10/10 testnih YAML struktur veljavnih.')
    print('To NI rezultat docker compose config.')
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fixtures-only', action='store_true',
                        help='preveri samo lokalne testne strukture, brez Dockerja')
    args = parser.parse_args()
    if args.fixtures_only:
        return fixtures_only()
    if not shutil.which('docker'):
        print('SKIPPED: ukaz docker ni na voljo. Testi docker compose config niso bili izvedeni.')
        print('Za pregled brez Dockerja uporabi --fixtures-only.')
        return 3
    probe = subprocess.run(['docker', 'compose', 'version'],
                           capture_output=True, timeout=15, check=False)
    if probe.returncode:
        print('SKIPPED: Docker Compose v2 ni na voljo.')
        return 3
    print('Docker Compose je na voljo. Testiranje uporablja samo compose config.')
    failures = []
    observations = []
    with tempfile.TemporaryDirectory(prefix='mlsk-compose-merge-') as temp:
        root = Path(temp)
        for description, check in TESTS:
            try:
                note = check(root)
                print('PASS:', description)
                if note:
                    observations.append(note)
            except Exception as exc:
                # Do not reveal subprocess output, source files or secrets.
                failures.append((description, type(exc).__name__))
                print('FAIL:', description, '(' + type(exc).__name__ + ')')
    print('Skupaj:', len(TESTS)-len(failures), '/', len(TESTS), 'testnih scenarijev uspešnih.')
    for note in observations:
        print(note)
    if failures:
        print('Neuspešni scenariji zahtevajo ločen pregled; deploy ostane onemogočen.')
        return 1
    print('Obnašanje Compose je preverjeno; to še NE preverja WUD discovery, Docker update ali rollbacka.')
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except CheckFailure as error:
        print('FAIL:', error)
        sys.exit(1)
