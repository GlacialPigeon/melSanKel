#!/usr/bin/env python3
"""5e: Pi-hole retention and DNS fallback, Vaultwarden (hash, registration window, admin page), list, restart, logs, repair, doctor."""
import contextlib
import io
import json
import stat
import sys
import tempfile
import textwrap
import time
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(Path(__file__).parent)]
import catalogue
import diagnose
from cli import base as cli_base
from cli import diagnostics as cli_diagnostics
from cli import main as cli_main
from cli import proxy as cli_proxy
from cli import services as cli_services
from cli import vault as cli_vault
import compose_files
import notifications
import os
import subprocess
import vault_admin
import selftest
from _sample_config import sample_config


def rendered():
    root = Path(tempfile.mkdtemp(prefix='melsankel-basics-'))
    catalogue.render(root, permissions=False, config=sample_config())
    return root


def yaml_healthcheck(text):
    """The lines below `healthcheck:` of a rendered Compose file."""
    lines = text.splitlines()
    start = next(n for n, line in enumerate(lines) if line.strip() == 'healthcheck:')
    depth = len(lines[start]) - len(lines[start].lstrip())
    found = []
    for line in lines[start + 1:]:
        if len(line) - len(line.lstrip()) <= depth:
            break
        found.append(line.strip())
    return found


def shown(function, *args, **kwargs):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        function(*args, **kwargs)
    return out.getvalue()


# --- 1. Pi-hole: retention and the fallback DNS (26.4, K3) ---------------------------------------------------------
root = rendered()
assert catalogue.read_env(root / 'pihole/.env')['FTLCONF_database_maxDBdays'] == '30'
compose = yaml.safe_load((root / 'pihole/compose.yaml').read_text())['services']['app']
assert 'FTLCONF_database_maxDBdays' in compose['environment']
# Pi-hole's container asks servers of its own (never the server itself, never Tailscale's), so its first block-list download works
assert compose['dns'] and catalogue.HOST not in compose['dns'] and all(not d.startswith('100.') for d in compose['dns'])
for slug in ('vaultwarden', 'ntfy', 'uptime-kuma', 'wud', 'mailpit', 'nginx-proxy-manager', 'autokuma', 'homepage', 'beszel'):
    for name, service in yaml.safe_load((root / slug / 'compose.yaml').read_text())['services'].items():
        if service.get('network_mode') == 'host':
            continue
        assert service['dns'] == ['192.0.2.20', '9.9.9.9'], (slug, name, service.get('dns'))
print('PIHOLE OK: 30 days of history, containers ask Pi-hole first and Quad9 when it does not answer')

# --- 2. the hash made by Vaultwarden through a terminal ----------------------------------------------------------------
fake = Path(tempfile.mkdtemp(prefix='melsankel-fakevw-')) / 'vaultwarden'
fake.write_text(textwrap.dedent('''\
    #!/usr/bin/env python3
    import getpass, sys
    first = getpass.getpass('Password: ')
    second = getpass.getpass('Confirm Password: ')
    if first != second or len(first) < 8:
        print('Passwords do not match'); sys.exit(1)
    print()
    print("ADMIN_TOKEN='$argon2id$v=19$m=65540,t=3,p=4$c2FsdA$" + first[::-1] + "'")
    '''))
fake.chmod(0o755)
token = vault_admin.new_token()
assert len(token) >= 30 and token != vault_admin.new_token()
hashed = vault_admin.phc_hash([str(fake)], token)
assert hashed == '$argon2id$v=19$m=65540,t=3,p=4$c2FsdA$' + token[::-1]  # the program received the password twice, through the terminal
try:
    vault_admin.phc_hash([str(fake)], 'short')
except vault_admin.VaultError as error:
    assert 'short' not in str(error) and 'did not return a hash' in str(error)
else:
    raise AssertionError('a failing program must be reported')
try:
    vault_admin.phc_hash(['/nonexistent/command'], token)
except vault_admin.VaultError as error:
    assert token not in str(error)
else:
    raise AssertionError('a missing program must be reported')
slow = fake.with_name('slow')
slow.write_text('#!/usr/bin/env python3\nimport time\ntime.sleep(30)\n')
slow.chmod(0o755)
started = time.monotonic()
try:
    vault_admin.phc_hash([str(slow)], token, timeout=1)
except vault_admin.VaultError as error:
    assert 'in time' in str(error)
else:
    raise AssertionError('a program that waits must time out')
assert time.monotonic() - started < 10
print('VAULT HASH OK: password given twice through a terminal, token never in an error, timeout ends the program')

# --- 3. the registration window ----------------------------------------------------------------------------------------
assert vault_admin.minutes_from(None) == 15 and vault_admin.minutes_from('30') == 30
for bad in ('0', '-5', '241', 'ten', '1.5'):
    try:
        vault_admin.minutes_from(bad)
    except vault_admin.VaultError:
        pass
    else:
        raise AssertionError('must be refused: ' + bad)
base = rendered()
(base / '_lab').mkdir(exist_ok=True)
assert vault_admin.read_window(base) is None and not vault_admin.expired(base)
end = vault_admin.write_window(base, 15, now=1000)
assert end == 1900 and vault_admin.read_window(base) == 1900
assert not vault_admin.expired(base, now=1899) and vault_admin.expired(base, now=1900)
vault_admin.clear_window(base)
assert vault_admin.read_window(base) is None
(base / '_lab/vault-signups.json').write_text('{broken')
assert vault_admin.read_window(base) is None and not vault_admin.expired(base)
vault_admin.clear_window(base)

calls, system, told = [], [], []


def fake_compose(slug, *args, **kwargs):
    calls.append((slug, args))
    return type('R', (), {'stdout': '', 'returncode': 0})()


states = []  # what Docker says about the container, one answer per question; healthy when nothing is left


def fake_run(command, **kwargs):
    if command[:2] == ['docker', 'inspect']:
        assert command[-1] == 'mlsk-vaultwarden'
        answer = states.pop(0) if states else 'running|healthy'
        if isinstance(answer, BaseException):
            raise answer
        return type('R', (), {'stdout': answer + '\n', 'returncode': 0 if answer else 1})()
    system.append(command)
    return type('R', (), {'stdout': '', 'returncode': 0})()


def with_labctl(base_path, body, running=True):
    with patch.object(cli_base, 'ROOT', base_path), patch.object(cli_base, 'compose', side_effect=fake_compose), \
            patch.object(cli_services, 'is_running', return_value=running), patch.object(subprocess, 'run', side_effect=fake_run), \
            patch.object(cli_base, 'require_root'), patch.object(cli_base, 'load_setup', return_value=sample_config()), patch.object(cli_vault, 'load_setup', return_value=sample_config()), \
            patch.object(notifications, 'notify', side_effect=lambda level, title, body, strict, only: told.append((level, title, body, only))), \
            patch.dict('os.environ', {'SUDO_USER': 'rpi'}):
        return body()


def clock_of(window):
    return time.strftime('%H:%M', time.localtime(vault_admin.read_window(base, window)))


def open_window(minutes=None):
    return with_labctl(base, lambda: shown(cli_vault.vault_signups_open, minutes))


text = open_window('30')
env = catalogue.read_env(base / 'vaultwarden/.env')
assert env['SIGNUPS_ALLOWED'] == 'true' and env['INVITATIONS_ALLOWED'] == 'true'
assert calls[-1] == ('vaultwarden', ('up', '-d', '--pull', 'never'))
assert vault_admin.read_window(base) is not None and '(30 minutes)' in text and 'mlsk vault signups close' in text
timer = [c for c in system if c and c[0] == 'systemd-run'][-1]
assert '--on-active=30m' in timer and '--unit=melsankel-vault-signups-close' in timer and '--timer-property=AccuracySec=1s' in timer
assert timer[-3:] == ['/usr/local/bin/mlsk', 'internal', 'vault-signups-expire']
# who opened it, until when and how to close it: for the person who did not
assert told == [('warning', 'Vaultwarden accepts new accounts', f'Until {clock_of(vault_admin.WINDOW)}. Opened by rpi on this server.\nIf this was not you: mlsk vault signups close', None)], told
assert text.split('(30 minutes)\n')[1] == '''
  The new person opens this address and chooses Create account:

    https://vault.test-lab.duckdns.org

  If Vaultwarden wants to check the email address, the message is here:

    https://mailpit.test-lab.duckdns.org

  Registration closes by itself. To close it now:

    mlsk vault signups close
''' and 'accepts new accounts until ' in text.split('\n')[0] and 'is running' not in text, text
assert [vault_admin.spoken_window(0, minutes).split('(')[1] for minutes in (1, 5, 60, 90, 120)] == ['1 minute)', '5 minutes)', '1 hour)', '90 minutes)', '2 hours)']
text = open_window()
assert '(15 minutes)' in text
try:
    with_labctl(base, lambda: cli_vault.vault_signups_open('999'))
except SystemExit:
    pass
else:
    raise AssertionError('a wrong time must stop the command')
try:
    with_labctl(base, lambda: cli_vault.vault_signups_open(), running=False)
except SystemExit:
    pass
else:
    raise AssertionError('Vaultwarden must be running')

# closed by hand: said as well. Without a window (the installation closes it for the first time) nothing is said
told.clear()
with_labctl(base, lambda: shown(cli_vault.vault_signups_close))
assert told == [('recovery', 'Vaultwarden registration is closed', 'Closed by rpi.', None)] and vault_admin.read_window(base) is None, told
text = shown(lambda: with_labctl(base, cli_vault.vault_signups_close))
assert len(told) == 1 and text.split(None, 1)[1] == 'Registration was closed already\n', text  # not a success: nothing was open
with patch.dict('os.environ', {'MLSK_PHASE': 'vault-signups-closed'}):  # the installation says how it is
    assert 'Registration is closed, nobody else can create an account' in shown(lambda: with_labctl(base, cli_vault.vault_signups_close))
# asked by the bot: it answers in the chat itself, so the message goes only to ntfy
told.clear()
with patch.dict('os.environ', {'MLSK_ACTOR': 'telegram-bot'}):
    open_window('60')
    with_labctl(base, lambda: shown(cli_vault.vault_signups_close))
assert [(row[2].split('. ', 1)[-1].split('\n')[0], row[3]) for row in told] == [('Opened through the Telegram bot.', 'ntfy'), ('Closed through the Telegram bot.', 'ntfy')], told
# Ctrl+C while Vaultwarden gets ready: it is open already, so its end, its timer and its message are there all the same
told.clear()
system.clear()


states[:] = ['running|starting', KeyboardInterrupt()]
with patch.object(cli_vault.time, 'sleep'):
    try:
        open_window('30')
    except KeyboardInterrupt:
        pass
    else:
        raise AssertionError('Ctrl+C ends the command')
assert vault_admin.read_window(base) and len(told) == 1 and system[-1][0] == 'systemd-run'
# the connection is lost in the middle, nothing more runs: the end was saved before the registration opened, and its timer is set
vault_admin.clear_window(base)
system.clear()
seen = []


def cut_off(slug, *args, **kwargs):
    seen.append((vault_admin.read_window(base) - time.time(), [c[1] for c in system if c[0] == 'systemd-run']))
    return fake_compose(slug, *args, **kwargs)


with patch.object(cli_vault, '_vault_apply', side_effect=lambda values: cut_off('vaultwarden')):
    open_window('30')
assert len(seen) == 1 and 32 * 60 < seen[0][0] <= 33 * 60 and seen[0][1] == ['--on-active=33m'], seen  # the start may take 3 minutes
assert 29 * 60 < vault_admin.read_window(base) - time.time() <= 30 * 60, 'the real end counts from the moment it is ready'
# meanwhile another command replaces the container: there is none for a moment, then the new one starts
states[:] = ['running|starting', '', 'created|starting', 'running|starting', 'running|healthy']
with patch.object(cli_vault.time, 'sleep') as slept:
    assert 'accepts new accounts until' in open_window('30')
assert slept.call_count == 4 and not states
# it never gets ready: said with the command that shows why, and the end is there
told.clear()
clock = iter(range(0, 10000, 100))
with patch.object(cli_vault.time, 'sleep'), patch.object(cli_vault.time, 'monotonic', side_effect=lambda: next(clock)):
    states[:] = ['restarting|'] * 5
    try:
        open_window('30')
    except SystemExit:
        pass
    else:
        raise AssertionError('a Vaultwarden that does not start is an error')
states.clear()
assert len(told) == 1 and vault_admin.read_window(base)
# two changes at the same moment: neither loses the one of the other
import multiprocessing


def change(gate, values):
    gate.wait()
    with patch.object(cli_base, 'ROOT', base), patch.object(cli_base, 'compose'):
        cli_vault._vault_apply(values)


for _ in range(10):
    catalogue.write_env(base / 'vaultwarden/.env', {**catalogue.read_env(base / 'vaultwarden/.env'), 'SIGNUPS_ALLOWED': 'true', 'ADMIN_TOKEN': ''})
    gate = multiprocessing.get_context('fork').Barrier(2)
    both = [multiprocessing.get_context('fork').Process(target=change, args=(gate, values)) for values in ({'SIGNUPS_ALLOWED': 'false'}, {'ADMIN_TOKEN': 'x'})]
    for item in both:
        item.start()
    for item in both:
        item.join()
    now = catalogue.read_env(base / 'vaultwarden/.env')
    assert (now['SIGNUPS_ALLOWED'], now['ADMIN_TOKEN']) == ('false', 'x') and not any(item.exitcode for item in both), now
# the window is over: its timer or the periodic check closes it, once, and says so
told.clear()
vault_admin.write_window(base, 15, now=time.time() - 3600)
before = len(calls)
with_labctl(base, cli_vault.vault_signups_expire)
assert catalogue.read_env(base / 'vaultwarden/.env')['SIGNUPS_ALLOWED'] == 'false' and vault_admin.read_window(base) is None
assert told == [('recovery', 'Vaultwarden registration is closed', 'The time for new accounts is over.', None)], told
with_labctl(base, cli_vault.vault_signups_expire)
assert len(calls) == before + 1 and len(told) == 1 and '--wait' not in calls[-1][1]  # no window: nothing happens
vault_admin.write_window(base, 15)  # a window that is still open stays
with_labctl(base, cli_vault.vault_signups_expire)
assert len(calls) == before + 1 and vault_admin.read_window(base) is not None
print('VAULT SIGNUPS OK: window of 1 to 240 minutes, one-time timer, closes itself, invitations stay, nothing closed too early')

# --- 4. the admin page ---------------------------------------------------------------------------------------------------
base = rendered()
(base / '_lab').mkdir(exist_ok=True)
assert catalogue.read_env(base / 'vaultwarden/.env')['ADMIN_TOKEN'] == ''  # off at first
text_env = (base / 'vaultwarden/compose.yaml').read_text()
assert 'ADMIN_TOKEN: ${ADMIN_TOKEN}' in text_env
for slug in ('vaultwarden', 'pihole', 'wud'):  # without a start period every start takes 30 or 60 seconds
    composed = yaml_healthcheck((base / slug / 'compose.yaml').read_text())
    assert composed == ['start_period: 60s'], (slug, composed)  # the check itself stays the one of the image
made = []


def fake_hash(token):
    made.append(token)
    return '$argon2id$v=19$m=65540,t=3,p=4$c2FsdA$aGFzaA'


def admin_on(minutes=None, running=True):
    with patch.object(cli_vault, '_vault_hash', side_effect=fake_hash):
        return with_labctl(base, lambda: shown(cli_vault.vault_admin_enable, minutes), running=running)


def admin_window():
    return vault_admin.read_window(base, vault_admin.ADMIN_WINDOW)


def admin_token():
    return catalogue.read_env(base / 'vaultwarden/.env')['ADMIN_TOKEN']


told.clear()
text = admin_on()
saved = admin_token()
assert saved.startswith('$argon2id$') and made[0] in text and made[0] != saved and saved not in text  # the token is shown once, the hash is saved
until = time.strftime('%H:%M', time.localtime(admin_window()))
assert 3500 < admin_window() - time.time() <= 3600
assert text.split('PAGE\n')[1].split('\n', 1)[1] == f'''
  The admin page is on until {until} (1 hour):

    https://vault.test-lab.duckdns.org/admin

  Sign in with this token:

    {made[0]}

  It works only until then, so you do not have to save it.
  To turn the page off now:

    mlsk vault admin disable
''', text
assert told == [('warning', 'Vaultwarden admin page is on', f'Until {until}. Turned on by rpi on this server.\nIf this was not you: mlsk vault admin disable', None)]
assert made[0] not in str(told), 'a message never holds the token'
raw = (base / 'vaultwarden/.env').read_text()
assert 'ADMIN_TOKEN="$$argon2id$$' in raw and made[0] not in raw  # Compose reads $$ as one dollar; no plain token on disk
system.clear()
assert '(30 minutes):' in admin_on('30') and admin_window() - time.time() <= 1800
# to the minute, by a timer of its own; an earlier one is stopped first
assert system[:3] == [*system[3:5], ['systemd-run', '--on-active=33m', *system[5][2:]]], system  # the safe end first
assert system[3:] == [['systemctl', 'stop', 'melsankel-vault-admin-off.timer'], ['systemctl', 'reset-failed', 'melsankel-vault-admin-off.service'],
                  ['systemd-run', '--on-active=30m', '--timer-property=AccuracySec=1s', '--unit=melsankel-vault-admin-off', '/usr/local/bin/mlsk', 'internal', 'vault-admin-expire']], system
with patch.object(cli_vault, '_timer', return_value=False):
    assert 'It works only a few minutes longer, so' in admin_on()  # the periodic check ends it
for bad in ('0', '241', 'x'):
    try:
        admin_on(bad)
    except SystemExit:
        pass
    else:
        raise AssertionError(bad)
told.clear()
text = shown(lambda: with_labctl(base, cli_vault.vault_admin_disable))
assert admin_token() == '' and admin_window() is None and text.split(None, 1)[1] == 'The admin page is off\n', text
assert told == [('recovery', 'Vaultwarden admin page is off', 'Turned off by rpi.', None)]
text = shown(lambda: with_labctl(base, cli_vault.vault_admin_disable))
assert len(told) == 1 and text.split(None, 1)[1] == 'The admin page was off already\n', text
# its time is over: the periodic check turns it off once and says so; before that nothing happens
admin_on()
before = len(calls)
told.clear()
with_labctl(base, cli_vault.vault_admin_expire)
assert admin_token() and admin_window() and len(calls) == before and not told
vault_admin.write_window(base, 60, now=time.time() - 3700, window=vault_admin.ADMIN_WINDOW)
with patch.object(sys.modules[__name__], 'fake_compose', side_effect=RuntimeError('Docker is busy')):
    with_labctl(base, cli_vault.vault_admin_expire)
assert admin_window() and not told, 'a failure never stops the checks, and nothing is said: the old container may still run'
with_labctl(base, cli_vault.vault_admin_expire)  # the next run applies the setting again, although it is saved already
assert admin_token() == '' and admin_window() is None and len(calls) == before + 1 and told == [('recovery', 'Vaultwarden admin page is off', 'Its time is over.', None)]
assert '--wait' not in calls[-1][1], 'the message does not wait until Vaultwarden is ready'
with_labctl(base, cli_vault.vault_admin_expire)
assert len(calls) == before + 1 and len(told) == 1
# a Vaultwarden that was stopped on purpose is not started for this
admin_on()
vault_admin.write_window(base, 60, now=time.time() - 3700, window=vault_admin.ADMIN_WINDOW)
before = len(calls)
with_labctl(base, cli_vault.vault_admin_expire, running=False)
assert admin_token() == '' and admin_window() is None and len(calls) == before
# the command of the timer: it does nothing while a backup runs, and leaves the page to the periodic check
import backup_manager
admin_on()
vault_admin.write_window(base, 60, now=time.time() - 3700, window=vault_admin.ADMIN_WINDOW)
with patch.object(backup_manager, 'operation_lock', side_effect=RuntimeError('Another melSanKel maintenance operation is running.')):
    with_labctl(base, lambda: cli_vault._run_vault_admin_expire(None))
assert admin_token() and admin_window()
with patch.object(backup_manager, 'operation_lock', return_value=contextlib.nullcontext()):
    with_labctl(base, lambda: cli_vault._run_vault_admin_expire(None))
assert admin_token() == '' and admin_window() is None
assert vault_admin.read_window(base) is None, 'the window of the registration is another file'
with patch.object(cli_vault, '_vault_hash', side_effect=vault_admin.VaultError('Vaultwarden did not return a hash.')):
    try:
        with_labctl(base, cli_vault.vault_admin_enable)
    except SystemExit:
        pass
    else:
        raise AssertionError('a failing hash must stop the command')
assert catalogue.read_env(base / 'vaultwarden/.env')['ADMIN_TOKEN'] == ''
# the hash command runs inside the container, as the app service
with patch.object(cli_base, 'ROOT', base), patch.object(vault_admin, 'phc_hash', side_effect=lambda argv, token: argv):
    argv = cli_vault._vault_hash('t')
assert argv[:2] == ['docker', 'compose'] and argv[-4:] == ['exec', 'app', '/vaultwarden', 'hash']
# a real `docker compose config` reads the saved hash as one dollar sign per $$
import shutil
if shutil.which('docker') and subprocess.run(['docker', 'compose', 'version'], capture_output=True).returncode == 0:
    admin_on()
    result = subprocess.run(['docker', 'compose', *compose_files.arguments(base / 'vaultwarden'), 'config', '--format', 'json'],
                            capture_output=True, text=True)
    if result.returncode == 0:
        value = json.loads(result.stdout)['services']['app']['environment']['ADMIN_TOKEN']
        # `config` shows every dollar sign doubled; a single `$` in the value is what Vaultwarden receives
        assert value.replace('$$', '$') == '$argon2id$v=19$m=65540,t=3,p=4$c2FsdA$aGFzaA', value
print('VAULT ADMIN OK: off at first, token shown once, only the hash saved, off again on request or when its time is over')

# --- 4b. version: one line, the formats only when they say something -----------------------------------------------------------
from cli import versioning
import formats
numbers = formats.numbers()
with patch.object(versioning, '_describe', lambda clone: ' (abc1234)'):
    with patch.object(versioning, '_saved_formats', lambda: dict(numbers)):
        assert shown(versioning.version) == f'  melSanKel {versioning.release.VERSION} (abc1234), test release\n', shown(versioning.version)
        everything = shown(lambda: versioning.version(True))
        assert 'STORED FORMATS' in everything and all(item.label in everything for item in formats.FORMATS) and '←' not in everything
        assert 'Before 1.0.0 nothing is promised' in everything
    first = formats.FORMATS[0]
    with patch.object(versioning, '_saved_formats', lambda: {**numbers, first.key: 1}):
        text = shown(versioning.version)
        assert 'One of your files has another format' in text and first.label in text and '←' in text, text
        assert formats.FORMATS[1].label not in text, 'only what differs'
print('VERSION OK: one line, formats that differ, everything with --all')

# --- 5. list, restart, logs ---------------------------------------------------------------------------------------------------
base = rendered()
import final_summary
with patch.object(cli_base, 'ROOT', base), patch.object(cli_base, 'run', return_value=type('R', (), {'stdout': 'mlsk-ntfy\n'})()), \
        patch.object(final_summary, 'service_state', side_effect=lambda root, app, live: 'RUNNING' if app['slug'] == 'ntfy' else 'STOPPED'):
    text = shown(cli_services.list_services)
lines = text.splitlines()
assert lines[0].split() == ['STATE', 'SERVICE', 'ADDRESS'] and len(lines) == 11, lines  # header and ten services
assert any('ntfy' in line and 'RUNNING' in line and line.rstrip().endswith('https://ntfy.test-lab.duckdns.org') for line in lines)
assert any('Beszel' in line and 'STOPPED' in line and 'https://beszel.' in line for line in lines)
assert any('AutoKuma' in line and line.rstrip().endswith('-') for line in lines)
assert all(line.split()[0] in ('STATE', 'RUNNING', 'STOPPED') for line in lines)  # the state word comes first
# --all: what `mlsk status` showed; the addresses that are open on the server have a table of their own
docker = ('mlsk-pihole\tUp 12 minutes (healthy)\t67/udp, 80/tcp, 192.0.2.13:53->53/tcp, 192.0.2.13:53->53/udp, 123/udp\n'
          'mlsk-beszel-agent\tUp 10 minutes (healthy)\t\nmlsk-ntfy\tExited (1) 2 hours ago\t\n'
          'mlsk-nginx-proxy-manager\tUp 9 minutes\t127.0.0.1:18008->81/tcp, 192.0.2.13:443->443/tcp, 192.0.2.13:80->80/tcp\n'
          'other\tUp 1 minute\t0.0.0.0:9000-9002->9000-9002/tcp\n')
with patch.object(cli_base, 'ROOT', base), patch.object(cli_base, 'run', return_value=type('R', (), {'stdout': docker})()), \
        patch.object(final_summary, 'service_state', return_value='RUNNING'), patch.dict('os.environ', {'LC_ALL': 'C.UTF-8', 'COLUMNS': '80'}):
    text = shown(lambda: cli_services.list_services(True))
assert text.split('CONTAINERS', 1)[1] == """
──────────

  CONTAINER                 STATUS                   INNER PORTS
  mlsk-beszel-agent         Up 10 minutes (healthy)  -
  mlsk-nginx-proxy-manager  Up 9 minutes             80, 81, 443
  mlsk-ntfy                 Exited (1) 2 hours ago   -
  mlsk-pihole               Up 12 minutes (healthy)  53, 67, 80, 123
  other                     Up 1 minute              9000-9002

OPEN PORTS
──────────

  0.0.0.0:9000-9002  other
  192.0.2.13:53      Pi-hole
  192.0.2.13:80      Nginx Proxy Manager
  192.0.2.13:443     Nginx Proxy Manager
  127.0.0.1:18008    Nginx Proxy Manager, only from this server
""", text

calls.clear()
text = shown(lambda: with_labctl(base, lambda: cli_services.restart('ntfy')))
assert calls == [('ntfy', ('--profile', '*', 'restart')), ('ntfy', ('up', '-d', '--wait', '--wait-timeout', '180', '--pull', 'never'))]
assert 'ntfy was restarted' in text
for bad, expected in (('nothing', "There is no service 'nothing'. The names are:"), ('homepge', "There is no service 'homepge'. Did you mean homepage? The names are:"),
                      ("what's up docker", 'Did you mean wud? The names are:')):
    err = io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(err):
        try:
            with_labctl(base, lambda: cli_services.restart(bad))
        except SystemExit:
            pass
        else:
            raise AssertionError('an unknown service must stop the command')
    message, _, names = err.getvalue().partition('are:\n\n')
    assert expected in ' '.join((message + 'are:').split()), err.getvalue()
    # Every name that the commands know, in columns: the list shows What's Up Docker, the command wants wud.
    assert names == ('    autokuma   homepage   nginx-proxy-manager   pihole        vaultwarden\n'
                     '    beszel     mailpit    ntfy                  uptime-kuma   wud\n\n'), names
err = io.StringIO()
with contextlib.redirect_stderr(err), contextlib.redirect_stdout(err):
    try:
        with_labctl(base, lambda: cli_services.restart('wud'), running=False)
    except SystemExit:
        pass
    else:
        raise AssertionError('a stopped service is started, not restarted')
assert 'mlsk start wud' in err.getvalue()
calls.clear()
followed = []
with patch.object(cli_services.service_log, 'follow', lambda name, argv, containers, _wait: followed.append((name, argv, containers))), patch.object(cli_services.sys.stdout, 'isatty', lambda: True, create=True), \
        patch.object(cli_services.service_log, 'containers', lambda listed: ['mlsk-beszel', 'mlsk-beszel-agent']):
    with_labctl(base, lambda: cli_services.show_logs('beszel'))
(name, argv, found), = followed
assert name == 'Beszel' and found == ['mlsk-beszel', 'mlsk-beszel-agent']
assert ' --profile * logs --tail 100 -f --timestamps' in ' '.join(argv), argv  # the agent log is included
print('LIST/RESTART/LOGS OK: state and address, restart waits and applies settings, unknown or stopped services explained, agent log included')

# --- 6. repair files, the helpers of doctor -----------------------------------------------------------------------------------
base = rendered()
for slug in ('wud', 'mailpit'):
    (base / slug / 'compose.yaml').chmod(0o640)
(base / 'mailpit/compose.yaml').chmod(0o600)                     # a wrong mode, as WUD leaves it
(base / 'mailpit/compose.yaml.back').write_text('old\n')         # the copy WUD makes
(base / 'mailpit/compose.yaml.back').chmod(0o644)
(base / 'wud/notifications.env').chmod(0o644)                     # it holds a token: only its owner reads it
problems = diagnose.ownership_problems(base, ['wud', 'mailpit', 'missing'])
assert sorted((path.name, oct(mode)) for path, _, _, mode in problems) == [('compose.yaml', '0o640'), ('compose.yaml.back', '0o640'), ('notifications.env', '0o600')]
changed = []
with patch.object(cli_base, 'ROOT', base), patch.object(cli_base, 'require_root'), patch.object(os, 'chown', side_effect=lambda *a: changed.append(a)):
    text = shown(cli_services.repair_files)
assert stat.S_IMODE((base / 'mailpit/compose.yaml').stat().st_mode) == 0o640 and stat.S_IMODE((base / 'mailpit/compose.yaml.back').stat().st_mode) == 0o640
assert stat.S_IMODE((base / 'wud/notifications.env').stat().st_mode) == 0o600
assert len(changed) == 3 and 'mailpit/compose.yaml.back' in text and 'wud/notifications.env' in text
assert diagnose.ownership_problems(base, ['wud', 'mailpit']) == []
with patch.object(cli_base, 'ROOT', base), patch.object(cli_base, 'require_root'):
    assert shown(cli_services.repair_files).split(None, 1)[1] == 'The files of the services are in order\n'

# WUD writes the new tag without the digest (found on the first Pi test): doctor shows it and repair writes it back
wud_image = [l for l in (base / 'mailpit/compose.yaml').read_text().splitlines() if l.strip().startswith('image:')][0].split()[1]
repo_tag = wud_image.split('@')[0]
assert '@sha256:' in wud_image and diagnose.unpinned_images(base, ['mailpit']) == []
compose = base / 'mailpit/compose.yaml'
compose.write_text(compose.read_text().replace(wud_image, repo_tag))
(base / 'mailpit/compose.yaml.back').write_text(compose.read_text())
assert diagnose.unpinned_images(base, ['mailpit']) == [(compose, repo_tag)]  # the .back copy is not counted
repository = repo_tag.rsplit(':', 1)[0]
fake_digest = 'sha256:' + 'ab' * 32
run_docker = lambda result: (lambda command, **kw: type('R', (), {'returncode': 0, 'stdout': json.dumps(result)})())
assert diagnose.local_digest(repo_tag, run_docker([repository + '@' + fake_digest])) == fake_digest
assert diagnose.local_digest(repo_tag, run_docker(['other/image@' + fake_digest])) == ''
assert diagnose.local_digest(repo_tag, run_docker([])) == ''
assert diagnose._repository('docker.io/library/nginx:1.25.0') == 'nginx' and diagnose._repository('ghcr.io/a/b:v1@sha256:' + 'c' * 64) == 'ghcr.io/a/b'
with patch.object(cli_base, 'ROOT', base), patch.object(cli_base, 'require_root'), patch.object(os, 'chown'), \
        patch.object(cli_services, 'image_mode', return_value='verified'), patch.object(diagnose, 'local_digest', return_value=fake_digest):
    text = shown(cli_services.repair_files)
assert 'Digest written back: mailpit' in text and repo_tag in compose.read_text() and (repo_tag + '@' + fake_digest) in compose.read_text()
assert diagnose.unpinned_images(base, ['mailpit']) == []
compose.write_text(compose.read_text().replace('@' + fake_digest, ''))
with patch.object(cli_base, 'ROOT', base), patch.object(cli_base, 'require_root'), patch.object(os, 'chown'), \
        patch.object(cli_services, 'image_mode', return_value='verified'), patch.object(diagnose, 'local_digest', return_value=''):
    assert 'No digest is known' in shown(cli_services.repair_files)

import datetime
now = datetime.datetime(2026, 11, 3, tzinfo=datetime.timezone.utc)
status = lambda **values: json.dumps(values)
assert diagnose.tailscale_summary(status(BackendState='NeedsLogin'))[0] == 'ERROR'
assert 'sign in again' in diagnose.tailscale_summary(status(BackendState='NeedsLogin'))[1]
assert diagnose.tailscale_summary(status(BackendState='Running', Self={'HostName': 'x'}), now)[0] == 'OK'
state, detail = diagnose.tailscale_summary(status(BackendState='Running', Self={'KeyExpiry': '2027-03-01T10:00:00Z'}), now)
assert state == 'WARNING' and 'key expires on 2027-03-01' in detail and 'Tailscale Admin' in detail
state, detail = diagnose.tailscale_summary(status(BackendState='Running', Self={'KeyExpiry': '2026-11-20T10:00:00Z'}), now)
assert state == 'WARNING' and 'expires in 17 days' in detail
assert diagnose.tailscale_summary(status(BackendState='Running', Self={'KeyExpiry': '2026-10-01T10:00:00Z'}), now)[0] == 'ERROR'
assert diagnose.tailscale_summary('not json')[0] == 'ERROR'
assert diagnose.blocked_domains('ads.example.com|42\ntracker.example.net|7\n\nbroken\n') == [('ads.example.com', 42), ('tracker.example.net', 7)]
assert 'status IN (1,4,5,6,7,8,9,10,11,18)' in diagnose.BLOCKED_SQL and 'LIMIT 5' in diagnose.BLOCKED_SQL
print('REPAIR/DOCTOR HELPERS OK: compose file owner and mode, Tailscale state and key expiry, blocked domains')

# --- 7. doctor, end to end with fakes -----------------------------------------------------------------------------------------------------
base = rendered()
(base / '_lab').mkdir(exist_ok=True)
rows = {'docker': (0, '27.0'), 'tailscale': (0, status(BackendState='Running', Self={'KeyExpiry': '2027-03-01T10:00:00Z'}))}


def fake_subprocess(command, **kwargs):
    code, out = rows[command[0]]
    return type('R', (), {'returncode': code, 'stdout': out})()


cli_diagnostics.watch._uptime = lambda: 86400  # the machine that runs the tests may have started a moment ago


class SilentNpm:
    """Never the real proxy: on an installed server it refuses the test login and doctor then asks for one."""
    def authenticate(self, timeout=0, quiet=False):
        raise OSError('not reachable')


def fake_compose_doctor(slug, *args, **kwargs):
    assert slug == 'pihole' and args[:4] == ('exec', '-T', 'app', 'pihole-FTL') and args[4:6] == ('sqlite3', '-readonly')
    return type('R', (), {'stdout': 'ads.example.com|42\n'})()


class WorkingNpm(SilentNpm):
    days = 89

    def authenticate(self, timeout=0, quiet=False):
        pass

    def request(self, path, *_args, **_kwargs):
        raise AssertionError('the certificate and the page are faked')


import time as _time
import watch
import default_site


def run_doctor(*, everything=False, npm=WorkingNpm, states=None, token=True, channel='both', bot=None, checks=None, blocked='', key=None, bot_runs=True, problems=()):
    """The output of doctor for a server where all is well, except what is given."""
    watch.save_state(base, {**watch.new_state(), 'last_run': _time.time() - 300, 'checks': checks or {}})
    rows['tailscale'] = (0, status(BackendState='Running', Self={'KeyExpiry': key} if key else {}))
    end = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=npm.days, hours=1) if hasattr(npm, 'days') else None

    def compose(slug, *args, **kwargs):
        fake_compose_doctor(slug, *args, **kwargs)
        return type('R', (), {'stdout': blocked})()
    with patch.object(cli_base, 'ROOT', base), patch.object(subprocess, 'run', side_effect=fake_subprocess), \
            patch.object(final_summary, 'service_state', lambda _root, app, _live: (states or {}).get(app['slug'], 'RUNNING')), \
            patch.object(cli_base, 'compose', side_effect=compose), patch.object(notifications, 'ntfy_token_valid', return_value=token), \
            patch.object(cli_base, 'WILDCARD', '*.lab.duckdns.org'), patch.object(cli_proxy, 'Npm', npm), patch.object(cli_proxy, 'certificate_end', return_value=(end, npm.days) if end else None), \
            patch.object(default_site, 'problems', return_value=[]), patch.object(notifications, 'channel', return_value=channel), \
            patch.object(cli_diagnostics.telegram_bot, 'settings', return_value=bot or {'enabled': False, 'actions': False, 'danger': False}), \
            patch.object(cli_diagnostics.telegram_setup, 'service_active', return_value=bot_runs), \
            patch('diagnose.ownership_problems', return_value=list(problems)), patch('diagnose.unpinned_images', return_value=[]), \
            patch.object(cli_diagnostics.shutil, 'disk_usage', return_value=type('U', (), {'free': 439.2 * 1024**3})()), \
            patch.dict('os.environ', {'LC_ALL': 'C.UTF-8', 'COLUMNS': '80'}):
        return shown(lambda: cli_diagnostics.doctor(everything))


import datetime
(base / 'vaultwarden/.env').write_text((base / 'vaultwarden/.env').read_text().replace('SIGNUPS_ALLOWED="true"', 'SIGNUPS_ALLOWED="false"'))
text = run_doctor()
assert text.lstrip('\n') == """melSanKel - DIAGNOSTICS
───────────────────────

  ✓ System         Docker and Tailscale are running
  ✓ Services       all 10 are running
  ✓ Checks         no open alerts, last check 5 min ago
  ✓ Notifications  ntfy accepts messages
  ✓ Proxy          works, the certificate is valid for 89 days
  ✓ Files          in order
  ✓ DNS            Pi-hole blocked nothing in the last 24 hours
  ✓ Storage        439.2 GiB free

  Everything works.
  Every detail: mlsk doctor --all
""", text
# a settings file of root (a command with sudo wrote it): the reason and the repair, said once, not a look at a log that says nothing
real_access = os.access
with patch.object(os, 'access', side_effect=lambda path, mode, **k: Path(path).name != 'notifications.env' and real_access(path, mode, **k)):
    text = run_doctor(states={'wud': 'ERROR'}, problems=[(base / 'wud/notifications.env', 1000, 1000, 0o600)])
    everything = run_doctor(everything=True, states={'wud': 'ERROR'}, problems=[(base / 'wud/notifications.env', 1000, 1000, 0o600)])
assert "\n  ✗ The settings of What's Up Docker cannot be read without sudo. Repair them:\n\n    sudo mlsk repair files\n\n  ✓ System " in text, text
assert '  1 thing needs attention.' in text and 'mlsk logs' not in text and '✓ Files' not in text, text
assert 'some cannot be read without sudo' in everything, everything
text = run_doctor(states={'wud': 'ERROR'})
assert "Docker does not say whether What's Up Docker is running. Look at its log:\n\n    mlsk logs wud" in text, 'another reason: the file can be read'
# everything: nothing that doctor knew before is lost
everything = run_doctor(everything=True, blocked='ads.example.com|42\n')
port = catalogue.read_env(base / 'nginx-proxy-manager/.env')['HOST_PORT']
import re
end = re.search(r'expires (\S+ \S+), in 89 days', everything).group(1)
assert everything.lstrip('\n') == f"""melSanKel - DIAGNOSTICS
───────────────────────

  System
    ✓ Docker               running
    ✓ Tailscale            running
                           the key does not expire
    ✓ Storage              439.2 GiB free

  Services
    ✓ Vaultwarden          running
    ✓ Uptime Kuma          running
    ✓ AutoKuma             running
    ✓ ntfy                 running
    ✓ What's Up Docker     running
    ✓ Beszel               running
    ✓ Pi-hole              running
    ✓ Nginx Proxy Manager  running
    ✓ Mailpit              running
    ✓ Homepage             running

  Checks
    ✓ Last run             5 min ago
    ✓ Open alerts          none

  Access
    ✓ Certificate          *.lab.duckdns.org
                           expires {end}, in 89 days
    ✓ Unknown addresses    get a 404 page
    ✓ Vaultwarden          new accounts are closed

  Notifications
    ✓ ntfy                 accepts messages from melSanKel

  Files
    ✓ Compose files        right owner and permissions
    ✓ Image digests        every image is pinned

  DNS
    ✓ Blocked names        blocked most in the last 24 hours:
                           ads.example.com, 42 times

  Not checked
    Disk health            this disk does not report it

IF THE PROXY DOES NOT WORK
──────────────────────────

  Open its admin page from your computer:

    ssh -L 8181:127.0.0.1:{port} {catalogue.USER}@{catalogue.HOST}

  Then open in the browser:

    http://127.0.0.1:8181
""", everything
# with a problem: it comes first with the way on, and the part does not also stand below as fine
text = run_doctor(everything=True, states={'beszel': 'STOPPED'}, npm=SilentNpm)
assert text.index('✗ Beszel is not running. Start it:') < text.index('  System\n') and 'Beszel               running' not in text and '2 things need attention.' in text, text
assert text.count('ssh -L') == 1 and 'IF THE PROXY' not in text, 'the way in stands at the problem'
# a service that runs but does not work is not fine (doctor looked only whether the container runs); what is wrong is said first
text = run_doctor(states={'beszel': 'UNHEALTHY', 'ntfy': 'STOPPED'}, blocked='ads.example.com|42\ntrack.example.org|7\n')
assert text.index('✗ ntfy is not running. Start it:\n\n    mlsk start ntfy\n') < text.index('✗ Beszel does not work correctly. Restart it:\n\n    mlsk restart beszel\n') \
    < text.index('✓ System '), text
assert '✓ Services' not in text and '2 things need attention.' in text and 'Everything works' not in text
assert '                   Blocked most in the last 24 hours:\n                   ads.example.com\n                   track.example.org\n' in text, text
# the way into the proxy appears when the proxy does not answer
text = run_doctor(npm=SilentNpm)
flat = ' '.join(text.split())
assert '✗ Nginx Proxy Manager: does not answer, so the HTTPS addresses do not work' in flat and f'ssh -L 8181:127.0.0.1:{port} ' in flat, text
assert '1 thing needs attention.' in text and 'ssh -L' not in run_doctor()
# Right after a start the services are still starting: said once, and nothing looks broken (found on the Raspberry Pi 26. 12. 2026).
with patch.object(cli_diagnostics.watch, '_uptime', lambda: 60):
    text = run_doctor(states={'homepage': 'NOT READY', 'uptime-kuma': 'NOT READY'}, npm=SilentNpm)
    hot = run_doctor(states={'homepage': 'NOT READY'}, checks={'temperature': {'state': 'warning', 'detail': 'The processor is at 71 °C.', 'since': 1}})
    everything = run_doctor(everything=True, npm=SilentNpm)
    assert 'just started' not in run_doctor() and 'Everything works.' in run_doctor()
assert text.lstrip('\n') == """melSanKel - DIAGNOSTICS
───────────────────────

  i The server has just started, some services need a moment.
    Run this again in a few minutes.

  ✓ System         Docker and Tailscale are running
  ✓ Checks         no open alerts, last check 5 min ago
  ✓ Notifications  ntfy accepts messages
  ✓ Files          in order
  ✓ DNS            Pi-hole blocked nothing in the last 24 hours
  ✓ Storage        439.2 GiB free

  Every detail: mlsk doctor --all
""", text
assert '71 °C' in hot and '1 thing needs attention.' in hot and 'just started' in hot, hot
assert 'just started' in everything and 'does not answer' not in everything and 'need' in everything and 'attention' not in everything, everything
# A session that is older than the access to Docker: one reason with the way on, not thirteen services that look broken.
import docker_access
with patch.object(docker_access, 'session_is_older', return_value=True), patch.object(catalogue, 'USER', 'rpi'), patch.object(catalogue, 'HOST', '192.0.2.20'):
    text = run_doctor(bot={'enabled': True, 'actions': True, 'danger': False})
    everything = run_doctor(everything=True)
assert text.lstrip('\n') == """melSanKel - DIAGNOSTICS
───────────────────────

  ✗ This SSH session has no access to Docker yet. Connect again:

    exit
    ssh rpi@192.0.2.20

  ✓ System         Tailscale is running
  ✓ Checks         no open alerts, last check 5 min ago
  ✓ Notifications  the Telegram bot is running
  ✓ Proxy          works, the certificate is valid for 89 days
  ✓ Files          in order
  ✓ Storage        439.2 GiB free

  1 thing needs attention.
  Every detail: mlsk doctor --all
""", text
assert '    Services' in everything.split('Not checked')[1] and 'it needs Docker' in everything and '1 thing needs attention.' in everything, everything
# Alerts have their title, and what helps against both is said once.
cooling = 'Improve the cooling: a heat sink, a fan or an open case.'
text = run_doctor(checks={'temperature': {'state': 'warning', 'detail': 'The processor is at 71 °C.\n' + cooling, 'since': 1},
                          'heat': {'state': 'warning', 'detail': 'It happened since the last start (temperature limit), not now.\n' + cooling, 'since': 1}})
assert """
  ! The server was slowed down by heat
    It happened since the last start (temperature limit), not now.
  ! The server is running hot
    The processor is at 71 °C.

    Improve the cooling: a heat sink, a fan or an open case.

  ✓ System """ in text and '2 things need attention.' in text, text
text = run_doctor(checks={'temperature': {'state': 'warning', 'detail': 'The processor is at 71 °C.\n' + cooling, 'since': 1},
                          'units': {'state': 'warning', 'detail': 'smartd', 'since': 1}})
assert '    ' + cooling + '\n\n  ! A system service failed\n    smartd\n\n  ✓ System' in text, text
# an open alert is said in its own words; a token, the certificate, the key and the bot as well
text = ' '.join(run_doctor(checks={'disk-system': {'state': 'critical', 'detail': '/ is 95% full, 2.0 GiB free.', 'since': 1}}, token=False, key='2027-03-01T10:00:00Z',
                           npm=type('Soon', (WorkingNpm,), {'days': 5}), bot={'enabled': True, 'actions': False, 'danger': False}, bot_runs=False).split())
for part in ('✗ The disk is almost full / is 95% full', '✗ ntfy token: not accepted by ntfy; run: mlsk internal ntfy-init', '! Certificate:', 'in 5 days',
             '! Tailscale: running, but the key expires on 2027-03-01', '! Telegram bot: on, but the service does not run', '5 things need attention.'):
    assert part in text, (part, text)
assert '✓ Notifications  ntfy accepts messages\n                   the Telegram bot is running\n' in run_doctor(bot={'enabled': True, 'actions': False, 'danger': False})
assert 'ntfy' not in run_doctor(channel='telegram') and 'not used, you chose only Telegram' in run_doctor(channel='telegram', everything=True)
vault_admin.write_window(base, 10)
(base / 'vaultwarden/.env').write_text((base / 'vaultwarden/.env').read_text().replace('SIGNUPS_ALLOWED="false"', 'SIGNUPS_ALLOWED="true"'))
text = ' '.join(run_doctor().split())
assert '! Vaultwarden: new accounts are allowed until' in text and 'close with: mlsk vault signups close' in text, text
print('DOCTOR OK: Tailscale key, ntfy token, proxy admin address with the SSH way, open registration, file owners, blocked domains')

# --- 8. selftest, help, the summary ----------------------------------------------------------------------------------------------------------
vault_base = rendered()
(vault_base / '_lab').mkdir(exist_ok=True)
context = lambda **values: selftest.Context(sample_config(), vault_base, clock=lambda: 1_000_000, **values)
assert selftest.vault_check(context()).status == selftest.FAIL  # open from the start, no window yet
(vault_base / 'vaultwarden/.env').write_text((vault_base / 'vaultwarden/.env').read_text().replace('SIGNUPS_ALLOWED="true"', 'SIGNUPS_ALLOWED="false"'))
assert selftest.vault_check(context()).status == selftest.PASS
(vault_base / 'vaultwarden/.env').write_text((vault_base / 'vaultwarden/.env').read_text().replace('SIGNUPS_ALLOWED="false"', 'SIGNUPS_ALLOWED="true"'))
result = selftest.vault_check(context())
assert result.status == selftest.FAIL and 'mlsk vault signups close' in result.detail
vault_admin.write_window(vault_base, 15, now=1_000_000 - 60)
assert selftest.vault_check(context()).status == selftest.PASS
vault_admin.write_window(vault_base, 15, now=1_000_000 - 3600)
assert selftest.vault_check(context()).status == selftest.FAIL
assert selftest.vault_check(selftest.Context(sample_config(), tempfile.mkdtemp())).status == selftest.SKIPPED

text = shown(cli_main.help_all)
for row in ('mlsk vault sync', 'sudo mlsk vault signups open [MINUTES]', 'mlsk vault signups close', 'sudo mlsk vault admin enable [MINUTES]', 'mlsk vault admin disable',
            'mlsk restart SERVICE', 'mlsk list', 'mlsk repair proxy|dns|kuma|homepage', 'sudo mlsk repair files'):
    assert row in text, row
watch_run = (ROOT / 'src/cli/watching.py').read_text()
watch_run = watch_run[watch_run.index('def watch_run():'):]
# the safety net of the sign-up window stays in the timer run: inside the lock (it restarts Vaultwarden), before the checks
assert watch_run.index('operation_lock(checks=True)') < watch_run.index('vault.vault_signups_expire') < watch_run.index('vault.vault_admin_expire') < watch_run.index('watch.run(host)')
print('CORE BASICS TEST OK')

# The names are not tied to one device: containers and projects start with mlsk-, the network is mlsk_lab (not rpi-/rpi_)
import re as _re
_names = [p for p in [*(ROOT / 'src').glob('*.py'), *(ROOT / 'scripts').glob('*.sh'), ROOT / 'install.sh']
          if _re.search(r'\brpi[-_]', p.read_text())]
assert not _names, f'rpi- names left in {[p.name for p in _names]}'
print('CORE BASICS NAMES OK: no rpi- prefix in the program')
