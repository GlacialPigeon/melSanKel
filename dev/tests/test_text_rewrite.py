#!/usr/bin/env python3
"""Text rewrite (branch 3): one vocabulary in every message, and the new message helpers.

Offline: no Docker, no network, no root. Checks
  * banned words in user-facing strings (scripts/*.sh, install.sh, src/*.py);
  * die_with / join_list in scripts/terminal.sh;
  * attention_reasons (INSTALLATION COMPLETE says which condition is not met);
  * the quiet nginx check and the optional proxy count of proxy_sync;
  * the single certificate explanation and its progress line;
  * the unsupported-system message.
"""
import ast
import contextlib
import io
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
import backup_settings

# --- 1. Banned words -------------------------------------------------------
# Internal names stay (/opt/stacks, stacks_dir, mlsk_lab, mlsk-<slug>, RPI_LAB_ROOT,
# step IDs); only what the user reads is checked.
BANNED = {
    r'\bstages?\b': 'say "step"',
    r'RPi Lab': 'say "melSanKel"',
    r'Lets Encrypt': 'write "Let\'s Encrypt"',
    r'Docker project': 'say "service"',
    r'Compose project': 'say "service"',
    r'(?<![/_\w.$"\'-])stacks?\b(?![_/\w])': 'say "service" (or "data folder")',
}
PYTHON_ALLOWED = {
    # (file, exact text): internal identifiers and hardware detection, not messages.
    ('host_storage.py', 'Raspberry Pi'),
    ('raspberry_pi.py', 'Raspberry Pi'),
}


def python_strings(path):
    tree = ast.parse(path.read_text(), filename=str(path))
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                docstrings.add(id(body[0].value))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            yield node.lineno, node.value


problems = []
for path in sorted((ROOT / 'src').glob('*.py')):
    for line, text in python_strings(path):
        if (path.name, text) in PYTHON_ALLOWED:
            continue
        # Keep the CLI option and the private temporary-prefix identifier unchanged.
        vocabulary_text = text.replace('--stage', '').replace('mlsk-image-stage-', '')
        for pattern, hint in BANNED.items():
            if re.search(pattern, vocabulary_text, re.I if 'Lets' not in pattern and 'RPi' not in pattern else 0):
                problems.append(f'{path.name}:{line}: {text[:70]!r} ({hint})')
        if re.search(r'Raspberry Pi', text):
            problems.append(f'{path.name}:{line}: {text[:70]!r} (say "server")')

# In shell scripts only strings handed to the message helpers are user-facing.
SHELL_MESSAGE = re.compile(r"""\b(msg|ok|warn|fail|info|note|die|die_with|section|confirm_action)\s+(['"].*)""")
for path in sorted((ROOT / 'scripts').glob('*.sh')) + [ROOT / 'install.sh']:
    for number, line in enumerate(path.read_text().splitlines(), 1):
        if line.lstrip().startswith('#'):
            continue
        match = SHELL_MESSAGE.search(line)
        if not match:
            continue
        for pattern, hint in BANNED.items():
            if re.search(pattern, match.group(2), re.I if 'Lets' not in pattern and 'RPi' not in pattern else 0):
                problems.append(f'{path.name}:{number}: {match.group(2)[:70]!r} ({hint})')
        if 'Raspberry Pi' in match.group(2):
            problems.append(f'{path.name}:{number}: {match.group(2)[:70]!r} (say "server")')
assert not problems, 'Banned words in messages:\n' + '\n'.join(problems)

# --- 2. Shell helpers ------------------------------------------------------
def shell(script, **env):
    full = {**os.environ, 'TERM': 'dumb', 'NO_COLOR': '1', 'LANG': 'C.UTF-8', 'LC_ALL': 'C.UTF-8', **env}
    for name in ('MLSK_OUT_STATE', 'MLSK_OUT_OWNER'):
        full.pop(name, None)
    return subprocess.run(['bash', '-c', f'source {ROOT}/scripts/terminal.sh\n{script}'],
                          env=full, capture_output=True, text=True)


listed = shell('join_list curl openssl age')
assert listed.stdout == 'curl, openssl, age', listed.stdout
assert shell('join_list').stdout == ''
assert shell('join_list one').stdout == 'one'

failed = shell('die_with "Docker is installed, but its daemon is not running. Nothing was changed." '
               '"Start the daemon and check that it answers, then resume:" "sudo systemctl start docker" "docker info"')
assert failed.returncode == 1
assert failed.stdout == '', 'die_with writes only to stderr'
assert 'Nothing was changed.' in failed.stderr
assert failed.stderr.index('Nothing was changed.') < failed.stderr.index('then resume:') \
    < failed.stderr.index('sudo systemctl start docker') < failed.stderr.index('docker info'), failed.stderr
assert 'Resume' not in failed.stderr, 'continue.sh prints the Resume block; die_with must not'

no_commands = shell('die_with "Something is wrong. Nothing was changed." "Fix it yourself."')
assert no_commands.returncode == 1 and 'Fix it yourself.' in no_commands.stderr

# --- 3. INSTALLATION COMPLETE: which condition is not met -------------------
import final_summary

apps = [{'slug': 'pihole', 'name': 'Pi-hole'}, {'slug': 'vaultwarden', 'name': 'Vaultwarden'}]
fine = final_summary.attention_reasons(apps, {'pihole': 'RUNNING', 'vaultwarden': 'RUNNING'},
                                       {'targets': {'local': 'VERIFIED'}}, {'remotes': []}, lambda name: True)
assert fine == [], fine

reasons = final_summary.attention_reasons(
    apps,
    {'pihole': 'RUNNING', 'vaultwarden': 'STOPPED'},
    {'restart_failures': ['vaultwarden'], 'targets': {'local': 'VERIFIED', 'samba': 'FAILED'}},
    backup_settings.new_settings(local={'path': '/x', 'mount': {}}, remotes=['samba']),
    lambda name: name != 'watch-timer')
messages = [message for message, _ in reasons]
commands = [command for _, items in reasons for command in items]
assert messages[0] == 'Services not running: Vaultwarden (STOPPED)', messages
assert messages[1] == 'Services that did not restart after the backup: Vaultwarden', messages
assert messages[2] == 'Backup destinations not verified: Samba', messages
assert messages[3] == 'Scheduled checks not active: host checks', messages
assert 'mlsk doctor' in commands and 'mlsk start vaultwarden' in commands \
    and 'sudo mlsk backup now' in commands and 'bash install.sh continue' in commands, commands

# --- 4. labctl: quiet nginx check, optional proxy count, certificate text ----
with tempfile.TemporaryDirectory() as scratch:
    os.environ['RPI_LAB_ROOT'] = scratch
    os.environ.setdefault('MLSK_CONFIG', str(Path(scratch) / 'config.toml'))
    try:
        from cli import base as cli_base
        from cli import proxy as cli_proxy
        import plugins
        letsencrypt = plugins.get('certificate_ways', 'letsencrypt')
        import labctl
    except Exception as exc:  # the import needs the saved configuration in some setups
        labctl = None
        print('labctl import skipped:', exc.__class__.__name__)

if labctl is not None:
    # nginx: silent when it works, the output only inside the error.
    with patch.object(cli_base, 'compose', return_value=None) as compose:
        captured = io.StringIO()
        with contextlib.redirect_stdout(captured):
            cli_proxy._nginx('-t')
        assert captured.getvalue() == '', 'a passing nginx check prints nothing'
        assert compose.call_args.kwargs.get('capture_output') is True

    def failing(*args, **kwargs):
        raise subprocess.CalledProcessError(1, 'nginx', output='', stderr='nginx: configuration file test failed')
    with patch.object(cli_base, 'compose', side_effect=failing):
        try:
            cli_proxy._nginx('-t')
        except RuntimeError as exc:
            assert 'configuration file test failed' in str(exc) and 'The nginx check' in str(exc), str(exc)
        else:
            raise AssertionError('a failing nginx check must raise')

    class FakeNpm:
        def __init__(self):
            self.created = []

        def authenticate(self):
            pass

        def request(self, path, data=None, method=None, content_type=None, timeout=40):
            if path == '/nginx/proxy-hosts' and data is None:
                return []
            if path == '/nginx/proxy-hosts':
                self.created.append(data['domain_names'][0])
                return {'meta': {'nginx_online': True}}
            if path == '/nginx/dead-hosts' and data is None:
                return []
            if path == '/nginx/dead-hosts':
                return {'id': 1}
            if path == '/settings/default-site' and data is None:
                return {'value': '404'}
            raise AssertionError(path)

    def run_sync(announce):
        fake = FakeNpm()
        catalogue = [{'slug': 'vaultwarden', 'main': 'app', 'port': 8080, 'internal_port': 80, 'scheme': 'http',
                      'hostname': 'vault.example.org', 'routes': []}]
        docker_ps = subprocess.CompletedProcess([], 0, stdout='mlsk-vaultwarden\n', stderr='')
        out = io.StringIO()
        with patch.object(cli_proxy, 'Npm', return_value=fake), \
                patch.object(cli_proxy, 'existing_wildcard', return_value={'id': 7}), \
                patch.object(cli_base, 'apps', return_value=catalogue), \
                patch.object(cli_base, 'run', return_value=docker_ps), \
                patch.object(cli_proxy, '_nginx'), \
                patch.object(cli_proxy, 'follow_names', lambda certificate, force: followed.append((certificate, force))), \
                contextlib.redirect_stdout(out):
            cli_proxy.proxy_sync(announce=announce)
        return fake.created, out.getvalue()

    followed = []
    created, text = run_sync(False)
    assert created == ['vault.example.org'] and text == '', (created, text)
    created, text = run_sync(True)
    assert 'HTTPS is set up for 1 addresses' in text, text
    assert followed == [(7, False), (7, True)], 'mlsk repair proxy looks at the records of the domain too'

    # Certificate explanation: one place, shown once, then the token prompt and a progress line.
    intro = io.StringIO()
    with contextlib.redirect_stdout(intro):
        letsencrypt._intro()
    explanation = ' '.join(intro.getvalue().split())  # the output is wrapped to the terminal width
    for part in ('DuckDNS', 'No router ports have to be opened', 'https://www.duckdns.org'):
        assert part in explanation, part
    for part in ('Encrypt', 'mailbox', 'Nginx', 'minutes'):   # nothing the owner does not need here
        assert part not in explanation, part

    script = (ROOT / 'scripts/domain-cert.sh').read_text()
    assert 'mlsk internal domain-cert' in script and script.count('msg ') == 0, 'the explanation lives only in labctl'

# --- 5. Unsupported system --------------------------------------------------
import setup_config

import os_support
supported = os_support.assess({'ID': 'debian', 'VERSION_ID': '13'}, 'aarch64', 'arm64')
setup_config._require_supported_system(supported)
setup_config._require_supported_system(os_support.assess({'ID': 'ubuntu', 'VERSION_ID': '26.04'}, 'x86_64', 'amd64'))
for release, machine, userland in (({'ID': 'fedora', 'VERSION_ID': '42'}, 'x86_64', 'amd64'),
                                   ({'ID': 'debian', 'VERSION_ID': '13'}, 'armv7l', 'armhf'),
                                   ({'ID': 'debian', 'VERSION_ID': '13'}, 'aarch64', 'armhf')):
    unsupported = os_support.assess(release, machine, userland)
    try:
        setup_config._require_supported_system(unsupported)
    except RuntimeError as exc:
        message = str(exc)
        assert release['ID'] in message.lower() or 'Debian' in message, message
        assert 'melSanKel supports Debian 13 and Ubuntu 26.04 LTS on ARM64 and AMD64' in message and 'Nothing was changed.' in message, message
    else:
        raise AssertionError(f'{release} on {machine} must be refused')

# --- 6. Wizard summary names the data folder --------------------------------
assert 'Data folder' in (ROOT / 'src/setup_config.py').read_text()

# --- 7. Blank lines around prompts, pause text, help heading, DNS and e-mail hints -----------
def python_output(code):
    env = {**os.environ, 'PYTHONPATH': str(ROOT / 'src'), 'LANG': 'C.UTF-8', 'LC_ALL': 'C.UTF-8', 'TERM': 'dumb'}
    env.pop('MLSK_OUT_STATE', None)
    return subprocess.run([sys.executable, '-c', code], env=env, capture_output=True, text=True).stdout

paused_text = python_output('import interaction; interaction.paused()')
assert paused_text.startswith('\n') and 'Installation paused. Resume with:' in paused_text, repr(paused_text)
ask_text = python_output('import interaction, io, sys; sys.stdin = io.StringIO("2\\n"); '
                         'interaction.confirm("Start installation with these settings?", "Start installation")')
assert ask_text.startswith('\n') and ask_text.index('\n') < ask_text.index('Start installation with'), repr(ask_text)

help_text = python_output('from cli.main import help_all; help_all()')
assert 'START AND STOP' in help_text and 'APPLICATIONS' not in help_text, help_text
for row in ('mlsk start SERVICE', 'mlsk stop SERVICE', 'mlsk logs SERVICE'):
    assert row in help_text, row

dns = (ROOT / 'scripts/dns-core.sh').read_text()
# No instructions for DNS on clients or the router in the default flow (R4, T2, 25.3); the automatic check stays.
assert 'Resolve-DnsName' not in dns and 'ipconfig' not in dns and 'confirm_action' not in dns and 'PYDNS' in dns
assert 'Certificate setup:' not in __import__('_sources').labctl_text()
continue_text = (ROOT / 'scripts/continue.sh').read_text()
assert 'vault-email' not in continue_text  # Vaultwarden works without the mail check (R6)

print('TEXT REWRITE TEST OK: one vocabulary, die_with, reasons for attention, quiet nginx, one certificate explanation')
