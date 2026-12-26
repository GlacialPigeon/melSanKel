#!/usr/bin/env python3
"""Shared output, prompts, step runner, logs, redaction, notifications, selftest and report (branch 1)."""
import contextlib
import io
import json
import os
import pty
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
import events
import interaction
import notifications
import redact
import report
import core_images
import selftest
import wud_api
import steps
import terminal_format as tf

CLEAN_ENV = {k: v for k, v in os.environ.items()
             if k not in ('NO_COLOR', 'MLSK_OUT_STATE', 'MLSK_OUT_OWNER', 'LANG', 'LC_ALL', 'LC_CTYPE', 'COLUMNS')}


def run_python(code, env=None, tty=False):
    """Run `code` with src on the path; returns raw stdout bytes (through a pty when `tty`)."""
    full = {**CLEAN_ENV, 'PYTHONPATH': str(ROOT / 'src'), 'LANG': 'C.UTF-8', 'LC_ALL': 'C.UTF-8', 'TERM': 'xterm', **(env or {})}
    command = [sys.executable, '-c', code]
    if not tty:
        return subprocess.run(command, env=full, capture_output=True).stdout
    master, slave = pty.openpty()
    try:
        subprocess.run(command, env=full, stdout=slave, stderr=slave)
        os.close(slave)
        slave = -1
        chunks = b''
        while True:
            try:
                data = os.read(master, 65536)
            except OSError:
                break
            if not data:
                break
            chunks += data
        return chunks
    finally:
        os.close(master)
        if slave >= 0:
            os.close(slave)


def lines_of(data):
    return data.decode().replace('\r', '').splitlines()


# --- 1. State-class colours: only on a terminal, never in a file or pipe -----------------------
SAMPLE = ("import terminal_format as t\n"
          "t.status('  ','done','success');t.status('  ','careful','warning');t.status('  ','broken','error')\n"
          "t.heading('TITLE');t.note('secondary');t.command_block('echo hi')\n")
assert b'\x1b[' in run_python(SAMPLE, tty=True)
assert b'\x1b[' not in run_python(SAMPLE, tty=False)
assert b'\x1b[' not in run_python(SAMPLE, env={'TERM': 'dumb'}, tty=True)
tty_text = run_python(SAMPLE, tty=True).decode()
assert '\x1b[32m' in tty_text and '\x1b[1;33m' in tty_text or '\x1b[33m' in tty_text, tty_text
assert '\x1b[31m' in tty_text and '\x1b[36m' in tty_text and '\x1b[2m' in tty_text
for forbidden in ('\x1b[34m', '\x1b[35m', '\x1b[90m', '\x1b[37m'):
    assert forbidden not in tty_text, forbidden
for state, kind in (('FAILED', 'error'), ('OK', 'success'), ('PASS', 'success'), ('FAIL', 'error'),
                    ('SKIPPED', 'warning'), ('whatever', 'info')):
    assert tf.state_kind(state) == kind, state
print('COLOURS OK: 16-colour palette only on a terminal; files, pipes and TERM=dumb stay plain')

# --- 2. UTF-8 and ASCII fallback --------------------------------------------------------------
PROBE = "import terminal_format as t;t.status('  ','done','success');t.heading('HEAD')"
utf = run_python(PROBE, env={'LANG': 'en_US.UTF-8', 'LC_ALL': 'C.UTF-8'}).decode()
assert '✓' in utf and '─' in utf, utf
for env in ({'LANG': 'C', 'LC_ALL': 'C'}, {'LANG': 'C', 'LC_ALL': ''}, {'LANG': '', 'LC_ALL': 'POSIX'}):
    plain = run_python(PROBE, env=env).decode()
    assert '[OK]' in plain and '✓' not in plain and '─' not in plain, (env, plain)
print('LOCALE OK: UTF-8 symbols, ASCII fallback for LANG=C / LC_ALL=C')

# --- 3. Width: text wraps, commands and the recovery key never do ---------------------------
LONG = ('A fairly long sentence that has to wrap on a narrow terminal but may stay on one line on a wide one, '
        'because only authored text is wrapped. ') * 2
KEY = 'AGE-SECRET-KEY-1' + 'Q' * 60
CMD = 'rclone authorize "drive" "' + 'token' * 12 + '"'
for columns in ('60', '120'):
    code = ("import terminal_format as t;t.wrapped(%r);t.command_block(%r);t.literal(%r, indent='    ')" % (LONG, CMD, KEY))
    out = lines_of(run_python(code, env={'COLUMNS': columns}))
    width = int(columns)
    assert '    ' + CMD in out and '    ' + KEY in out, (columns, out)
    text_lines = [line for line in out if line.strip() and CMD not in line and KEY not in line]
    assert all(tf.display_width(line) <= width for line in text_lines), (columns, text_lines)
    if columns == '60':
        assert len(text_lines) > 3
print('WIDTH OK: text wraps at 60 and 120 columns; commands and the recovery key stay on one line')

# --- 4. Never two blank lines in a row, also across processes --------------------------------
with tempfile.TemporaryDirectory() as temp:
    state = Path(temp) / 'state'
    state.write_text('0')
    env = {'MLSK_OUT_STATE': str(state)}
    first = lines_of(run_python("import terminal_format as t;t.output('a');t.output('');", env=env))
    second = lines_of(run_python("import terminal_format as t;t.output('');t.output('');t.output('b')", env=env))
    combined = first + second
    for left, right in zip(combined, combined[1:]):
        assert left.strip() or right.strip(), combined
    assert 'b' in combined
    state.unlink()
    run_python("import terminal_format as t;t.output('x')", env=env)
    assert not state.exists(), 'a removed state file must not be re-created'
print('BLANK LINES OK: no double blank line, even across processes')

# --- 5. Prompts ------------------------------------------------------------------------------
buffer = io.StringIO()
with contextlib.redirect_stdout(buffer), patch('builtins.input', side_effect=['', '', 'x', 'a@b']):
    value = interaction.ask('e-mail', check=lambda v: None if '@' in v else 'it must contain @.')
assert value == 'a@b'
shown = buffer.getvalue()
assert 'E-mail: a value is required.' in shown and 'E-mail: it must contain @.' in shown, shown
prompts = []
with contextlib.redirect_stdout(io.StringIO()), patch('builtins.input', side_effect=lambda p: prompts.append(p) or ''):
    assert interaction.ask('domain', default='example.org') == 'example.org'
    assert interaction.ask('note', optional=True) == ''
assert prompts == ['  Domain [default: example.org]: ', '  Note (optional): '], prompts
secret_prompts = []
with patch('getpass.getpass', side_effect=lambda p: secret_prompts.append(p) or ' pass word '):
    assert interaction.ask('password', secret=True, strip=False) == ' pass word '
assert secret_prompts == ['  Password (hidden): ']
# Numbered choices have no default (49): Enter only shows the prompt again.
choice_prompts = []
def scripted(answers):
    queue = iter(answers)
    def fake(prompt):
        choice_prompts.append(prompt)
        return next(queue)
    return fake
shown = io.StringIO()
with contextlib.redirect_stdout(shown), patch('builtins.input', side_effect=scripted(['', '  ', '9', 'x', '2'])):
    assert interaction.choice(['1', '2']) == '2'
assert choice_prompts == ['  Choice: '] * 5, choice_prompts
assert shown.getvalue().count('Choose 1 or 2.') == 2 and 'default' not in shown.getvalue().lower(), shown.getvalue()
shown = io.StringIO()
with contextlib.redirect_stdout(shown), patch('builtins.input', side_effect=['', '7', '3']):
    assert interaction.choice(['1', '2', '3', '4']) == '3'
assert shown.getvalue().count('Choose a listed number.') == 1 and shown.getvalue().count('Choose 1') == 0
# y/yes and n/no only on two-option confirmations
with contextlib.redirect_stdout(io.StringIO()), patch('builtins.input', side_effect=['y', 'YES', ' n ', 'no']):
    assert interaction.choice(['1', '2'], yes_no=True) == '1'
    assert interaction.choice(['1', '2'], yes_no=True) == '1'
    assert interaction.choice(['1', '2'], yes_no=True) == '2'
    assert interaction.choice(['1', '2'], yes_no=True) == '2'
with contextlib.redirect_stdout(io.StringIO()), patch('builtins.input', side_effect=['y', '1']):
    assert interaction.choice(['1', '2']) == '1'  # plain menus take numbers only
for answer in ('1', 'y', 'YES', ' yes '):
    with contextlib.redirect_stdout(io.StringIO()), patch('builtins.input', return_value=answer):
        interaction.confirm('Is it done?')
for answer in ('2', 'n', 'No'):
    with contextlib.redirect_stdout(io.StringIO()), patch('builtins.input', return_value=answer):
        try:
            interaction.confirm('Is it done?')
        except interaction.Paused:
            pass
        else:
            raise AssertionError('2, n or no must pause')
# Enter never completes or pauses a confirmation: it asks again.
with contextlib.redirect_stdout(io.StringIO()), patch('builtins.input', side_effect=['', '', 'y']):
    interaction.confirm('Is it done?')
with contextlib.redirect_stdout(io.StringIO()), patch('builtins.input', side_effect=['', '2']):
    try:
        interaction.confirm('Is it done?')
    except interaction.Paused:
        pass
    else:
        raise AssertionError('2 after Enter must pause')
with contextlib.redirect_stdout(io.StringIO()), patch('builtins.input', side_effect=EOFError):
    try:
        interaction.confirm('Is it done?')
    except interaction.Paused:
        pass
    else:
        raise AssertionError('End of input must pause')
print('PROMPTS OK: unified prompt text, rejection says what was checked, "Choice: " has no default, Enter asks again, 1/y/yes continue')

# --- 6. Redaction ----------------------------------------------------------------------------
SECRETS = [
    'AGE-SECRET-KEY-1' + 'ABCDEFGHJKLMNPQRSTUVWXYZ' * 3,
    'tskey-auth-kABC123def456-GHIJ789klm',
    'https://login.tailscale.com/a/1234567890abcdef',
    '123456789:' + 'AAH' + 'x' * 32,
    'Authorization: Basic ' + 'dXNlcjpwYXNzd29yZA==' * 2,
    'Authorization: Bearer ' + 'abcdef0123456789abcdef',
    'https://admin:hunter2secret@host.example/path',
    'https://x.example/api?token=supersecretvalue&a=1',
    'NTFY_ADMIN_PASSWORD=correct-horse-battery',
    'BESZEL_KEY=ssh-ed25519AAAAC3Nza',
]
for secret in SECRETS:
    cleaned = redact.redact_secrets('line before\n' + secret + '\nline after')
    for fragment in ('ABCDEFGHJKLMNPQRSTUVWXYZ', 'kABC123def456', '1234567890abcdef', 'AAHxxxx', 'dXNlcjpwYXNzd29yZA',
                     'abcdef0123456789abcdef', 'hunter2secret', 'supersecretvalue', 'correct-horse-battery', 'ssh-ed25519AAAAC3Nza'):
        assert fragment not in cleaned, (secret, cleaned)
    assert 'line before' in cleaned and 'line after' in cleaned
assert redact.redact_secrets(redact.redact_secrets(SECRETS[0])) == redact.redact_secrets(SECRETS[0])
identified = redact.redact('mail me@example.org at host.example.org / 192.168.1.20 and 192.168.1.200',
                           identifiers={'domain': 'example.org', 'lan_ip': '192.168.1.20', 'email': 'me@example.org'})
assert identified == 'mail <EMAIL> at host.<DOMAIN> / <LAN_IP> and 192.168.1.200', identified
visible = redact.redact('host.example.org 192.168.1.20')
assert 'example.org' in visible and '192.168.1.20' in visible
print('REDACTION OK: keys, tokens, login URLs, Basic/Bearer, URL passwords; identifiers only on request')

# --- 7. Step runner, event log and details log ------------------------------------------------
with tempfile.TemporaryDirectory() as temp:
    clone = Path(temp)
    err = io.StringIO()
    with contextlib.redirect_stdout(io.StringIO()):
        assert steps.execute(clone, 'system', 'Install packages', ['bash', '-c', 'echo \x1b[31mhello\x1b[0m; echo more']) == 0
        with contextlib.redirect_stderr(err):
            code = steps.execute(clone, 'system', 'Break things',
                                 ['bash', '-c', 'echo TOKEN=leakedvalue123; echo "partial output"; exit 7'])
        assert code == 7
        steps.execute(clone, 'tailscale', 'Third', ['true'])
    for path in (events.events_path(clone), events.details_path(clone)):
        assert stat.S_IMODE(path.stat().st_mode) == 0o600, path
    items = events.read_events(clone)
    assert [item['id'] for item in items] == ['S01', 'S02', 'S03'], items
    assert [item['result'] for item in items] == ['OK', 'FAILED', 'OK']
    assert items[1]['exit_code'] == 7 and items[1]['phase'] == 'system' and items[1]['label'] == 'Break things'
    assert {'started', 'duration_s', 'command'} <= set(items[0])
    details = events.details_path(clone).read_text()
    assert '== S01 Install packages (' in details and '== S02 exit code 7' in details
    assert '\x1b' not in details and 'hello' in details
    assert 'partial output' in err.getvalue() and 'Details:' in err.getvalue() and '(step S02)' in err.getvalue()
    assert 'leakedvalue123' not in err.getvalue(), 'secrets must not be shown after a failed step'
    assert events.step_output(clone, 'S02')[1] == 'partial output'
    # IDs continue in a later process.
    with contextlib.redirect_stdout(io.StringIO()):
        steps.execute(clone, 'later', 'Fourth', ['true'])
    assert events.read_events(clone)[-1]['id'] == 'S04'
    # Phase timing is recorded; short phases are silent.
    quiet = io.StringIO()
    with contextlib.redirect_stdout(quiet):
        steps.phase_done(clone, 'system', 2.0)
        assert quiet.getvalue() == ''
        steps.phase_done(clone, 'system', 75.0)
    assert 'Took ' in quiet.getvalue() and quiet.getvalue().strip().endswith('.'), quiet.getvalue()
    assert events.read_events(clone)[-1]['kind'] == 'phase'
    # A command line with a secret is redacted in the event log.
    with contextlib.redirect_stdout(io.StringIO()):
        steps.execute(clone, 'x', 'Login', ['true', '--authkey=tskey-auth-kABC123def456-GHIJ789klm'])
    assert 'kABC123def456' not in events.events_path(clone).read_text()
    assert 'kABC123def456' not in events.details_path(clone).read_text()
    # Artifacts known to reset
    (clone / 'melsankel-report-2026-11-01-1200.txt').write_text('r')
    names = {path.name for path in events.local_artifacts(clone)}
    assert names == {events.EVENTS_NAME, events.DETAILS_NAME, 'melsankel-report-2026-11-01-1200.txt'}
print('STEP RUNNER OK: events, details log (0600, no ANSI), IDs continue, failure tail and path, phase timing')

# --- 8. Progress: one line per step without a terminal --------------------------------------
progress_output = run_python("import terminal_format as t\nwith t.Progress('Working') as p:\n    p.done(True)\n").decode()
assert progress_output.count('\n') <= 2 and 'Working' in progress_output and '\r' not in progress_output, repr(progress_output)
print(tf.format_duration(5), '|', tf.format_duration(125))
print('PROGRESS OK: plain one-line result without a terminal')

# --- 9. Reset removes the diagnostics ---------------------------------------------------------
import reset_state
with tempfile.TemporaryDirectory() as temp:
    clone = Path(temp)
    for name in (events.EVENTS_NAME, events.DETAILS_NAME, 'melsankel-report-2026-11-01-1200.txt', 'melsankel-report-2026-11-02-0900.txt'):
        (clone / name).write_text('x')
    keep = clone / 'keep.txt'
    keep.write_text('keep')
    removed = reset_state.remove_diagnostics(clone)
    assert len(removed) == 4 and keep.exists()
    assert not any((clone / name).exists() for name in (events.EVENTS_NAME, events.DETAILS_NAME))
    assert not list(clone.glob('melsankel-report-*.txt'))
print('RESET OK: event log, details log and reports are removed')

# --- 10. Notifications -----------------------------------------------------------------------
assert set(notifications.LEVELS) == {'critical', 'warning', 'recovery', 'info'}
assert [notifications.LEVELS[name]['priority'] for name in ('critical', 'warning', 'recovery', 'info')] == [5, 4, 3, 2]
assert notifications.LEVELS['critical']['tag'] == 'rotating_light' and notifications.LEVELS['recovery']['tag'] == 'white_check_mark'
assert notifications.LEVELS['info']['silent'] and not notifications.LEVELS['critical']['silent']
escaped = notifications.telegram_text('warning', 'a <b> & c', 'x < y & z > w', 'https://e.example/?a=1&b=2')
assert '<b>a &lt;b&gt; &amp; c</b>' in escaped and 'x &lt; y &amp; z &gt; w' in escaped and 'a=1&amp;b=2' in escaped, escaped
long_text = notifications.telegram_text('critical', 'T', 'word ' * 3000, 'https://e.example/x')
assert len(long_text) <= 4096 and long_text.endswith('https://e.example/x') and '\u2026' in long_text
try:
    notifications.telegram_text('loud', 'T', 'B')
except ValueError:
    pass
else:
    raise AssertionError('unknown level accepted')

sent = {}
def fake_request(url, address, *, method='GET', headers=None, data=None, timeout=10, limit=65536):
    sent.update(url=url, address=address, method=method, headers={k.lower(): v for k, v in headers.items()}, body=data)
    return 200, ''
with tempfile.TemporaryDirectory() as temp:
    stacks = Path(temp)
    (stacks / 'ntfy').mkdir()
    (stacks / 'ntfy/.env').write_text('NTFY_PUBLISHER_USER=publisher\nNTFY_PUBLISHER_TOKEN=tk_test123\n')
    with patch.object(notifications, 'root', return_value=stacks), \
         patch.object(notifications, 'load', return_value={'domain': {'name': 'example.org'}, 'network': {'host_ip': '192.0.2.20'}}), \
         patch.object(notifications, 'ntfy_local_address', return_value=None), \
         patch('pinned_https.request', fake_request):
        # without the container address the public one is used; the publisher token, never a password
        notifications.send_ntfy('Title', 'Body', level='critical', url='https://vault.example.org')
        assert sent['url'] == 'https://ntfy.example.org/lab-alerts' and sent['address'] == '192.0.2.20' and sent['method'] == 'POST'
        assert sent['headers']['authorization'] == 'Bearer tk_test123'
        assert sent['headers']['priority'] == '5' and sent['headers']['tags'] == 'rotating_light'
        assert sent['headers']['click'] == 'https://vault.example.org' and sent['headers']['title'] == 'Title'
        notifications.send_ntfy('Title', 'Body', level='info')
        assert sent['url'].endswith('/lab-info') and sent['headers']['click'] == 'https://kuma.example.org' and sent['headers']['priority'] == '2'  # a tap always opens something (5.7)
        notifications.send_ntfy('Title', 'Body', level='recovery', topic='lab-info')
        assert sent['url'].endswith('/lab-info')
        assert [notifications.topic_for(level) for level in ('critical', 'warning', 'recovery', 'info')] == ['lab-alerts', 'lab-alerts', 'lab-alerts', 'lab-info']

    # notify: one failing channel does not stop the other; failures are logged for the report.
    calls = []
    with patch.object(notifications, 'channel', return_value='both'), \
         patch.object(notifications, 'send_ntfy', side_effect=lambda *a, **k: calls.append(('ntfy', k['level']))), \
         patch.object(notifications, 'root', return_value=stacks), \
         patch.object(notifications, '_telegram_send', side_effect=RuntimeError('boom')), \
         patch.object(notifications, '_log_failure') as logged:
        (stacks / '_lab').mkdir()
        (stacks / '_lab/telegram.json').write_text(json.dumps({'token': '1:x', 'chat_id': 5}))
        result = notifications.notify('recovery', 'T', 'B', strict=False)
        assert result == {'ntfy': 'SENT', 'telegram': 'FAILED'} and calls == [('ntfy', 'recovery')]
        logged.assert_called_once()
        try:
            notifications.notify('recovery', 'T', 'B')
        except RuntimeError as exc:
            assert 'telegram' in str(exc)
        else:
            raise AssertionError('strict notify must raise')

# Telegram: silent for info, retry_after honoured, ~1 message per second.
attempts, slept = [], []
def flaky(token, method, data=None):
    attempts.append(data)
    if len(attempts) == 1:
        raise notifications.RateLimited(3)
notifications._telegram_last_sent = 0.0
with patch.object(notifications, 'telegram_request', side_effect=flaky), patch('time.sleep', side_effect=slept.append):
    notifications._telegram_send('1:x', 5, 'text', True)
assert len(attempts) == 2 and 3 in slept and attempts[0]['parse_mode'] == 'HTML' and attempts[0]['disable_notification'] is True
with patch.object(notifications, 'telegram_request', side_effect=notifications.RateLimited(1)), patch('time.sleep'):
    try:
        notifications._telegram_send('1:x', 5, 'text', False)
    except RuntimeError:
        pass
    else:
        raise AssertionError('endless rate limit must give up')
print('NOTIFICATIONS OK: levels, ntfy headers, Telegram HTML escaping, 4096 limit, retry_after, channel isolation')

# --- 11. Selftest with a fake system -----------------------------------------------------------
NOW = 1_800_000_000
def fake_context(**overrides):
    import setup_config as _setup_config
    config = {'meta': {'format_version': _setup_config.FORMAT_VERSION}, 'domain': {'name': 'example.org'}, 'network': {'host_ip': '192.0.2.20'}, 'notifications': {'channel': 'ntfy'}, 'access': {'outside': 'tailscale'}}
    stacks = Path(tempfile.mkdtemp())
    (stacks / '_lab').mkdir()
    import backup_settings
    (stacks / '_lab/backup-result.json').write_text(json.dumps({'last_success': {'local': NOW - 86400}}))
    (stacks / '_lab/backup-settings.json').write_text(backup_settings.dump(backup_settings.new_settings(local={'path': '/x', 'mount': {}})))
    for slug in ('vaultwarden', 'mailpit'):  # pinned images, read from the registry (5a)
        (stacks / slug).mkdir()
        (stacks / slug / 'compose.yaml').write_text('services:\n  app:\n    image: ex/' + slug + ':1.0.0@sha256:' + 'a' * 64 + '\n')
    (stacks / '_lab/image_audit.json').write_text(json.dumps([dict(item, verified=True) for item in core_images.load()]))
    (stacks / 'ntfy').mkdir()
    (stacks / 'ntfy/.env').write_text('NTFY_PUBLISHER_TOKEN="tk_test"\n')
    (stacks / 'mailpit/.env').write_text('MP_WEBHOOK_URL="http://x"\n')
    tailscale = json.dumps({'BackendState': 'Running', 'Self': {'PrimaryRoutes': ['192.0.2.20/32'], 'KeyExpiry': None}})
    def run(args, timeout=20):
        if args[0] == 'tailscale':
            return 0, tailscale
        if args[0] == 'ip':
            return 0, '2: eth0    inet 192.0.2.20/24 scope global eth0\n'
        return 0, ''
    def http(url, timeout=10):
        if 'melsankel-selftest-unknown' in url:
            return 404, "DOESN'T EXIST HERE."
        return (200, '{"healthy": true}') if 'ntfy' in url else (200, 'ok')
    def plain(host, timeout=10):
        return (404, '') if host == '192.0.2.20' else (301, 'https://' + host + '/')
    values = dict(apps=[{'slug': 'vaultwarden', 'url': 'https://vault.example.org', 'always': True},
                        {'slug': 'mailpit', 'url': 'https://mail.example.org', 'always': True}],
                  dns=lambda server, name, timeout=3.0: ['192.0.2.20'], http=http, plain=plain,
                  certificate=lambda host, name, timeout=10: 60.0, run=run, clock=lambda: NOW,
                  notify=lambda level, title, body, only: {only: 'SENT'}, token_valid=lambda: True,
                  wud_triggers=lambda: wud_api.expected_triggers('ntfy'))
    values.update(overrides)
    return selftest.Context(config, stacks, **values)

results = selftest.run_checks(fake_context())
by_name = {(item.area, item.name): item for item in results}
assert all(item.status in (selftest.PASS, selftest.SKIPPED) for item in results), selftest.render_plain(results)
assert by_name[('Notifications', 'test message')].status == selftest.SKIPPED
assert by_name[('WUD', 'login and triggers')].status == selftest.PASS
partial = selftest.run_checks(fake_context(wud_triggers=lambda: ['dockercompose.mel', 'ntfy.mel']))
detail = [item.detail for item in partial if item.area == 'WUD'][0]
assert 'ntfy.melfail' in detail and 'dockercompose.mel' not in detail, detail
def wud_refused():
    raise wud_api.WudError("What's Up Docker did not accept the login saved in wud/.env.")
refused = selftest.run_checks(fake_context(wud_triggers=wud_refused))
assert [item.status for item in refused if item.area == 'WUD'] == [selftest.FAIL]
results = selftest.run_checks(fake_context(), notify=True)
assert any(item.area == 'Notifications' and item.status == selftest.PASS for item in results)
levels = []
selftest.run_checks(fake_context(notify=lambda level, title, body, only: levels.append(level) or {only: 'SENT'}), notify=True)
assert levels == list(selftest.TEST_LEVELS) == ['info', 'recovery', 'warning', 'critical'], levels  # one of each level, quietest first
bad = selftest.run_checks(fake_context(
    dns=lambda server, name, timeout=3.0: ['192.0.2.99'],
    certificate=lambda host, name, timeout=10: 5.0,
    clock=lambda: NOW + 20 * 86400,
    http=lambda url, timeout=10: (500, '')))
failed = {(item.area) for item in bad if item.status == selftest.FAIL}
assert {'DNS', 'Certificate', 'HTTPS', 'Backup', 'ntfy'} <= failed, failed
crash = selftest.run_checks(fake_context(dns=lambda *a, **k: (_ for _ in ()).throw(KeyError('x'))))
assert any(item.area == 'DNS' and item.status == selftest.FAIL for item in crash)
route = selftest.run_checks(fake_context(run=lambda args, timeout=20: (0, json.dumps(
    {'BackendState': 'Running', 'Self': {'PrimaryRoutes': [], 'KeyExpiry': '2027-01-01T00:00:00Z'}}))))
assert {item.name for item in route if item.area == 'Tailscale' and item.status == selftest.FAIL} == {'route', 'key expiry'}
plain = selftest.render_plain(results)
assert '\x1b' not in plain and 'OK ' in plain and 'PASS' not in plain
assert by_name[('Configuration', 'format')].status == selftest.PASS and by_name[('Network', 'server address')].status == selftest.PASS
# No backups on purpose (10.2): SKIPPED with the reason, never FAIL; a missing record of a chosen destination fails.
import backup_settings
none = fake_context()
(none.stacks / '_lab/backup-settings.json').write_text(backup_settings.dump(backup_settings.new_settings()))
skipped = [item for item in selftest.run_checks(none) if item.area == 'Backup']
assert [item.status for item in skipped if item.name == 'destinations'] == [selftest.SKIPPED], skipped
assert not any(item.status == selftest.FAIL for item in skipped), skipped
unseen = fake_context()
(unseen.stacks / '_lab/backup-result.json').write_text('{}')
assert any(item.area == 'Backup' and item.status == selftest.FAIL for item in selftest.run_checks(unseen))
print('SELFTEST OK: DNS, certificate, HTTPS, ntfy, backup, Tailscale and notifications on a fake system')

# --- 12. Report: no ANSI, no known secret ---------------------------------------------------------
with tempfile.TemporaryDirectory() as temp:
    clone = Path(temp)
    key = 'AGE-SECRET-KEY-1' + 'ZYXWVUTSRQPNMLKJHGFEDCBA' * 3
    with contextlib.redirect_stdout(io.StringIO()):
        steps.execute(clone, 'backup', 'Show things', ['bash', '-c', f'echo {key}; echo \x1b[32mgreen\x1b[0m; echo '
                                                       'Authorization: Bearer abcdef0123456789abcdef; '
                                                       'echo https://login.tailscale.com/a/1234567890abcdef'])
    text = report.build(clone)
    assert '\x1b' not in text, 'the report must not contain colour codes'
    for fragment in ('ZYXWVUTSRQPNMLKJHGFEDCBA', 'abcdef0123456789abcdef', '1234567890abcdef'):
        assert fragment not in text, fragment
    assert '<redacted>' in text and report.FOOTER in text and 'Show things' in text
    path = report.write(clone, text)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600 and path.name.startswith('melsankel-report-')
    assert path in events.local_artifacts(clone)
    with contextlib.redirect_stdout(io.StringIO()):
        steps.execute(clone, 'dns', 'Show identifiers', ['bash', '-c', 'echo vault.example.org 192.0.2.20 me@example.org'])
    with patch.object(report, '_config', return_value=({'domain': {'name': 'example.org', 'email': 'me@example.org'},
                                                       'network': {'host_ip': '192.0.2.20'}}, None)):
        redacted = report.build(clone, identifiers=True)
    assert report.FOOTER_IDENTIFIERS in redacted and 'ZYXWVUTSRQPNMLKJHGFEDCBA' not in redacted
    for identifier in ('example.org', 'me@example.org', '192.0.2.20'):
        assert identifier not in redacted, identifier
    plain = report.build(clone)
    assert report.FOOTER in plain
print('REPORT OK: no colour codes, secrets always redacted, 0600 file, identifier redaction on request')

# --- 13. Help layout: a table wherever it fits, stacked only for a section that cannot fit ----
for columns in ('60', '80', '120'):
    code = "import sys;sys.argv=['mlsk'];from cli.main import help_all;help_all()"
    out = lines_of(run_python(code, env={'COLUMNS': columns, 'PYTHONPATH': str(ROOT / 'src')}))
    assert all(tf.display_width(line) <= int(columns) for line in out), (columns, [l for l in out if tf.display_width(l) > int(columns)])
    row = next(line for line in out if line.strip().startswith('mlsk doctor'))
    assert 'Find out why' in row, (columns, row)  # table at every width
    assert row.index('Find') <= 50, (columns, row)
    if columns == '60':
        # BACKUP AND MAINTENANCE has long commands: its descriptions go under the command.
        stacked = next(i for i, line in enumerate(out) if line.strip() == 'mlsk clean --dry-run')
        assert out[stacked + 1].startswith('      ') and 'Preview' in out[stacked + 1], out[stacked:stacked + 2]
print('HELP LAYOUT OK: table at 60/80/120 columns, long-command sections stacked only when needed')

# --- 13b. Typed input ends a line, so the next heading keeps its blank line ---------------------
with tempfile.TemporaryDirectory() as state_dir:
    env_state = {'MLSK_OUT_STATE': str(Path(state_dir) / 'state'), 'PYTHONPATH': str(ROOT / 'src')}
    code = ("import sys, terminal_format as t, interaction as i;"
            ""
            "t.blank_line();i.choice([1, 2]);t.heading('NEXT PART')")
    result = subprocess.run([sys.executable, '-c', code], input='1\n', text=True, capture_output=True,
                            env={**os.environ, **env_state})
    assert result.returncode == 0, result.stderr
    # Piped input has no echoed Enter, so the heading's own blank line is what ends the prompt
    # line here; before the fix the heading printed nothing before itself after a prompt.
    assert 'Choice: \nNEXT PART' in result.stdout, repr(result.stdout)
print('INPUT BLANK OK: heading after a typed answer keeps its blank line')

# --- 14. Prompt labels with leading spaces do not leave gaps ------------------------------------
with contextlib.redirect_stdout(io.StringIO()) as shown, patch('builtins.input', side_effect=['', 'ok']):
    interaction.ask('  DuckDNS domain')
assert 'DuckDNS domain: a value is required.' in shown.getvalue() and '  DuckDNS domain' not in shown.getvalue(), shown.getvalue()
seen = []
with contextlib.redirect_stdout(io.StringIO()), patch('builtins.input', side_effect=lambda p: seen.append(p) or 'x'):
    interaction.ask('  DuckDNS domain')
assert seen == ['  DuckDNS domain: '], seen
print('PROMPT LABELS OK: no extra spaces before the question')

# --- 15. A coloured line keeps its indentation when it wraps (found in the uninstall preview) ------
import terminal_format  # noqa: E402
plain = '  Pi-hole is stopped. If your router hands out this device as DNS server, the network has no DNS.'
coloured = '\x1b[33m' + plain + '\x1b[0m'
for columns in (40, 60, 80):
    lines = terminal_format.wrap_text(coloured, width=columns).split('\n')
    without = [terminal_format._ANSI.sub('', line) for line in lines]
    assert len(lines) > 1 and without == terminal_format.wrap_text(plain, width=columns).split('\n'), without
    assert all(line.startswith('  ') for line in without), without
# A list of names breaks between the names (`What's` and `Up Docker` stood on two lines).
text = run_python("from terminal_format import columns, name_list; columns([('Services', name_list(['Nginx Proxy Manager', \"What's Up Docker\", 'Uptime Kuma']))])",
                  {'COLUMNS': '46'}).decode()
assert text == "  Services  Nginx Proxy Manager,\n            What's Up Docker, Uptime Kuma\n", text
# Another program wrote in between, so the blank line before the heading is not one too many.
text = run_python("from terminal_format import blank_line, heading, output, printed_elsewhere; output('a'); blank_line(); print('b', flush=True); printed_elsewhere(); heading('C')").decode()
assert 'b\n\nC\n' in text, text

print('COLOURED WRAP OK: the same lines as without colour')
