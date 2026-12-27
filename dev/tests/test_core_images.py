#!/usr/bin/env python3
"""5a: pinned images written literally into Compose, pin-images tool, prefetch in step 2, while-read guard."""
import json
import re
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(Path(__file__).parent)]
import catalogue
import core_images
import pin_images
from _sample_config import sample_config

core_images.set_mode('verified')   # an installation in latest mode must not change what this test expects
entries = core_images.load()
assert core_images.problems(entries) == [], core_images.problems(entries)
assert len(entries) == 23, len(entries)
assert [item['service'] for item in entries] == sorted({item['service'] for item in entries}, key=[i['service'] for i in entries].index)

# the problems check finds what is wrong
bad = [dict(entries[0], digest='sha256:abc'), dict(entries[1], platforms=['linux/arm64']), dict(entries[0])]
found = ' '.join(core_images.problems(bad))
assert 'digest is not sha256' in found and 'amd64 and linux/arm64' in found.replace('both linux/', '') or 'both linux/amd64' in found
assert 'listed twice' in found
assert core_images.problems([dict(entries[0], digest=None, verified=True)]) == [entries[0]['service'] + ': a verified entry needs a digest.']

# a wrong repository is refused instead of silently used
try:
    core_images.ref('pihole/app', 'other/pihole')
except ValueError:
    pass
else:
    raise AssertionError('A different repository must be refused.')
assert core_images.reference({'repository': 'a/b', 'tag': '1.2.3', 'digest': None}) == 'a/b:1.2.3'

# Compose carries the literal pinned reference, and nothing about images is kept in .env (30.6)
with tempfile.TemporaryDirectory(prefix='melsankel-images-') as name:
    root = Path(name)
    apps = catalogue.render(root, permissions=False, config=sample_config())
    pinned = {item['service']: core_images.reference(item) for item in entries}
    seen = set()
    for app in apps:
        compose = yaml.safe_load((root / app['slug'] / 'compose.yaml').read_text())
        env = (root / app['slug'] / '.env').read_text()
        assert 'IMAGE_' not in env, app['slug']
        for service, model in compose['services'].items():
            key = app['slug'] + '/' + service
            assert model['image'] == pinned[key], (key, model['image'])
            assert '@sha256:' in model['image'] and '${' not in model['image']
            seen.add(key)
    assert seen == {name for name in pinned if name.split('/')[0] not in ('cloudflared', 'paperless', 'scanner', 'nextcloud', 'urbackup')}, seen ^ set(pinned)  # only when they are chosen
    # WUD (or the owner) changes an image line: generating again never puts the old line back
    path = root / 'pihole/compose.yaml'
    changed = path.read_text().replace(pinned['pihole/app'], 'pihole/pihole:9.9.9@sha256:' + '1' * 64)
    assert changed != path.read_text()
    path.write_text(changed)
    catalogue.render(root, permissions=False, config=sample_config())
    assert path.read_text() == changed

# list for the prefetch: tab separated, one line per image, digests included
assert core_images.main(['check']) == 0
lines = [line.split('\t') for line in core_images.references('linux/arm64') and
         [f'{s}\t{r}' for s, r in core_images.references('linux/arm64')]]
assert len(lines) == 23 and all(len(parts) == 2 and '@sha256:' in parts[1] for parts in lines)

# --- the pin tool, with a fake registry -------------------------------------------------------
D = lambda c: 'sha256:' + c * 64
TAGS = {'ex/app': {'latest': D('a'), '2.0.0': D('a'), '2.0': D('a'), '1.9.0': D('b'), '1.10.0': D('c'), 'edge': D('d')},
        'ex/two': {'latest': D('e'), '3.1.0': D('f')},
        'wud/app': {'9.7.0': D('9'), '9.8.0': D('8'), 'latest': D('8')}}
calls = []


def fake_fetch(url, headers=None, method='GET'):
    calls.append((method, url))
    if '/token' in url:
        return 200, {}, json.dumps({'token': 't'}).encode()
    if 'registry.npmjs.org' in url:
        return 200, {}, json.dumps({'version': '2026.10.1', 'engines': {'node': '~24'}}).encode()
    match = re.match(r'https://(?:registry-1\.docker\.io|ghcr\.io)/v2/(.+)/(tags/list|manifests/(.+))$', url.split('?')[0])
    path, kind, reference = match.group(1), match.group(2), match.group(3)
    table = TAGS[path.replace('library/', '')]
    assert headers['Authorization'] == 'Bearer t'
    if kind.startswith('tags'):
        return 200, {}, json.dumps({'name': path, 'tags': sorted(table)}).encode()
    if reference.startswith('sha256:'):
        body = {'manifests': [{'platform': {'os': 'linux', 'architecture': a}} for a in ('amd64', 'arm64', 'arm')] +
                [{'platform': {'os': 'unknown', 'architecture': 'unknown'}}]}
        return 200, {}, json.dumps(body).encode()
    if reference not in table:
        return 404, {}, b''
    return 200, {'docker-content-digest': table[reference]}, b''


with patch.object(pin_images, 'fetch', fake_fetch):
    one = pin_images.resolve('ex/app', 'ex/app', 'latest')
    # the version tag with the same digest as the moving tag wins; the most specific one
    assert one['tag'] == '2.0.0' and one['digest'] == D('a') and one['moving_tag'] == 'latest'
    assert one['platforms'] == ['linux/amd64', 'linux/arm', 'linux/arm64']
    none = pin_images.resolve('x/y', 'ex/two', 'latest')
    assert none['tag'] == 'latest' and 'No version tag' in none['note']
    wud = pin_images.resolve('wud/app', 'wud/app', 'latest')
    assert wud['tag'] == '9.7.0' and wud['digest'] == D('9'), wud  # the owner's choice, not the newest
    assert pin_images.package_version() == {'package': '@bitwarden/cli', 'version': '2026.10.1', 'node': '~24'}
    assert all(method == 'HEAD' for method, url in calls if '/manifests/' in url and 'sha256:' not in url), 'tags are compared with HEAD, not downloaded'

    # --write marks entries verified and refuses an image that lacks a platform
    with tempfile.TemporaryDirectory() as tmp:
        audit, pins = Path(tmp) / 'audit.json', Path(tmp) / 'pins.json'
        audit.write_text(json.dumps(entries))
        good = [dict(one, service=entries[0]['service'], repository=entries[0]['repository'], platforms=['linux/amd64', 'linux/arm64'])]
        pin_images.write(good, pin_images.package_version(), audit=audit, pins=pins, today='2026-11-04')
        saved = core_images.load(audit)
        assert saved[0]['tag'] == '2.0.0' and saved[0]['digest'] == D('a') and saved[0]['verified'] is True
        assert saved[1] == entries[1]  # untouched
        assert json.loads(pins.read_text())['bitwarden-cli'] == {'package': '@bitwarden/cli', 'version': '2026.10.1', 'verified': True,
                                                                  'note': 'Read from npm on 2026-11-04.'}
        try:
            pin_images.write([dict(good[0], platforms=['linux/arm64'])], None, audit=audit, pins=pins)
        except pin_images.RegistryError:
            pass
        else:
            raise AssertionError('An image without amd64 must be refused.')

    # an unreachable registry is a visible failure, never a silent skip
    def refusing(url, headers=None, method='GET'):
        return 403, {}, b''
    with patch.object(pin_images, 'fetch', refusing):
        try:
            pin_images.resolve('ex/app', 'ex/app', 'latest')
        except pin_images.RegistryError as error:
            assert 'HTTP 403' in str(error)
        else:
            raise AssertionError('A refused token must raise.')
assert pin_images.newest_versions(['latest', '1.2.3', 'v1.10.0', '1.9.9', '2', '1.2.3-rc1']) == ['v1.10.0', '1.9.9', '1.2.3']
assert {s for s, _, _ in pin_images.CORE} >= {item['service'] for item in entries} and len(pin_images.CORE) == 23

# --- the Bitwarden CLI is pinned (R5) -------------------------------------------------------
pins = json.loads((ROOT / 'src/package_pins.json').read_text())['bitwarden-cli']
assert pins['package'] == '@bitwarden/cli' and 'version' in pins and 'verified' in pins
vault_cli = (ROOT / 'scripts/vault-cli.sh').read_text()
assert '"@bitwarden/cli@$bw_version"' in vault_cli and 'npm install --no-audit --no-fund --global @bitwarden/cli\n' not in vault_cli
assert 'package_pins.json' in vault_cli

# --- step 2 downloads the images; the phase is known everywhere --------------------------------
images = (ROOT / 'scripts/images.sh').read_text()
assert 'core_images.py" list --platform' in images and 'docker pull --platform' in images
assert 'done <<<"$images"' in images and "</dev/null" in images
common = (ROOT / 'scripts/common.sh').read_text()
assert 'system|vault-cli|images) echo 2' in common
cont = (ROOT / 'scripts/continue.sh').read_text()
assert 'phase images sudo bash "$ROOT/scripts/images.sh" "$ROOT"' in cont and 'pending_any system vault-cli images' in cont
import install_status
assert install_status.step_phases('ntfy')[1] == ['system', 'vault-cli', 'images']
assert 'WORKFLOW_VERSION = 8' in (ROOT / 'src/phase_state.py').read_text()

# --- every `while read` loop is fed a list (lesson 1) ----------------------------------------------
checked = 0
for script in [ROOT / 'install.sh', *sorted((ROOT / 'scripts').glob('*.sh'))]:
    lines = script.read_text().splitlines()
    for number, line in enumerate(lines):
        code = line.split('#', 1)[0]
        if not re.search(r'\bwhile\b.*\bread\b', code):
            continue
        checked += 1
        if '|' in code.split('while', 1)[0]:
            continue  # fed by a pipe
        end = next(l for l in lines[number + 1:] if l.strip().startswith('done'))
        assert '<' in end, f'{script.name}:{number + 1}: while read without input would wait for the keyboard'
assert checked >= 3, checked

# --- selftest: pinned images and pins read from the registry ---------------------------------------
import selftest
import shutil
with tempfile.TemporaryDirectory(prefix='melsankel-selftest-images-') as tmp:
    stacks = Path(tmp)
    listed = catalogue.render(stacks, permissions=False, config=sample_config())
    (stacks / '_lab').mkdir(exist_ok=True)
    shutil.copy(ROOT / 'src/image_audit.json', stacks / '_lab/image_audit.json')
    ctx = selftest.Context(sample_config(), stacks, apps=listed)
    pinned_result, pins_result = selftest.images_check(ctx)
    assert pinned_result.status == selftest.PASS
    # the pins in the repository were read from the registries: every entry is verified
    assert pins_result.status == selftest.PASS, pins_result.detail
    assert all(item.get('verified') for item in core_images.load())
    # a pin that was not read from a registry is a failure with the command that fixes it
    unverified = [dict(item, verified=False) for item in core_images.load()]
    (stacks / '_lab/image_audit.json').write_text(json.dumps(unverified))
    unverified_result = selftest.images_check(ctx)[1]
    assert unverified_result.status == selftest.FAIL and 'bash install.sh pin-images' in unverified_result.detail
    shutil.copy(ROOT / 'src/image_audit.json', stacks / '_lab/image_audit.json')
    # an image without a digest is a failure
    path = stacks / 'mailpit/compose.yaml'
    path.write_text(re.sub(r'@sha256:[0-9a-f]{64}', '', path.read_text()))
    assert selftest.images_check(ctx)[0].status == selftest.FAIL
    assert selftest.images_check(selftest.Context(sample_config(), stacks))[0].status == selftest.SKIPPED

# --- the commands are in the help ------------------------------------------------------------------
installer = (ROOT / 'install.sh').read_text()
assert "help_row 'bash install.sh pin-images [--write]'" in installer and 'pin-images)' in installer
print('CORE IMAGES TEST OK: literal pinned images, pin tool with a fake registry, bw pinned, step 2 prefetch, while-read guard')

# --- every field that a script reads with `cfg` exists (a typo here stopped step 2 on the first real run) -------------
import re
import setup_config
used = set()
for script in sorted((ROOT / 'scripts').glob('*.sh')) + [ROOT / 'install.sh']:
    used |= set(re.findall(r'\bcfg ([a-z_]+\.[a-z_]+)', script.read_text()))
assert used and used <= setup_config.READABLE_FIELDS, sorted(used - setup_config.READABLE_FIELDS)
assert 'system.architecture' in used  # images.sh needs the platform
config = sample_config()
with patch.object(setup_config, 'load', return_value=config):
    assert setup_config.read_field('system.architecture') == config['system']['architecture']
print('CONFIG FIELDS OK: every cfg field used by the scripts is readable, including the architecture')
