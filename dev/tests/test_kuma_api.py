#!/usr/bin/env python3
"""5b: the Uptime Kuma operations, run through the real Node script against a fake Socket.IO server."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src')]
import kuma_api

# --- answers of the script are parsed strictly ----------------------------------------------------------
assert kuma_api.call(lambda s, p: (0, '{"ok": true, "result": {"need_setup": true}}\n', ''), 'need-setup') == {'need_setup': True}
for out, err, wanted in (('', 'boom', 'no answer'), ('{not json', '', 'unreadable answer'),
                         ('{"ok": false, "step": "login", "message": "Incorrect username or password."}', '', 'login: Incorrect')):
    try:
        kuma_api.call(lambda s, p: (1, out, err), 'login', username='u', password='p')
    except kuma_api.KumaError as error:
        assert wanted in str(error), str(error)
        assert 'p' != str(error) and '"password"' not in str(error)
    else:
        raise AssertionError('A failed answer must raise.')
assert kuma_api.login_valid(lambda s, p: (1, '', ''), 'u', 'p') is False and kuma_api.login_valid(None, '', 'p') is False
assert kuma_api.settings('Europe/Ljubljana') == {'keepDataPeriodDays': 30, 'serverTimezone': 'Europe/Ljubljana'}
assert kuma_api.ntfy_notification('tk_x')['ntfyserverurl'] == 'http://ntfy' and kuma_api.ntfy_notification('tk_x')['ntfytopic'] == 'lab-alerts'
assert kuma_api.telegram_notification('1:a', 42)['telegramChatID'] == '42'

# --- the real script, with a fake `socket.io-client` ---------------------------------------------------
FAKE = r'''
const fs = require('fs');
const statePath = process.env.FAKE_KUMA_STATE;
exports.io = function () {
  const state = JSON.parse(fs.readFileSync(statePath, 'utf8'));
  const save = () => fs.writeFileSync(statePath, JSON.stringify(state));
  const handlers = {};
  let authed = false;
  let drops = state.drop_logins || 0, unheard = state.unheard || 0;
  const fire = (name, ...args) => (handlers[name] || []).slice().forEach(f => f(...args));
  const socket = {
    on(name, f) { (handlers[name] = handlers[name] || []).push(f); },
    off(name, f) { handlers[name] = (handlers[name] || []).filter(x => x !== f); },
    once(name, f) { const wrapped = (...a) => { socket.off(name, wrapped); f(...a); }; socket.on(name, wrapped); },
    disconnect() {},
    connect() { setTimeout(() => { fire('connect'); if (!state.quiet) fire(state.account === null ? 'setup' : 'loginRequired'); }, 5); },
    timeout() {
      return { emit(event, ...args) {
        const callback = args.pop();
        setTimeout(() => {
          if (state.silent === event) return setTimeout(() => callback(new Error('operation has timed out')), 20);  // as socket.io does after timeout(ms)
          if (event === 'needSetup') {
            if (unheard > 0) { unheard -= 1; return setTimeout(() => callback(new Error('operation has timed out')), 20); }
            return callback(null, state.account === null);
          }
          if (event === 'setup') {
            if (state.account !== null) return callback(null, { ok: false, msg: 'Uptime Kuma has been initialized.' });
            state.account = { username: args[0], password: args[1] }; save(); return callback(null, { ok: true });
          }
          if (event === 'login') {
            if (drops > 0) { drops -= 1; return setTimeout(() => callback(new Error('operation has timed out')), 20); }
            const ok = state.account && args[0].username === state.account.username && args[0].password === state.account.password;
            if (!ok) return callback(null, { ok: false, msg: 'Incorrect username or password.' });
            authed = true; callback(null, { ok: true, token: 'jwt' });
            return setTimeout(() => { fire('notificationList', state.notifications); fire('monitorList', state.monitors); }, 5);
          }
          if (!authed) return callback(null, { ok: false, msg: 'You are not logged in.' });
          if (event === 'getSettings') return callback(null, { ok: true, data: state.settings });
          if (event === 'setSettings') { state.settings = args[0]; save(); return callback(null, { ok: true }); }
          if (event === 'addNotification') {
            if (!args[0].type) return callback(null, { ok: false, msg: 'Notification type is missing.' });
            if (args[1]) {
              const found = state.notifications.find(n => n.id === args[1]);
              if (!found) return callback(null, { ok: false, msg: 'Notification not found.' });
              found.config = JSON.stringify(args[0]); save(); return callback(null, { ok: true, id: found.id });
            }
            state.notifications.push({ id: state.notifications.length + 1, name: args[0].name, config: JSON.stringify(args[0]) });
            save(); return callback(null, { ok: true, id: state.notifications.length });
          }
          if (event === 'addMaintenance') {
            const id = (state.nextId = (state.nextId || 0) + 1);
            state.maintenances[id] = Object.assign({ id: id }, args[0]); save();
            return callback(null, { ok: true, maintenanceID: id });
          }
          if (event === 'addMonitorMaintenance') {
            if (!state.maintenances[args[0]]) return callback(null, { ok: false, msg: 'Maintenance not found' });
            state.maintenances[args[0]].monitors = args[1].map(item => item.id); save();
            return callback(null, { ok: true });
          }
          if (event === 'deleteMonitor') {
            if (typeof args[1] !== 'boolean') return callback(null, { ok: false, msg: 'deleteChildren is missing.' });
            if (!state.monitors[String(args[0])]) return callback(null, { ok: false, msg: 'Monitor not found.' });
            delete state.monitors[String(args[0])]; save(); return callback(null, { ok: true });
          }
          if (event === 'deleteMaintenance') { delete state.maintenances[args[0]]; save(); return callback(null, { ok: true }); }
          callback(null, { ok: false, msg: 'unknown event' });
        }, 3);
      } };
    },
    // Without a time limit, like the real getMaintenanceList: the list arrives as an event before the answer.
    emit(event, ...args) {
      const callback = args.pop();
      if (event === 'getMaintenanceList' && !state.no_maintenance_list) setTimeout(() => { fire('maintenanceList', state.maintenances); callback({ ok: true }); }, 3);
    },
  };
  // Like Kuma, and in the same turn as the connection: the first state is announced at once.
  setTimeout(() => { fire('connect'); if (!state.quiet) fire(state.account === null ? 'setup' : 'loginRequired'); }, 5);
  return socket;
};
'''

if not shutil.which('node'):
    print('KUMA API TEST SKIPPED: node is not installed')
    sys.exit(0)

with tempfile.TemporaryDirectory(prefix='melsankel-kuma-') as name:
    base = Path(name)
    module = base / 'node_modules/socket.io-client'
    module.mkdir(parents=True)
    (module / 'index.js').write_text(FAKE)
    state_path = base / 'state.json'
    env = {**os.environ, 'NODE_PATH': str(base / 'node_modules'), 'FAKE_KUMA_STATE': str(state_path)}

    def reset(**values):
        state_path.write_text(json.dumps({'account': None, 'settings': {'keepDataPeriodDays': 180, 'serverTimezone': 'UTC', 'other': 1},
                                          'notifications': [], 'monitors': {'1': {'id': 1, 'name': 'Vaultwarden'}, '2': {'id': 2, 'name': 'Full backup'}},
                                          'maintenances': {}, **values}))

    def state():
        return json.loads(state_path.read_text())

    def runner(script, payload):
        result = subprocess.run(['node', '-e', script], input=payload, capture_output=True, text=True, env=env, timeout=60)
        return result.returncode, result.stdout, result.stderr

    # Kuma takes the connection before it listens, so the first question can get lost (seen at an installation, P16)
    reset(unheard=2)
    assert kuma_api.need_setup(runner) is True
    kuma_api.create_account(runner, 'me', 'PW-secret')
    reset(unheard=9)
    try:
        kuma_api.need_setup(runner)
    except kuma_api.KumaError as error:
        assert 'No answer to needSetup' in str(error)
    else:
        raise AssertionError('A Kuma that never answers must be said.')
    reset()
    assert kuma_api.need_setup(runner) is True
    # logging in before an account exists says so
    try:
        kuma_api.call(runner, 'login', username='me', password='PW-secret')
    except kuma_api.KumaError as error:
        assert error.step == 'login' and 'no account' in error.message and 'PW-secret' not in str(error)
    else:
        raise AssertionError('Login without an account must fail.')
    kuma_api.create_account(runner, 'me', 'PW-secret')
    assert state()['account'] == {'username': 'me', 'password': 'PW-secret'}
    assert kuma_api.need_setup(runner) is False
    try:
        kuma_api.create_account(runner, 'other', 'x')
    except kuma_api.KumaError as error:
        assert error.step == 'setup' and 'exists already' in error.message
    else:
        raise AssertionError('A second account must be refused.')
    assert state()['account']['username'] == 'me'
    assert kuma_api.login_valid(runner, 'me', 'PW-secret') is True
    assert kuma_api.login_valid(runner, 'me', 'wrong') is False
    assert kuma_api.login_check(runner, 'me', 'PW-secret') == 'ok' and kuma_api.login_check(runner, 'me', 'wrong') == 'refused'
    assert kuma_api.login_check(runner, '', 'x') == 'refused'

    # A slow Kuma (found on a VM: it never announced the login within 20 seconds) is not a wrong password:
    # (a) the announcement never comes: the login request is tried after the wait
    reset(account={'username': 'me', 'password': 'PW-secret'}, quiet=True)
    assert kuma_api.call(runner, 'login', username='me', password='PW-secret', announce_wait=400) == {}
    # (b) the first two login requests get no answer: the connection is renewed and the third works
    reset(account={'username': 'me', 'password': 'PW-secret'}, drop_logins=2)
    assert kuma_api.call(runner, 'login', username='me', password='PW-secret', announce_wait=400) == {}
    # (c) Kuma stays silent: that is 'silent', not 'refused', so the owner is not asked for a password
    reset(account={'username': 'me', 'password': 'PW-secret'}, drop_logins=3)
    assert kuma_api.login_check(runner, 'me', 'PW-secret') == 'silent'
    reset(account={'username': 'me', 'password': 'PW-secret'}, silent='login')
    assert kuma_api.login_check(runner, 'me', 'PW-secret') == 'silent'
    reset(account={'username': 'me', 'password': 'PW-secret'})
    assert kuma_api.login_check(runner, 'me', 'wrong') == 'refused', 'a refusal stays a refusal'

    wanted = [kuma_api.ntfy_notification('tk_abc'), kuma_api.telegram_notification('1:a', 7)]
    first = kuma_api.configure(runner, 'me', 'PW-secret', 'Europe/Ljubljana', wanted)
    assert first == {'settings': 'changed', 'added': ['melSanKel ntfy', 'melSanKel Telegram'], 'existing': [], 'updated': []}, first
    saved = state()
    assert saved['settings'] == {'keepDataPeriodDays': 30, 'serverTimezone': 'Europe/Ljubljana', 'other': 1}  # the rest is kept
    assert [n['name'] for n in saved['notifications']] == ['melSanKel ntfy', 'melSanKel Telegram']
    again = kuma_api.configure(runner, 'me', 'PW-secret', 'Europe/Ljubljana', wanted)
    assert again == {'settings': 'unchanged', 'added': [], 'existing': ['melSanKel ntfy', 'melSanKel Telegram'], 'updated': []}, again
    assert len(state()['notifications']) == 2

    # a new bot token rewrites the notification in place (same id, no copy)
    rotated = kuma_api.configure(runner, 'me', 'PW-secret', 'Europe/Ljubljana', [kuma_api.telegram_notification('1:new', 7)], replace=['melSanKel Telegram'])
    assert rotated['updated'] == ['melSanKel Telegram'] and rotated['added'] == [], rotated
    saved = state()['notifications']
    assert len(saved) == 2 and saved[1]['id'] == 2 and json.loads(saved[1]['config'])['telegramBotToken'] == '1:new'

    # a refused notification names its step and Kuma's message, and nothing secret
    try:
        kuma_api.configure(runner, 'me', 'PW-secret', 'Europe/Ljubljana', wanted + [{'name': 'broken'}])
    except kuma_api.KumaError as error:
        assert error.step == 'notification broken' and 'type is missing' in error.message
        assert 'PW-secret' not in str(error) and 'tk_abc' not in str(error)
    else:
        raise AssertionError('A refused notification must raise.')

    # Kuma that does not answer is a visible failure, not a hang
    reset(account={'username': 'me', 'password': 'PW-secret'}, silent='getSettings')
    try:
        kuma_api.configure(runner, 'me', 'PW-secret', 'UTC', wanted)
    except kuma_api.KumaError as error:
        assert error.step == 'settings' and 'No answer' in error.message
    else:
        raise AssertionError('A silent server must raise.')
    # The maintenance window of a backup (20.1): every monitor is in it, only one exists, and it can be removed.
    reset(account={'username': 'me', 'password': 'PW-secret'}, maintenances={'7': {'id': 7, 'title': 'melSanKel backup'}, '8': {'id': 8, 'title': 'Mine'}})
    started = kuma_api.maintenance_start(runner, 'me', 'PW-secret')
    assert started == {'monitors': 2}, started
    kept = state()['maintenances']
    assert '8' in kept and '7' not in kept, 'a window left over from a crashed backup is replaced, the owner\'s own is not touched'
    window = next(item for item in kept.values() if item['title'] == 'melSanKel backup')
    assert window['strategy'] == 'manual' and window['active'] is True and window['monitors'] == [1, 2]
    ended = kuma_api.maintenance_end(runner, 'me', 'PW-secret')
    assert ended == {'removed': 1} and list(state()['maintenances']) == ['8']
    assert kuma_api.maintenance_end(runner, 'me', 'PW-secret') == {'removed': 0}
    try:
        kuma_api.maintenance_start(runner, 'me', 'wrong')
    except kuma_api.KumaError as error:
        assert error.step == 'login' and 'PW-secret' not in str(error)
    else:
        raise AssertionError('the window needs a valid login')

    # No answer is not "there is no window": it is an error, so the caller tries again and says so.
    reset(account={'username': 'me', 'password': 'PW-secret'}, no_maintenance_list=True, maintenances={'7': {'id': 7, 'title': 'melSanKel backup'}})
    try:
        kuma_api.call(runner, 'maintenance-end', username='me', password='PW-secret', list_wait=100)
    except kuma_api.KumaError as error:
        assert error.step == 'maintenance' and 'could not be read' in error.message
    else:
        raise AssertionError('A missing list must not count as an empty one')

    # One application's monitor goes by name and address; a missing one is not an error; two of them are not guessed (4.10).
    reset(account={'username': 'me', 'password': 'PW-secret'},
          monitors={'1': {'id': 1, 'name': 'Vaultwarden', 'url': 'https://vault.x'}, '2': {'id': 2, 'name': 'Demo', 'url': 'https://demo.x'},
                    '3': {'id': 3, 'name': 'Twin', 'url': 'https://t.x'}, '4': {'id': 4, 'name': 'Twin', 'url': 'https://t.x'}})
    assert kuma_api.delete_monitor(runner, 'me', 'PW-secret', 'Demo', 'https://demo.x') == 1
    assert sorted(state()['monitors']) == ['1', '3', '4']
    assert kuma_api.delete_monitor(runner, 'me', 'PW-secret', 'Demo', 'https://demo.x') == 0
    assert kuma_api.delete_monitor(runner, 'me', 'PW-secret', 'Vaultwarden', 'https://other.x') == 0 and '1' in state()['monitors']
    try:
        kuma_api.delete_monitor(runner, 'me', 'PW-secret', 'Twin', 'https://t.x')
    except kuma_api.KumaError as error:
        assert error.step == 'monitor' and 'More than one' in error.message and sorted(state()['monitors']) == ['1', '3', '4']
    else:
        raise AssertionError('Two matching monitors must not be guessed between')

# --- the push monitor of the backup (40.2): AutoKuma file, token, interval, address ----------------------------
monitor = kuma_api.push_monitor('a' * 32, 36 * 3600)
assert monitor['type'] == 'push' and monitor['push_token'] == 'a' * 32 and monitor['interval'] == 129600 and monitor['max_retries'] == 0
assert kuma_api.push_url('a' * 32, True, 'ok 2 of 3') == 'http://127.0.0.1:3001/api/push/' + 'a' * 32 + '?status=up&msg=ok%202%20of%203&ping='
print('KUMA API TEST OK: need-setup, setup, login, settings kept and merged, notifications created once, refusals visible without secrets')
