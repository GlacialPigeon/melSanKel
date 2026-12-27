#!/usr/bin/env python3
"""Verified or latest images: chosen once at the installation (branch 7)."""
import contextlib
import io
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(Path(__file__).parent)]
import catalogue
import core_images
import selftest
import setup_config as s
from _sample_config import sample_config

entries = core_images.load()

# --- 1. The reference of one image ------------------------------------------------------------------------------------
item = next(entry for entry in entries if entry['service'] == 'pihole/app')
assert core_images.reference(item, 'verified') == f"{item['repository']}:{item['tag']}@{item['digest']}"
assert core_images.reference(item, 'latest') == item['repository'] + ':latest'
kuma = next(entry for entry in entries if entry['service'] == 'uptime-kuma/app')
assert core_images.reference(kuma, 'latest') == 'louislam/uptime-kuma:2', 'the latest tag of Kuma is version 1, AutoKuma needs 2'
assert core_images.reference(kuma, 'verified') == f"louislam/uptime-kuma:{kuma['tag']}@{kuma['digest']}" and kuma['tag'].startswith('2.')
others = [core_images.reference(e, 'latest') for e in entries if e['repository'] not in core_images.LATEST_TAG]
assert core_images.reference(next(e for e in entries if e['service'] == 'paperless/db'), 'latest') == 'postgres:18', 'a newer one cannot read the data'
assert len(others) > 10 and all(ref.endswith(':latest') for ref in others)
try:
    core_images.set_mode('newest')
except ValueError:
    pass
else:
    raise AssertionError('Only verified and latest are modes')

# --- 2. Compose in both modes ---------------------------------------------------------------------------------------------
def render(mode):
    config = sample_config()
    config['images'] = {'mode': mode}
    with tempfile.TemporaryDirectory(prefix='melsankel-mode-') as name:
        root = Path(name)
        apps = catalogue.render(root, permissions=False, config=config)
        found = {}
        labels = {}
        envs = {}
        for app in apps:
            compose = yaml.safe_load((root / app['slug'] / 'compose.yaml').read_text())
            envs[app['slug']] = (root / app['slug'] / '.env').read_text()
            for service, model in compose['services'].items():
                found[app['slug'] + '/' + service] = model['image']
                labels[app['slug'] + '/' + service] = model.get('labels', {})
    return found, labels, envs

verified, verified_labels, _ = render('verified')
assert all('@sha256:' in image for image in verified.values()) and len(verified) == 11
assert verified_labels['wud/app'].get('wud.tag.include') == catalogue.WUD_OWN_TAGS

latest, latest_labels, envs = render('latest')
assert set(latest) == set(verified)
for service, image in latest.items():
    expected = ':2' if service == 'uptime-kuma/app' else ':latest'   # Kuma: its latest tag is version 1 (see core_images.LATEST_TAG)
    assert image.endswith(expected) and '@' not in image, (service, image)
    assert image.split(':')[0] == verified[service].split(':')[0], service
# WUD keeps watching: manual updates only, the digest of the tag is compared, nothing is filtered by a version.
assert 'wud.tag.include' not in latest_labels['wud/app']
for service, labels in latest_labels.items():
    assert labels['wud.watch'] == 'true' and labels['wud.watch.digest'] == 'true', service
assert 'WUD_TRIGGER_DOCKERCOMPOSE_MEL_AUTO="false"' in envs['wud'] or 'WUD_TRIGGER_DOCKERCOMPOSE_MEL_AUTO=false' in envs['wud'], envs['wud']
# The services that depend on a version do not guess it: the pinned version decides (the newest is never older).
assert catalogue.ntfy_templates() is True
catalogue.configure(sample_config())          # back to verified for the rest of the run
assert core_images.MODE == 'verified'

# --- 3. The list for the download of step 2 ------------------------------------------------------------------------------
out = subprocess.run([sys.executable, str(ROOT / 'src/core_images.py'), 'list', '--platform', 'linux/arm64', '--mode', 'latest'],
                     capture_output=True, text=True)
assert out.returncode == 0 and out.stdout.count('\n') == 23 and all(line.split('\t')[1].endswith((':latest', ':2', ':18', ':8', ':35', ':3.3.1.0')) for line in out.stdout.splitlines())
out = subprocess.run([sys.executable, str(ROOT / 'src/core_images.py'), 'list', '--platform', 'linux/arm64'], capture_output=True, text=True)
assert all('@sha256:' in line for line in out.stdout.splitlines())
script = (ROOT / 'scripts/images.sh').read_text()
assert '--mode "$(cfg images.mode)"' in script and '*@sha256:*' in script
# The Bitwarden CLI stays pinned in both modes.
assert 'package_pins.json' in (ROOT / 'scripts/vault-cli.sh').read_text()
assert '--mode' not in (ROOT / 'scripts/vault-cli.sh').read_text()

# --- 4. The setting: validated, readable by the scripts, the old format refused ---------------------------------------
config = sample_config()
s.validate(config)
config['images'] = {'mode': 'sometimes'}
try:
    s.validate(config)
except ValueError as error:
    assert 'verified or latest' in str(error)
else:
    raise AssertionError('Unknown image mode accepted')
del config['images']
try:
    s.validate(config)
except ValueError:
    pass
else:
    raise AssertionError('A configuration without the image mode must be refused')
assert 'images.mode' in s.READABLE_FIELDS and 'system.os_family' in s.READABLE_FIELDS and 'system.os_codename' in s.READABLE_FIELDS
assert s.FORMAT_VERSION == 4
with tempfile.TemporaryDirectory() as temp:
    target = Path(temp) / 'private' / 'config.toml'
    config = sample_config()
    config['images'] = {'mode': 'latest'}
    s.save(target, config)
    assert s.load(target)['images']['mode'] == 'latest'
    text = target.read_text().replace(f'format_version = {s.FORMAT_VERSION}', 'format_version = 2')
    target.write_text(text)
    target.chmod(0o600)
    try:
        s.load(target)
    except s.StaleFormat:
        pass
    else:
        raise AssertionError('A configuration of format 2 must not be read')
    assert s.load(target, allow_stale=True)['meta']['format_version'] == 2          # removal still works

# --- 5. The wizard asks once and says it cannot be changed later -------------------------------------------------------------
assert s.IMAGE_VALUES == ('verified', 'latest') and s.IMAGE_VALUES[s.IMAGE_RECOMMENDED - 1] == 'verified'
assert 'You cannot change this choice later' in s.IMAGE_QUESTION and 'not tested together' in s.IMAGE_NOTES[1]

# --- 6. selftest: nothing to check in latest mode ------------------------------------------------------------------------------
with tempfile.TemporaryDirectory() as temp:
    stacks = Path(temp)
    config = sample_config()
    config['images'] = {'mode': 'latest'}
    results = selftest.images_check(selftest.Context(config, stacks, apps=[{'slug': 'pihole', 'always': True}]))
    assert results.status == selftest.SKIPPED, 'said once, not twice'
    assert 'latest' in results.detail

# --- 7. doctor and repair files never pin in latest mode -------------------------------------------------------------------------
from cli import base as cli_base
from cli import services as cli_services
with tempfile.TemporaryDirectory() as temp:
    root = Path(temp)
    folder = root / 'ntfy'
    folder.mkdir()
    (folder / 'compose.yaml').write_text('services:\n  app:\n    image: binwiederhier/ntfy:latest\n')
    with patch.object(cli_base, 'ROOT', root), patch.object(cli_base, 'require_root'), \
         patch.object(cli_base, 'apps', return_value=[{'slug': 'ntfy', 'always': True}]), \
         patch.object(cli_services, 'image_mode', return_value='latest'), \
         patch('diagnose.local_digest', return_value='sha256:' + '2' * 64) as digest, \
         patch('diagnose.ownership_problems', return_value=[]), contextlib.redirect_stdout(io.StringIO()):
        cli_services.repair_files()
    assert '@sha256' not in (folder / 'compose.yaml').read_text() and not digest.called
    with patch.object(cli_base, 'ROOT', root), patch.object(cli_base, 'require_root'), \
         patch.object(cli_base, 'apps', return_value=[{'slug': 'ntfy', 'always': True}]), \
         patch.object(cli_services, 'image_mode', return_value='verified'), \
         patch('diagnose.local_digest', return_value='sha256:' + '2' * 64), \
         patch('diagnose.ownership_problems', return_value=[]), contextlib.redirect_stdout(io.StringIO()):
        cli_services.repair_files()
    assert '@sha256:' + '2' * 64 in (folder / 'compose.yaml').read_text()
print('IMAGE MODE TEST OK: verified writes digests, latest writes the latest tag, WUD watches the digest, repair and selftest follow the mode')
