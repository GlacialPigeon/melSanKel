"""The Uptime Kuma operations melSanKel needs, done through Kuma's own Socket.IO interface (K4, K5, K7, C3).

Kuma has no REST API for these. Its web page talks Socket.IO, and so does this module: a small Node
script runs inside the Kuma container (the Socket.IO client is already there) and is fed one JSON request
on stdin. The answer is one JSON line. A refusal carries the step that failed and Kuma's own message, never
the request, so no password or token is shown.

What each operation relies on was read from Uptime Kuma's source and has to be confirmed on the pinned
version (tried on a device): the events `needSetup`, `setup`, `login`, `getSettings`,
`setSettings`, `addNotification` and the `notificationList` that follows a login.
"""
from __future__ import annotations

import json
from typing import Callable

URL = 'http://127.0.0.1:3001'
HISTORY_DAYS = 30  # K5: Kuma keeps 180 days by default

SCRIPT = r'''
const fs = require('fs');
const { io } = require('socket.io-client');
const data = JSON.parse(fs.readFileSync(0, 'utf8'));
const socket = io(data.url, { reconnection: false, timeout: 15000 });
const lists = { notifications: null, monitors: null };
let done = false;
const timer = setTimeout(() => finish(false, { step: 'timeout', message: 'Uptime Kuma did not answer in time.' }), 150000);
function finish(ok, payload) {
  if (done) return;
  done = true;
  clearTimeout(timer);
  try { socket.disconnect(); } catch (e) { /* closing anyway */ }
  const body = ok ? { ok: true, result: payload || {} }
                  : { ok: false, step: payload.step, message: String(payload.message || '').slice(0, 200) };
  process.stdout.write(JSON.stringify(body) + '\n', () => process.exit(0));
}
function fail(step, message) { throw { step: step, message: message }; }
function ask(step, event, ...args) {
  return new Promise((resolve, reject) => {
    socket.timeout(15000).emit(event, ...args, (err, answer) => {
      if (err) reject({ step: step, message: 'No answer to ' + event + '.', silent: true }); else resolve(answer);
    });
  });
}
const state = { first: null };
// Registered before the connection exists: Kuma sends these right after it.
['loginRequired', 'autoLogin', 'setup'].forEach(name => socket.on(name, () => { if (!state.first) state.first = name; }));
socket.on('notificationList', list => { lists.notifications = list; });
socket.on('monitorList', list => { lists.monitors = list; });
async function waitFor(check, wait, step, message) {
  for (let i = 0; i < wait / 200 && !check(); i++) await new Promise(r => setTimeout(r, 200));
  if (!check()) fail(step, message);
}
async function login() {
  // Kuma 2 can be slow to announce the login on a small machine, or not announce it at all. After 15 seconds the
  // login request itself is tried (it is answered whenever Kuma is ready), and the connection is renewed twice.
  for (let attempt = 0; attempt < 3; attempt++) {
    if (attempt > 0) { state.first = null; socket.disconnect(); socket.connect(); }
    for (let i = 0; i < (data.announce_wait || 15000) / 200 && !state.first; i++) await new Promise(r => setTimeout(r, 200));
    if (state.first === 'setup') fail('login', 'Uptime Kuma has no account yet.');
    if (state.first === 'autoLogin') return;
    try {
      const answer = await ask('login', 'login', { username: data.username, password: data.password, token: '' });
      if (!answer || answer.ok !== true) fail('login', (answer && answer.msg) || 'Login refused.');
      return;
    } catch (error) {
      if (!error || !error.silent) throw error;
    }
  }
  fail('login', 'Uptime Kuma did not ask for a login.');
}
async function needsSetup() {
  // Kuma takes a connection a moment before it listens to it, so the first question can get lost. Asking again changes nothing.
  for (let attempt = 1; ; attempt++) {
    try { return (await ask('setup', 'needSetup')) === true; }
    catch (error) { if (!error || !error.silent || attempt === 4) throw error; }
  }
}
async function notificationList() {
  for (let i = 0; i < 50 && lists.notifications === null; i++) await new Promise(r => setTimeout(r, 200));
  return lists.notifications || [];
}
async function configure() {
  const result = { settings: 'unchanged', added: [], existing: [], updated: [] };
  if (data.settings) {
    const current = await ask('settings', 'getSettings');
    if (!current || current.ok !== true) fail('settings', 'The settings cannot be read.');
    const wanted = data.settings;
    if (Object.keys(wanted).some(key => current.data[key] !== wanted[key])) {
      const saved = await ask('settings', 'setSettings', Object.assign({}, current.data, wanted), '');
      if (!saved || saved.ok !== true) fail('settings', (saved && saved.msg) || 'The settings were refused.');
      result.settings = 'changed';
    }
  }
  const list = await notificationList();
  const known = list.map(item => item.name);
  for (const wanted of data.notifications || []) {
    if (known.includes(wanted.name) && (data.replace || []).includes(wanted.name)) {
      // A new token for a notification that exists: the same id, so the monitors keep using it.
      const saved = await ask('notification', 'addNotification', wanted, list[known.indexOf(wanted.name)].id);
      if (!saved || saved.ok !== true) fail('notification ' + wanted.name, (saved && saved.msg) || 'Refused.');
      result.updated.push(wanted.name);
      continue;
    }
    if (known.includes(wanted.name)) { result.existing.push(wanted.name); continue; }
    const saved = await ask('notification', 'addNotification', wanted, null);
    if (!saved || saved.ok !== true) fail('notification ' + wanted.name, (saved && saved.msg) || 'Refused.');
    result.added.push(wanted.name);
  }
  return result;
}
const MAINTENANCE_TITLE = 'melSanKel backup';
async function maintenances() {
  const answer = await new Promise(resolve => {
    socket.once('maintenanceList', resolve);
    socket.emit('getMaintenanceList', () => {});
    setTimeout(() => resolve(null), data.list_wait || 8000);
  });
  // No answer is not an empty list: a window that stays would keep every monitor silent.
  if (answer === null || answer === undefined) fail('maintenance', 'The maintenance windows could not be read.');
  return Object.values(answer).filter(item => item.title === MAINTENANCE_TITLE);
}
async function maintenanceEnd() {
  let removed = 0;
  for (const item of await maintenances()) {
    const answer = await ask('maintenance', 'deleteMaintenance', item.id);
    if (!answer || answer.ok !== true) fail('maintenance', (answer && answer.msg) || 'The maintenance window was not removed.');
    removed += 1;
  }
  return { removed: removed };
}
async function maintenanceStart() {
  await maintenanceEnd();
  await waitFor(() => lists.monitors !== null, 10000, 'maintenance', 'The monitors could not be read.');
  const ids = Object.values(lists.monitors).map(item => ({ id: item.id }));
  const created = await ask('maintenance', 'addMaintenance', {
    title: MAINTENANCE_TITLE, description: 'A full backup is running. The services are stopped on purpose.',
    strategy: 'manual', active: true, intervalDay: 1, dateRange: [null], timeRange: [{ hours: 2, minutes: 0 }, { hours: 3, minutes: 0 }],
    weekdays: [], daysOfMonth: [], timezoneOption: 'UTC',
  });
  if (!created || created.ok !== true) fail('maintenance', (created && created.msg) || 'The maintenance window was refused.');
  const linked = await ask('maintenance', 'addMonitorMaintenance', created.maintenanceID, ids);
  if (!linked || linked.ok !== true) fail('maintenance', (linked && linked.msg) || 'The monitors were not added to the window.');
  return { monitors: ids.length };
}
// The monitor of one application, found by its name and address. Kuma 2: deleteMonitor(id, deleteChildren, callback).
async function monitorDelete() {
  await waitFor(() => lists.monitors !== null, 10000, 'monitor', 'The monitors could not be read.');
  const found = Object.values(lists.monitors).filter(item => item.name === data.name && item.url === data.monitor_url);
  if (found.length === 0) return { removed: 0 };
  if (found.length > 1) fail('monitor', 'More than one monitor has this name and address; none was removed.');
  const answer = await ask('monitor', 'deleteMonitor', Number(found[0].id), false);
  if (!answer || answer.ok !== true) fail('monitor', (answer && answer.msg) || 'The monitor was not removed.');
  return { removed: 1 };
}
async function main() {
  await new Promise((resolve, reject) => {
    socket.once('connect', resolve);
    socket.once('connect_error', () => reject({ step: 'connect', message: 'Uptime Kuma cannot be reached.' }));
  });
  if (data.op === 'need-setup') {
    return { need_setup: await needsSetup() };
  }
  if (data.op === 'setup') {
    if (!await needsSetup()) fail('setup', 'An account exists already.');
    const answer = await ask('setup', 'setup', data.username, data.password);
    if (!answer || answer.ok !== true) fail('setup', (answer && answer.msg) || 'The account was refused.');
    return {};
  }
  await login();
  if (data.op === 'login') return {};
  if (data.op === 'change-password') {
    const answer = await ask('password', 'changePassword', { currentPassword: data.password, newPassword: data.new_password });
    if (!answer || answer.ok !== true) fail('password', (answer && answer.msg) || 'The new password was refused.');
    return {};
  }
  if (data.op === 'configure') return await configure();
  if (data.op === 'maintenance-start') return await maintenanceStart();
  if (data.op === 'maintenance-end') return await maintenanceEnd();
  if (data.op === 'delete-monitor') return await monitorDelete();
  fail('request', 'Unknown operation.');
}
main().then(result => finish(true, result), error => finish(false, error && error.step ? error : { step: 'script', message: String(error) }));
'''


class KumaError(RuntimeError):
    def __init__(self, step: str, message: str):
        super().__init__(f'Uptime Kuma: {step}: {message}')
        self.step, self.message = step, message


# runner(script, payload) -> (returncode, stdout, stderr)
Runner = Callable[[str, str], tuple]


def call(runner: Runner, op: str, **fields) -> dict:
    payload = json.dumps({'op': op, 'url': fields.pop('url', URL), **fields})
    code, out, err = runner(SCRIPT, payload)
    lines = [line for line in (out or '').splitlines() if line.strip().startswith('{')]
    if not lines:
        tail = ' '.join((err or '').split())[-200:]
        raise KumaError('script', 'no answer' + (f' ({tail})' if tail else ''))
    try:
        answer = json.loads(lines[-1])
    except ValueError:
        raise KumaError('script', 'unreadable answer') from None
    if answer.get('ok') is not True:
        raise KumaError(str(answer.get('step', 'script')), str(answer.get('message', 'failed')))
    return answer.get('result', {})


def need_setup(runner: Runner) -> bool:
    return bool(call(runner, 'need-setup').get('need_setup'))


def create_account(runner: Runner, username: str, password: str) -> None:
    call(runner, 'setup', username=username, password=password)


def change_password(runner: Runner, username: str, password: str, new: str) -> None:
    """Kuma signs out everybody else with it."""
    call(runner, 'change-password', username=username, password=password, new_password=new)


SILENT = ('did not ask for a login', 'No answer to', 'did not answer in time', 'cannot be reached', 'no answer')


def login_check(runner: Runner, username: str, password: str) -> str:
    """'ok', 'refused' (Kuma answered and said no) or 'silent' (Kuma did not answer: slow, restarting)."""
    if not username or not password:
        return 'refused'
    try:
        call(runner, 'login', username=username, password=password)
        return 'ok'
    except KumaError as error:
        return 'silent' if error.step != 'login' or any(text in error.message for text in SILENT) else 'refused'


def login_valid(runner: Runner, username: str, password: str) -> bool:
    return login_check(runner, username, password) == 'ok'


def settings(timezone: str) -> dict:
    return {'keepDataPeriodDays': HISTORY_DAYS, 'serverTimezone': timezone}


def configure(runner: Runner, username: str, password: str, timezone: str, notifications: list, replace=()) -> dict:
    """Add the notifications that are missing. Those named in `replace` are rewritten in place (a new bot token, T4)."""
    return call(runner, 'configure', username=username, password=password,
                settings=settings(timezone), notifications=notifications, replace=list(replace))


def ntfy_notification(token: str) -> dict:
    """Alerts go to the topic lab-alerts over the Docker network (N8), with the publisher token (N3)."""
    return {'name': 'melSanKel ntfy', 'type': 'ntfy', 'isDefault': True, 'applyExisting': True, 'active': True,
            'ntfyserverurl': 'http://ntfy', 'ntfytopic': 'lab-alerts', 'ntfyPriority': 5,
            'ntfyAuthenticationMethod': 'accessToken', 'ntfyaccesstoken': token}


def telegram_notification(token: str, chat_id) -> dict:
    return {'name': 'melSanKel Telegram', 'type': 'telegram', 'isDefault': True, 'applyExisting': True, 'active': True,
            'telegramBotToken': token, 'telegramChatID': str(chat_id)}


def maintenance_start(runner: Runner, username: str, password: str) -> dict:
    """Mute every monitor while a backup has the services stopped (20.1). The window is removed afterwards."""
    return call(runner, 'maintenance-start', username=username, password=password)


def maintenance_end(runner: Runner, username: str, password: str) -> dict:
    return call(runner, 'maintenance-end', username=username, password=password)


def delete_monitor(runner: Runner, username: str, password: str, name: str, monitor_url: str) -> int:
    """Remove the monitor with this name and address (an application that is deleted with its data). Returns how many."""
    return int(call(runner, 'delete-monitor', username=username, password=password, name=name, monitor_url=monitor_url).get('removed', 0))


PUSH_FILE = 'backup.json'


def push_monitor(token: str, seconds: int, name: str = 'Full backup',
                 description: str = 'melSanKel: the full backup reports here after every run.') -> dict:
    """The AutoKuma file of the push monitor: a missing backup report turns it down after `seconds` (40.2).

    A push monitor waits for a message from the backup. Without one in the interval it is down, which is
    how a skipped, failed or silent backup becomes an alert.
    """
    return {'type': 'push', 'name': name, 'active': True, 'interval': seconds, 'max_retries': 0,
            'push_token': token, 'description': description}


def push_url(token: str, ok: bool, message: str) -> str:
    from urllib.parse import quote
    return f"{URL}/api/push/{token}?status={'up' if ok else 'down'}&msg={quote(message)}&ping="
