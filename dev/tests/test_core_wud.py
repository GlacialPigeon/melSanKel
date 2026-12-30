#!/usr/bin/env python3
"""5c: WUD as the updater (30.5, 44, 45): trigger, mounts, labels, notices per kind, `mlsk updates`, selftest."""
import io
import json
import shutil
import subprocess
import time
import sys
import tempfile
import urllib.error
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(Path(__file__).parent)]
import catalogue
from cli import base as cli_base
from cli import main as cli_main
from cli import services as cli_services
import notifications
import wud_api
from _sample_config import sample_config


def rendered(channel='ntfy'):
    config = sample_config()
    config['notifications'] = {'channel': channel}
    root = Path(tempfile.mkdtemp(prefix='melsankel-wud-'))
    catalogue.render(root, permissions=False, config=config)
    return root, config

# --- the generated WUD stack ------------------------------------------------------------------------------------
root, config = rendered()
stacks = config['paths']['stacks_dir']
wud = yaml.safe_load((root / 'wud/compose.yaml').read_text())['services']['app']
env = catalogue.read_env(root / 'wud/.env')
# WUD can write the Compose files of the stacks: one read-write mount under the same path (the Docker socket stays read only)
assert stacks + ':' + stacks in wud['volumes'], wud['volumes']
assert '/var/run/docker.sock:/var/run/docker.sock:ro' in wud['volumes']
# Update trigger (44.3): by hand only, rollback on, WUD may update itself, a pinned digest is never dropped
expected = {'AUTO': 'false', 'ROLLBACK': 'true', 'SELFUPDATE': 'true', 'SELFUPDATETIMEOUT': '180000', 'STRICT_DIGEST': 'true', 'PRUNE': 'true'}
for key, value in expected.items():
    assert env['WUD_TRIGGER_DOCKERCOMPOSE_MEL_' + key] == value, key
    assert wud['environment']['WUD_TRIGGER_DOCKERCOMPOSE_MEL_' + key] == '${WUD_TRIGGER_DOCKERCOMPOSE_MEL_' + key + '}'
assert not any(k.startswith('WUD_TRIGGER_DOCKERCOMPOSE_MEL_') and k.endswith('_AUTO') and v != 'false' for k, v in env.items())
# W1: the login of the web interface; the session secret is long and random (and not shared by two installations)
assert env['WUD_AUTH_ADMIN_USER'] == 'mlsk-admin' and len(env['WUD_AUTH_ADMIN_PASSWORD']) == 24
assert len(env['WUD_AUTH_SESSION_SECRET']) >= 32
assert env['WUD_AUTH_SESSION_SECRET'] != catalogue.read_env(rendered()[0] / 'wud/.env')['WUD_AUTH_SESSION_SECRET']
assert ':' not in env['WUD_AUTH_ADMIN_PASSWORD'] and ':' not in env['WUD_AUTH_ADMIN_USER']  # HTTP Basic cannot carry a colon
# W2: a weekly check, nothing updated by the check
assert env['WUD_WATCHER_LOCAL_CRON'] == '0 9 * * 1'
# 44.3: WUD stays on its own major version; Compose turns $$ into $ so WUD sees the regular expression
assert wud['labels']['wud.tag.include'] == r'^9\.\d+\.\d+$$'
# 45.2: every core service has a display name and a fixed release notes page
for slug in catalogue.core_slugs():
    service = yaml.safe_load((root / slug / 'compose.yaml').read_text())['services']['app']
    assert service['labels']['wud.display.name'] and service['labels']['wud.link.changelog'].startswith('https://github.com/'), slug
    assert '$' not in service['labels']['wud.link.changelog']
    assert service['labels']['wud.watch'] == 'true' and service['labels']['wud.watch.digest'] == 'true'
# Before an update Vaultwarden copies its own database; when that fails WUD does not start the update, but an old copy that stays is no reason.
vault = yaml.safe_load((root / 'vaultwarden/compose.yaml').read_text())['services']['app']['labels']
assert (vault['wud.hook.1.phase'], vault['wud.hook.1.type']) == ('pre', 'exec') and '$' not in vault['wud.hook.1.command']
assert catalogue.read_env(root / 'vaultwarden/.env')['TRASH_AUTO_DELETE_DAYS'] == '30'
import os
with tempfile.TemporaryDirectory() as temp:
    data, program = Path(temp) / 'data', Path(temp) / 'vaultwarden'
    data.mkdir()
    for name, days in (('db_old.sqlite3', 40), ('db_new.sqlite3', 2), ('db.sqlite3', 90)):
        (data / name).touch();os.utime(data / name, (time.time() - days * 86400,) * 2)
    command = vault['wud.hook.1.command'].replace('/vaultwarden ', str(program) + ' ').replace('/data', str(data))
    for ends, left in ((1, 3), (0, 2)):
        program.write_text(f'#!/bin/sh\nexit {ends}\n');program.chmod(0o755)
        assert subprocess.run(['sh', '-c', command]).returncode == ends
        assert len(list(data.iterdir())) == left, list(data.iterdir())
    assert sorted(p.name for p in data.iterdir()) == ['db.sqlite3', 'db_new.sqlite3'], 'the database itself is never touched'
assert set(catalogue.CHANGELOGS) == set(catalogue.ALWAYS), set(catalogue.ALWAYS) ^ set(catalogue.CHANGELOGS)

# --- the notices ---------------------------------------------------------------------------------------------------
def configured(channel, saved=None, mode='verified'):
    folder = Path(tempfile.mkdtemp(prefix='melsankel-wud-notices-'))
    (folder / 'wud').mkdir();(folder / 'ntfy').mkdir();(folder / '_lab').mkdir()
    (folder / 'ntfy/.env').write_text('NTFY_PUBLISHER_USER="publisher"\nNTFY_PUBLISHER_PASSWORD="hidden"\nNTFY_PUBLISHER_TOKEN="tk_abc123"\n')
    if saved:(folder / '_lab/telegram.json').write_text(json.dumps(saved))
    with patch.object(notifications, 'root', return_value=folder), patch.object(notifications, 'channel', return_value=channel), \
         patch.object(notifications, 'load', return_value={'domain': {'name': 'test.duckdns.org'}, 'images': {'mode': mode}}):
        notifications.configure_wud()
    return folder / 'wud/notifications.env'

path = configured('ntfy')
text = path.read_text(encoding='utf-8')
values = catalogue.read_env(path)
assert 'hidden' not in text and 'WUD_TRIGGER_TELEGRAM' not in text and (path.stat().st_mode & 0o777) == 0o600
assert all(line.count("'") == 2 for line in text.splitlines()), 'single quotes only, so that Compose changes nothing'
assert '$$' not in text and '${container.displayName}' in text
P = 'WUD_TRIGGER_NTFY_'
for name in ('MEL', 'MELFAIL'):
    assert values[P + name + '_URL'] == 'http://ntfy' and values[P + name + '_AUTH_TOKEN'] == 'tk_abc123', name
    assert values[P + name + '_MODE'] == 'simple' and P + name + '_AUTH_USER' not in values
# WUD sends a rollback notice from every notifier trigger whatever its EVENTS are (9.7.0): few triggers, few copies
assert sorted(k.split('_')[3] for k in values if k.endswith('_MODE')) == ['MEL', 'MELFAIL']
assert not any(k.startswith(P + 'MELMAJOR_') or k.startswith(P + 'MELOK_') for k in values)
# threshold (45.2): every semantic update in one notice (a major one with a louder text), digests never alone, failures to lab-alerts
assert values[P + 'MEL_THRESHOLD'] == 'all' and values[P + 'MEL_ONDIGEST'] == 'false' and values[P + 'MEL_PRIORITY'] == '2'
assert values[P + 'MEL_TOPIC'] == 'lab-info' and values[P + 'MEL_EVENTS'] == 'available,success'
assert values[P + 'MELFAIL_TOPIC'] == 'lab-alerts' and values[P + 'MELFAIL_PRIORITY'] == '4' and values[P + 'MELFAIL_TAGS'] == 'warning'
assert values[P + 'MELFAIL_EVENTS'] == 'failure,rollback'
assert values[P + 'MEL_CLICK'] == 'https://wud.test.duckdns.org'
# the same notices go to Telegram; a channel that is not selected leaves nothing behind
telegram = configured('telegram', {'token': '123:abc', 'chat_id': 42})
tvalues = catalogue.read_env(telegram)
assert tvalues['WUD_TRIGGER_TELEGRAM_MEL_BOTTOKEN'] == '123:abc' and tvalues['WUD_TRIGGER_TELEGRAM_MEL_CHATID'] == '42'
# Telegram is one chat: ONE trigger takes every event, so that a rollback is sent once
assert tvalues['WUD_TRIGGER_TELEGRAM_MEL_EVENTS'] == 'available,success,failure,rollback'
assert sorted({k.split('_')[3] for k in tvalues if k.startswith('WUD_TRIGGER_TELEGRAM_')}) == ['MEL']
assert not any(k.startswith('WUD_TRIGGER_NTFY_') for k in tvalues)
both = catalogue.read_env(configured('both', {'token': '123:abc', 'chat_id': 42}))
assert any(k.startswith('WUD_TRIGGER_NTFY_') for k in both) and any(k.startswith('WUD_TRIGGER_TELEGRAM_') for k in both)
for found in (values, tvalues, both):
    assert not any(k.endswith('_AUTH_PASSWORD') for k in found)
try:
    configured('telegram')
except RuntimeError as error:
    assert 'mlsk telegram setup' in str(error)
else:
    raise AssertionError('Telegram without a saved bot must be refused')
# triggers of an earlier version of the file would send a notice twice: they are removed
old_folder = Path(tempfile.mkdtemp(prefix='melsankel-wud-old-'))
(old_folder / 'wud').mkdir();(old_folder / 'ntfy').mkdir()
(old_folder / 'ntfy/.env').write_text('NTFY_PUBLISHER_TOKEN="tk_abc123"\n')
(old_folder / 'wud/notifications.env').write_text("WUD_TRIGGER_NTFY_MELMAJOR_URL='http://ntfy'\nWUD_TRIGGER_NTFY_MELOK_URL='http://ntfy'\n")
with patch.object(notifications, 'root', return_value=old_folder), patch.object(notifications, 'channel', return_value='ntfy'), \
     patch.object(notifications, 'load', return_value={'domain': {'name': 'test.duckdns.org'}}):
    notifications.configure_wud()
    cleaned = catalogue.read_env(old_folder / 'wud/notifications.env')
assert not any('MELMAJOR' in k or 'MELOK' in k for k in cleaned) and 'WUD_TRIGGER_NTFY_MEL_URL' in cleaned
# Telegram that is connected later is named in the text; a text of the owner's own stays
later = path.parent.parent
(later / '_lab/telegram.json').write_text(json.dumps({'token': '123:abc', 'chat_id': 42}))
for own in (None, 'my own text'):
    if own:
        path.write_text(path.read_text().replace(f"MEL_SIMPLEBODY='{catalogue.read_env(path)[P + 'MEL_SIMPLEBODY']}'", f"MEL_SIMPLEBODY='{own}'"))
    with patch.object(notifications, 'root', return_value=later), patch.object(notifications, 'channel', return_value='both'), \
         patch.object(notifications, 'load', return_value={'domain': {'name': 'test.duckdns.org'}}):
        notifications.configure_wud()
    assert catalogue.read_env(path)[P + 'MEL_SIMPLEBODY'] == (own or both[P + 'MEL_SIMPLEBODY'])
# hand-made changes stay, nothing is rewritten when nothing changed
folder = Path(tempfile.mkdtemp(prefix='melsankel-wud-keep-'))
(folder / 'wud').mkdir();(folder / 'ntfy').mkdir()
(folder / 'ntfy/.env').write_text('NTFY_PUBLISHER_TOKEN="tk_abc123"\n')
(folder / 'wud/notifications.env').write_text("WUD_LOG_LEVEL='debug'\nWUD_TRIGGER_NTFY_MEL_THRESHOLD='patch'\n")
with patch.object(notifications, 'root', return_value=folder), patch.object(notifications, 'channel', return_value='ntfy'), \
     patch.object(notifications, 'load', return_value={'domain': {'name': 'test.duckdns.org'}}):
    notifications.configure_wud()
    kept = catalogue.read_env(folder / 'wud/notifications.env')
    assert kept['WUD_LOG_LEVEL'] == 'debug' and kept['WUD_TRIGGER_NTFY_MEL_THRESHOLD'] == 'patch'
    inode = (folder / 'wud/notifications.env').stat().st_ino
    notifications.configure_wud()
    assert (folder / 'wud/notifications.env').stat().st_ino == inode

# --- the texts, filled in the way WUD fills them: as JavaScript template literals ------------------------------------
node = shutil.which('node')
if node:
    templates = {k: v for k, v in values.items() if k.rsplit('_', 1)[-1] in ('SIMPLETITLE', 'SIMPLEBODY', 'SUCCESSTITLE', 'SUCCESSBODY', 'FAILURETITLE', 'FAILUREBODY', 'ROLLBACKTITLE', 'ROLLBACKBODY')}
    assert len(templates) == 10, sorted(templates)  # MEL: 6 (available, updated, rolled back), MELFAIL: 4
    script = r'''
const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const out = {};
for (const [key, template] of Object.entries(input.templates)) {
  for (const sample of input.samples) {
    const fn = new Function('container', 'error', 'status', 'name', 'oldImageRef', 'reason', 'error_step', 'error_message', 'return `' + template + '`');
    out[key + '|' + sample.label] = fn(sample.container, 'pull failed', sample.status, 'mlsk-wud', 'wud:9.6.0', 'unhealthy', 'start', 'exit 1');
  }
}
console.log(JSON.stringify(out));
'''
    base = {'displayName': 'Vaultwarden', 'name': 'mlsk-vaultwarden', 'changelogUrl': 'https://github.com/dani-garcia/vaultwarden/releases'}
    samples = [
        {'label': 'minor', 'status': 'ok', 'container': dict(base, updateKind={'kind': 'tag', 'localValue': '1.32.1', 'remoteValue': '1.33.0', 'semverDiff': 'minor'})},
        {'label': 'major', 'status': 'ok', 'container': dict(base, updateKind={'kind': 'tag', 'localValue': '1.33.0', 'remoteValue': '2.0.0', 'semverDiff': 'major'})},
        {'label': 'nolink', 'status': 'failed', 'container': {'displayName': 'ntfy', 'name': 'mlsk-ntfy', 'updateKind': {'kind': 'tag', 'localValue': 'v2.14.0', 'remoteValue': 'v3.0.0'}}},
    ]
    result = subprocess.run([node, '-e', script], input=json.dumps({'templates': templates, 'samples': samples}), capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    out = json.loads(result.stdout)
    assert out[P + 'MEL_SIMPLETITLE|minor'] == 'Update available: Vaultwarden'
    # one thing per line; with ntfy only there is no bot
    assert out[P + 'MEL_SIMPLEBODY|minor'] == '1.32.1 → 1.33.0 (minor)\nUpdate it in the browser: https://wud.test.duckdns.org'
    assert out[P + 'MEL_SIMPLEBODY|nolink'].startswith('v2.14.0 → v3.0.0 (tag)\n')  # a change of unknown size is named by its kind
    assert out[P + 'MEL_SIMPLETITLE|major'] == 'Major update available: Vaultwarden'
    assert out[P + 'MEL_SIMPLEBODY|major'] == '1.33.0 → 2.0.0 (major)\nIt can need something done by hand. Read first: https://github.com/dani-garcia/vaultwarden/releases\nUpdate it in the browser: https://wud.test.duckdns.org'
    with_bot = {'NTFY': both[P + 'MEL_SIMPLEBODY'], 'TELEGRAM': both['WUD_TRIGGER_TELEGRAM_MEL_SIMPLEBODY']}
    assert with_bot['NTFY'] == with_bot['TELEGRAM'] == tvalues['WUD_TRIGGER_TELEGRAM_MEL_SIMPLEBODY']
    result = subprocess.run([node, '-e', script], input=json.dumps({'templates': with_bot, 'samples': samples}), capture_output=True, text=True, timeout=60)
    assert json.loads(result.stdout)['NTFY|minor'] == '1.32.1 → 1.33.0 (minor)\nUpdate it in Telegram: /update\nOr in the browser: https://wud.test.duckdns.org', result
    assert out[P + 'MEL_SUCCESSTITLE|minor'] == 'Updated: Vaultwarden'
    assert out[P + 'MELFAIL_FAILURETITLE|minor'] == 'Update failed: Vaultwarden' and out[P + 'MELFAIL_FAILUREBODY|minor'] == 'pull failed'
    for owner in ('MEL', 'MELFAIL'):  # the copy on lab-info says the same as the notice on lab-alerts
        assert out[P + owner + '_ROLLBACKTITLE|minor'] == 'Rolled back: mlsk-wud' and out[P + owner + '_ROLLBACKTITLE|nolink'] == 'Rollback failed: mlsk-wud'
        assert out[P + owner + '_ROLLBACKBODY|minor'] == 'Back on wud:9.6.0. Reason: unhealthy.'
        assert out[P + owner + '_ROLLBACKBODY|nolink'] == 'The rollback failed at step start: exit 1'
    # The newest versions: the tag stays `latest`, so every update is a changed digest. It is announced, with what the images say.
    newest = catalogue.read_env(configured('both', {'token': '123:abc', 'chat_id': 42}, mode='latest'))
    for prefix in (P, 'WUD_TRIGGER_TELEGRAM_'):
        assert newest[prefix + 'MEL_ONDIGEST'] == 'true' and 'MELFAIL_ONDIGEST' not in newest
    def image(label, old, new, diff=None, kind='digest'):
        return {'label': label, 'status': 'ok', 'container': dict(base, image={'version': old}, result={'version': new}, updateKind={
            'kind': kind, 'localValue': 'sha256:aaa', 'remoteValue': 'sha256:bbb', 'semverDiff': diff})}
    latest = [image('minor', '1.35.2', '1.36.0', 'minor'), image('major', '1.36.0', '2.0.0', 'major'), image('built', '1.35.2', '1.35.2', 'rebuild'),
              image('odd', '2026.11', 'nightly', 'unknown'), image('none', None, None, 'unknown'), {'label': 'bare', 'status': 'ok', 'container': dict(
                  base, updateKind={'kind': 'digest', 'localValue': 'a', 'remoteValue': 'b'})}, dict(samples[0], label='tagged')]
    result = subprocess.run([node, '-e', script], input=json.dumps({'templates': {'T': newest[P + 'MEL_SIMPLEBODY']}, 'samples': latest}), capture_output=True, text=True, timeout=60)
    lines = {key[2:]: value.split('\n') for key, value in json.loads(result.stdout).items()}
    assert {key: value[0] for key, value in lines.items()} == {
        'minor': '1.35.2 → 1.36.0 (minor)', 'major': '1.36.0 → 2.0.0 (major)', 'built': '1.35.2, rebuilt', 'odd': '2026.11 → nightly',
        'none': 'A new build, without a version number', 'bare': 'A new build, without a version number', 'tagged': '1.32.1 → 1.33.0 (minor)'}, lines
    assert lines['major'][1].startswith('It can need something done by hand. Read first: ') and lines['built'][1:] == [
        'Update it in Telegram: /update', 'Or in the browser: https://wud.test.duckdns.org'], lines
    # Telegram: the one trigger has all four kinds of text
    ttemplates = {k: v for k, v in tvalues.items() if k.rsplit('_', 1)[-1] in ('SIMPLETITLE', 'SIMPLEBODY', 'SUCCESSTITLE', 'SUCCESSBODY', 'FAILURETITLE', 'FAILUREBODY', 'ROLLBACKTITLE', 'ROLLBACKBODY')}
    assert len(ttemplates) == 8, sorted(ttemplates)
else:
    print('NOTE: node is missing; the JavaScript text checks are skipped.')

# --- the list of updates (45.2) --------------------------------------------------------------------------------------
def item(name, kind, local='', remote='', diff=None, available=True, error=None, tag='1.0.0'):
    return {'name': 'mlsk-' + name, 'displayName': name.title(), 'updateAvailable': available, 'error': error,
            'image': {'tag': {'value': tag}}, 'updateKind': {'kind': kind, 'localValue': local, 'remoteValue': remote, 'semverDiff': diff},
            'changelogUrl': 'https://example.org/' + name}
sample = [item('vaultwarden', 'tag', '1.32.1', '1.33.0', 'minor'), item('pihole', 'tag', '2025.10.1', '2026.1.0', 'major'),
          item('ntfy', 'digest', 'abc', 'def', None, tag='v2.14.0'), item('mailpit', 'tag', 'v1.20.0', 'v1.20.1', 'patch'),
          item('kuma', 'tag', 'a', 'b', 'unknown'), item('wud', 'tag', '9.7.0', '9.8.0', 'minor', available=False),
          item('autokuma', 'tag', '1', '2', 'major', error={'message': 'registry down'})]
listed = wud_api.rows(sample)
assert [r['app'] for r in listed] == ['Kuma', 'Mailpit', 'Ntfy', 'Pihole', 'Vaultwarden'], [r['app'] for r in listed]
kinds = {r['app']: r['kind'] for r in listed}
assert kinds == {'Kuma': 'tag', 'Mailpit': 'patch', 'Ntfy': 'digest', 'Pihole': 'major', 'Vaultwarden': 'minor'}, kinds
digest = [r for r in listed if r['app'] == 'Ntfy'][0]
assert digest['current'] == 'v2.14.0' and digest['new'] == 'rebuilt' and wud_api.change(digest) == 'v2.14.0, rebuilt'
assert wud_api.change([r for r in listed if r['app'] == 'Vaultwarden'][0]) == '1.32.1 → 1.33.0 (minor)'
def newest_image(old, new, diff=None, tag='latest'):
    found = dict(item('x', 'digest', 'sha256:a', 'sha256:b', diff, tag=tag), result={'version': new} if new else {})
    found['image']['version'] = old
    return wud_api.rows([found])[0]
for (old, new, diff), kind, said in ((('1.35.2', '1.36.0', 'minor'), 'minor', '1.35.2 → 1.36.0 (minor)'), (('1.35.2', '1.35.2', 'rebuild'), 'digest', '1.35.2, rebuilt'),
                                     (('2026.11', 'nightly', 'unknown'), 'digest', '2026.11 → nightly'), ((None, None, None), 'digest', 'a new build, without a version number'),
                                     (('1.35.2', None, None), 'digest', 'a new build, without a version number')):
    row = newest_image(old, new, diff)
    assert row['kind'] == kind and wud_api.change(row) == said, row
lines = wud_api.table(listed)
assert lines[0].split() == ['App', 'Current', 'New', 'Kind'] and len(lines) == 6 and any('2025.10.1' in l and 'major' in l for l in lines)
assert wud_api.table([]) == ['  No updates are waiting.']
assert wud_api.expected_triggers('ntfy') == ['dockercompose.mel', 'ntfy.mel', 'ntfy.melfail']
assert wud_api.expected_triggers('telegram') == ['dockercompose.mel', 'telegram.mel'] and len(wud_api.expected_triggers('both')) == 4

# the API call: HTTP Basic, no password in any message
class Answer(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *exc): return False
class Opener:
    def __init__(self, behaviour):
        self.behaviour, self.requests = behaviour, []
    def open(self, request, timeout=None):
        self.requests.append(request)
        if isinstance(self.behaviour, Exception):raise self.behaviour
        return Answer(json.dumps(self.behaviour).encode())
opener = Opener(sample)
assert len(wud_api.fetch('172.18.0.9:3000', 'operator', 'pw1234', opener)) == 7
request = opener.requests[0]
import base64
assert request.full_url == 'http://172.18.0.9:3000/api/containers' and request.get_header('Authorization') == 'Basic ' + base64.b64encode(b'operator:pw1234').decode()
wud_api.fetch('172.18.0.9:3000', 'operator', 'pw1234', Opener([]), path='triggers')
for problem, expected_text in ((urllib.error.HTTPError('u', 401, 'x', {}, None), 'did not accept the login'), (urllib.error.HTTPError('u', 500, 'x', {}, None), 'HTTP 500'),
                               (urllib.error.URLError('refused'), 'could not be read'), ({'not': 'a list'}, 'unexpected answer')):
    try:
        wud_api.fetch('172.18.0.9:3000', 'operator', 'pw1234', Opener(problem))
    except wud_api.WudError as error:
        assert expected_text in str(error) and 'pw1234' not in str(error), str(error)
    else:
        raise AssertionError('No error for ' + expected_text)

# `mlsk updates`
def run_updates(address, answer):
    out = io.StringIO()
    with patch.object(cli_base, 'ROOT', root), patch.object(notifications, 'container_address', return_value=address), \
         patch.object(wud_api, 'fetch', side_effect=answer if isinstance(answer, Exception) else None, return_value=answer if not isinstance(answer, Exception) else None) as fetched, \
         redirect_stdout(out):
        try:
            cli_services.updates();code = 0
        except SystemExit as stop:
            code = stop.code
    return code, out.getvalue(), fetched
code, shown, fetched = run_updates('172.18.0.9:3000', sample)
assert code == 0 and 'Pihole' in shown and 'A major update may need migration' in shown and 'Start an update with the button RUN' in shown
assert fetched.call_args.args[:3] == ('172.18.0.9:3000', 'mlsk-admin', env['WUD_AUTH_ADMIN_PASSWORD']) and env['WUD_AUTH_ADMIN_PASSWORD'] not in shown
code, shown, _ = run_updates('172.18.0.9:3000', [item('vaultwarden', 'tag', '1.32.1', '1.33.0', 'minor')])
assert code == 0 and 'major update' not in shown
code, shown, _ = run_updates('172.18.0.9:3000', [])
assert code == 0 and 'No updates are waiting.' in shown and 'RUN' not in shown
code, shown, _ = run_updates(None, [])
assert code == 1 and 'mlsk start wud' in shown
code, shown, _ = run_updates('172.18.0.9:3000', wud_api.WudError('What\'s Up Docker did not accept the login saved in wud/.env.'))
assert code == 1 and 'did not accept' in shown and env['WUD_AUTH_ADMIN_PASSWORD'] not in shown
help_text = io.StringIO()
with redirect_stdout(help_text):
    cli_main.help_all()
assert 'mlsk updates' in help_text.getvalue()
print('WUD TEST OK: update trigger, mounts, labels, notices by kind (checked as JavaScript), list of updates and login check')
