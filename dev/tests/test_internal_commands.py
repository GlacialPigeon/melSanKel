#!/usr/bin/env python3
"""The commands the installation runs itself are `mlsk internal NAME`; `install.sh refresh-cli` replaces `update-cli`."""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
INTERNAL = ('vault-admin-expire', 'vault-signups-expire', 'bootstrap-dns', 'bootstrap-core', 'domain-cert', 'access-way', 'ntfy-init', 'ntfy-ready', 'wud-setup', 'backup-recover', 'backup-verify', 'restore-install', 'migrate', 'autokuma-status', 'beszel-setup', 'extras-start', 'changes-write', 'vault-open', 'vault-save', 'watch-run', 'complete', 'boot-run', 'boot-stop', 'telegram-bot', 'app-tools', 'ssh-back')
import cli.registry as registry
import importlib
importlib.import_module("cli.main")  # registers the commands
assert sorted(c.name for c in registry.internal()) == sorted(INTERNAL)


def run(*args):
    return subprocess.run([sys.executable, str(ROOT / 'src/labctl.py'), *args], capture_output=True, text=True)


# The old names are gone (no compatibility); the new form is known to the parser.
for name in INTERNAL:
    old = run(name)
    assert old.returncode == 2 and 'There is no command' in old.stderr and 'usage' not in old.stderr, (name, old.stderr)
assert run('internal', 'nothing').returncode == 2
assert run('internal').returncode == 2

# Nothing in the program, the scripts or the tests calls an internal command in the old way.
pattern = re.compile(r'mlsk (?:-\S+ )?(' + '|'.join(INTERNAL) + r')\b')
for folder in ('src', 'scripts', 'dev/tests'):
    for path in sorted((ROOT / folder).rglob('*')):
        if path.suffix not in ('.py', '.sh') or path.name == 'test_internal_commands.py':
            continue
        for number, line in enumerate(path.read_text().splitlines(), 1):
            assert not pattern.search(line), f'{path.relative_to(ROOT)}:{number}: {line.strip()}'
for path in (ROOT / 'src/phase_state.py',):
    assert "'mlsk','internal','autokuma-status'" in path.read_text()
assert "run_action sudo mlsk internal backup-recover" in (ROOT / 'scripts/continue.sh').read_text()

# The hidden commands are not in `mlsk help` (35); the owner-facing ones stay.
from cli import main as cli_main
import contextlib, io
buffer = io.StringIO()
with contextlib.redirect_stdout(buffer):
    cli_main.help_all()
shown = buffer.getvalue()
for name in INTERNAL:
    assert name not in shown, name
assert 'mlsk internal' not in shown
buffer = io.StringIO()
with contextlib.redirect_stdout(buffer):
    cli_main.help_topic('advanced')
assert 'kuma-setup' in buffer.getvalue()

# install.sh: `refresh-cli`, not `update-cli`, and the files mlsk needs at run time are copied.
install = (ROOT / 'install.sh').read_text()
assert 'refresh-cli)' in install and "'bash install.sh refresh-cli'" in install and 'update-cli' not in install
helper = (ROOT / 'scripts/lab-sources.sh').read_text()
assert 'lab_install_sources' in install and 'lab_install_sources' in (ROOT / 'scripts/generate.sh').read_text()
for source in ('supported_systems.json', 'apt_keys.json', 'image_audit.json'):
    assert source in helper, source
for path in list((ROOT / 'src').glob('*.py')) + list((ROOT / 'scripts').glob('*.sh')):
    assert 'update-cli' not in path.read_text(), path
_refresh = install[install.index('  refresh-cli)'):install.index('  snapshot)')]
assert (_refresh.index('lab_install_sources') < _refresh.index('is-active --quiet melsankel-telegram.service')
        < _refresh.index('systemctl restart melsankel-telegram.service')), 'a running bot gets the new code'
print('INTERNAL COMMANDS TEST OK: mlsk internal NAME, old names gone, hidden from help, refresh-cli')
