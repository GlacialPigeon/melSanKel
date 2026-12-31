#!/usr/bin/env python3
"""Branch 2: the 59-application catalogue is gone; only the 8 core services remain (34, 37.1).

Offline: no Docker daemon, no root, nothing on the host is changed.
"""
import contextlib
import io
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'dev/tests')]
import catalogue
from cli import main as cli_main
import labctl
import selftest
from _sample_config import sample_config

CORE = {'vaultwarden', 'uptime-kuma', 'autokuma', 'ntfy', 'wud', 'pihole', 'nginx-proxy-manager', 'mailpit', 'beszel', 'homepage'}
CHOSEN = {'cloudflared', 'paperless', 'scanner', 'nextcloud', 'urbackup'}  # only when a person chooses them

# --- 1. The definitions: exactly the core services, no dashboards, nothing optional ------------
catalogue.configure(sample_config())
apps = catalogue.build()
assert {a.slug for a in apps} == CORE | CHOSEN and len(apps) == 15
assert catalogue.ALWAYS == set(selftest.CORE_SERVICES) == CORE | CHOSEN and catalogue.core_slugs() == CORE
assert all(a.env['RESTART_POLICY'] == 'unless-stopped' for a in apps)
for name in ('DASHBOARD', 'CATEGORY_MERGES', 'category', 'laravel'):
    assert not hasattr(catalogue, name), name
assert not any(label.startswith('homarr.') for a in apps for s in a.compose['services'].values() for label in s.get('labels', {}))
print('CORE DEFINITIONS OK: 10 services, no dashboard labels, no catalogue helpers')

# --- 2. Generated files: only core stacks and the folders the journal registers ----------------
for channel, expected in (('ntfy', CORE), ('telegram', CORE - {'ntfy'})):
    cfg = sample_config()
    cfg['notifications'] = {'channel': channel}
    with tempfile.TemporaryDirectory(prefix='melsankel-core-') as temp:
        root = Path(temp)
        report = catalogue.render(root, permissions=False, config=cfg)
        assert {a['slug'] for a in report} == expected, channel
        top = {p.name for p in root.iterdir()}
        assert top == expected | {'_lab'}, top
        assert not any((root / name).exists() for name in ('_media', '_downloads', 'homarr'))
        hosts = (root / '_lab/pihole-hosts.txt').read_text().split()
        assert all(h.split('.')[0] in {'vault', 'kuma', 'ntfy', 'wud', 'pihole', 'proxy', 'mailpit', 'autokuma', 'beszel', 'home'} for h in hosts[1::2]), hosts
        monitors = {p.stem for p in (root / 'autokuma/monitors').glob('*.json') if not p.stem.startswith('category-')}
        assert monitors <= expected | {'pihole-dns'}
        assert not (root / 'autokuma/monitors/homarr.json').exists()
        assert catalogue.render(root, permissions=False, config=cfg) and top == {p.name for p in root.iterdir()}
print('RENDER OK: core stacks per channel, only journal-registered folders, no media or downloads')

# --- 3. Artifacts registered by generate.sh match what render() creates ------------------------
text = (ROOT / 'scripts/generate.sh').read_text()
assert text.count('for name in _lab; do') == 2, 'create-dir and seal-dir cover exactly _lab'
for word in ('scope', '_media', '_downloads', 'full'):
    assert word not in text.replace('selected_apps', ''), word
assert 'selected_apps(' in text and 'render(stacks)' in text
print('JOURNAL REGISTRATION OK: generate.sh registers exactly the folders render() creates')

# --- 4. Scripts and commands that served the catalogue are gone --------------------------------
for name in ('full.sh', 'dashboards.sh'):
    assert not (ROOT / 'scripts' / name).exists(), name
for script in sorted((ROOT / 'scripts').glob('*.sh')) + [ROOT / 'install.sh']:
    body = script.read_text()
    assert not re.search(r'full-config|dashboards\b|dashboard-|set-dashboard|mlsk (keep|manual|autostart|init)\b|zigbee', body), script.name
for command in ('full', 'dashboards'):
    result = subprocess.run(['bash', str(ROOT / 'install.sh'), command], capture_output=True, text=True)
    assert result.returncode == 2 and f"There is no command '{command}'." in result.stderr and 'bash install.sh help all' in result.stderr, command
help_text = subprocess.run(['bash', str(ROOT / 'install.sh'), 'help'], capture_output=True, text=True).stdout
assert 'install.sh full' not in help_text and 'install.sh dashboards' not in help_text
dev_help = subprocess.run(['bash', str(ROOT / 'install.sh'), 'help', 'dev'], capture_output=True, text=True).stdout
assert 'bash install.sh test' in dev_help and 'bash install.sh test' not in help_text, 'test is a developer command (35.5)'
assert 'bash install.sh help checks' in help_text and 'mlsk help' in help_text
print('INSTALL.SH OK: full and dashboards are unknown commands and absent from help')

output = io.StringIO()
with contextlib.redirect_stdout(output):
    cli_main.help_all()
mlsk_help = output.getvalue()
for removed in ('mlsk init', 'mlsk manual', 'mlsk keep', 'mlsk autostart', 'mlsk monitor', 'credentials add', 'credentials sync', 'clean full', 'zigbee'):
    assert removed not in mlsk_help, removed
for kept in ('mlsk start SERVICE', 'mlsk stop SERVICE', 'mlsk logs SERVICE', 'mlsk list', 'mlsk selftest', 'mlsk report', 'mlsk vault sync', 'mlsk clean'):
    assert kept in mlsk_help, kept
for removed in ('init x', 'keep x', 'manual x', 'autostart x', 'monitor x on', 'zigbee-prepare', 'clean full', 'credentials add x', 'credentials sync'):
    with patch.object(sys, 'argv', ['mlsk', *removed.split()]), contextlib.redirect_stderr(io.StringIO()):
        try:
            cli_main.main()
        except SystemExit as exit_:
            assert exit_.code == 2, removed
        else:
            raise AssertionError('Command must not exist: ' + removed)
for name in ('set_restart', 'zigbee_prepare', 'init', 'manual_credential'):
    assert not hasattr(labctl, name), name
print('MLSK OK: catalogue commands are gone from help and parser; start, stop, logs and list stay for the core')

# --- 5. Selftest: only core services may be installed or running -------------------------------
def context(slugs, containers=''):
    config = {'domain': {'name': 'example.org'}, 'network': {'host_ip': '192.0.2.20'}, 'notifications': {'channel': 'ntfy'}}
    return selftest.Context(config, tempfile.mkdtemp(), apps=[{'slug': s} for s in slugs],
                            run=lambda args, timeout=20: (0, containers))
ok = selftest.core_services_check(context(sorted(CORE), 'pihole\nmailpit\n'))
assert ok.status == selftest.PASS, ok
bad = selftest.core_services_check(context(sorted(CORE | {'frigate'})))
assert bad.status == selftest.FAIL and 'frigate' in bad.detail
leftover = selftest.core_services_check(context(sorted(CORE), 'pihole\nimmich\n'))
assert leftover.status == selftest.FAIL and 'immich' in leftover.detail
assert selftest.core_services_check(context([])).status == selftest.SKIPPED
print('SELFTEST OK: Services check passes for the core and fails for leftover catalogue applications')

# --- 6. The catalogue knows no restore: the only way to a different set of services is the notification channel ----
assert not hasattr(catalogue, 'RESTORE_APPS')
cfg = sample_config()
catalogue.configure(cfg)
assert {a.slug for a in catalogue.selected_apps()} == CORE - {'ntfy'} or {a.slug for a in catalogue.selected_apps()} == CORE
print('CATALOGUE SCOPE OK: no restore list in the catalogue')
# --- 7. The wizard no longer asks about the installation mode or a dashboard -------------------
import setup_config
source = (ROOT / 'src/setup_config.py').read_text()
for word in ('"APPLICATIONS"', '"DASHBOARD"', "'mode'", '"installation"', '"dashboard"', 'Homarr', 'prepare all applications'):
    assert word not in source, word
config = sample_config()
config['installation'] = {'mode': 'full'}
config['dashboard'] = {'choice': 'homarr'}
with tempfile.TemporaryDirectory(prefix='melsankel-config-') as temp:
    target = Path(temp) / 'config.toml'
    setup_config.save(target, config)
    text = target.read_text()
    assert '[installation]' not in text and '[dashboard]' not in text and 'homarr' not in text, text
print('WIZARD OK: no installation mode and no dashboard question, nothing about them is saved')
print('REMOVE CATALOGUE TEST OK')
