#!/usr/bin/env python3
"""Branch 11: connecting Telegram with a one-time code, `rotate`, the bot, its buttons and the WUD self-update notice.

Offline: a fake Telegram answers every call, a fake `System` stands for the device. Checks
  * T2/T5: only a private chat that sends `/start CODE` becomes the owner, strangers are consumed without an answer,
    a webhook is removed, an expired code connects nobody, the running bot is stopped and started again;
  * T4: a new token must belong to the same bot and reach the saved chat;
  * the bot: one table of commands makes the menu, `/help` and the dispatch; strangers are silent; actions are off by default;
    buttons are one-time, bound to the person and last one minute; a major update needs a second button; nothing starts
    while a backup holds the lock; at most ten commands a minute; a failing Telegram is written to the log once;
  * the notice of a finished WUD self-update is sent once, by whoever sees it first;
  * the units, the settings file, the uninstall, `mlsk telegram ...`, the doctor row and the selftest area.
"""
import contextlib
import io
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'dev/tests')]
import telegram_bot as bot
import telegram_setup as setup
import wud_selfupdate
import wud_api
import watch
from _sample_config import sample_config


# --- 1. A fake Telegram -----------------------------------------------------------------------------------------------------------
class Telegram:
    def __init__(self, username='melsankel_x1y2_bot', token='123456:ABC-def'):
        self.username, self.token = username, token
        self.queue, self.calls, self.webhook, self.offset = [], [], '', 0
        self.hook = None

    def push(self, update):
        update['update_id'] = len(self.calls) + len(self.queue) + 100 + self.offset
        self.queue.append(update)

    def __call__(self, token, method, data=None):
        data = data or {}
        self.calls.append((token, method, data))
        if self.hook:
            self.hook(method, data)
        if method == 'getMe':
            return {'id': int(token.split(':')[0]), 'username': self.username}
        if method == 'getWebhookInfo':
            return {'url': self.webhook}
        if method == 'deleteWebhook':
            self.webhook = ''
            return True
        if method == 'getUpdates':
            if self.webhook:
                raise RuntimeError('Telegram request failed. Check the token and internet connection.')
            if 'offset' in data:
                self.queue = [u for u in self.queue if u['update_id'] >= data['offset']]
            taken = list(self.queue)
            return taken
        if method == 'sendMessage':
            return {'message_id': len(self.calls)}
        return True

    def methods(self):
        return [m for _, m, _ in self.calls]


def message(user, text, chat_type='private', chat=None):
    return {'message': {'from': {'id': user, 'is_bot': False}, 'chat': {'id': chat or user, 'type': chat_type}, 'text': text}}


# --- 2. Connecting with a one-time code ---------------------------------------------------------------------------------------------------
code = setup.new_code()
assert len(code) == 16 and code.isalnum() and setup.new_code() != code
assert setup.start_link('my_bot', code) == f'https://t.me/my_bot?start={code}'
assert [line[:3] for line in setup.INSTRUCTIONS] == ['1. ', '2. ', '3. '] and 'setjoingroups' not in ' '.join(setup.INSTRUCTIONS)

assert setup.match_start([message(7, '/start ' + code)], code)['id'] == 7
for update in (message(7, '/start wrong'), message(7, '/start'), message(7, 'hello ' + code), message(7, '/start ' + code, chat_type='group'),
               message(7, '/start ' + code + 'x'), {'edited_message': {}}, {}):
    assert setup.match_start([update], code) is None, update
assert setup.match_start([message(5, '/start nope'), message(8, '/start ' + code)], code)['id'] == 8

tg = Telegram()
tg.push(message(666, '/start something'))      # a stranger wrote first
tg.push(message(77, '/start ' + code))
clock = iter(range(0, 100000))
sender = setup.wait_for_start(tg.token, code, tg, clock=lambda: next(clock), seconds=600)
assert sender['id'] == 77
polls = [d for _, m, d in tg.calls if m == 'getUpdates']
assert polls[-1]['offset'] > max(u['update_id'] for u in [*tg.queue]) if tg.queue else True
assert tg.queue == [], 'every update that was read is confirmed: the bot starts with an empty queue'

tg = Telegram()
ticks = iter(range(0, 100000, 100))
assert setup.wait_for_start(tg.token, code, tg, clock=lambda: next(ticks), seconds=600) is None, 'an unused code expires'

# A hiccup in the network does not end the ten minutes of waiting (found on a VM: it ended at the first error)
def flaky(tg, failures, error=None):
    state = {'left': failures}
    def request(token, method, data=None):
        if method == 'getUpdates' and state['left'] > 0:
            state['left'] -= 1
            raise error or RuntimeError('Telegram request failed (Temporary failure in name resolution). Check the token and internet connection.')
        return tg(token, method, data)
    return request

def timeline():
    now = {'t': 0.0}
    return now, (lambda: now['t']), (lambda seconds: now.__setitem__('t', now['t'] + seconds))

tg = Telegram()
tg.push(message(77, '/start ' + code))
now, clock_fn, sleep_fn = timeline()
said = []
assert setup.wait_for_start(tg.token, code, flaky(tg, 4), clock=clock_fn, sleep=sleep_fn, seconds=600, notice=said.append)['id'] == 77
assert len(said) == 2 and 'name resolution' in said[0] and said[1] == '', 'the owner is told once, not at every try, and when it answers again'

tg = Telegram()
now, clock_fn, sleep_fn = timeline()
try:
    setup.wait_for_start(tg.token, code, flaky(tg, 10 ** 6), clock=clock_fn, sleep=sleep_fn, seconds=600)
    raise AssertionError('a failure that lasts must be raised')
except RuntimeError as error:
    assert 'Telegram request failed' in str(error) and now['t'] >= setup.PATIENCE_SECONDS and now['t'] < 120, now

class Limited(RuntimeError):
    retry_after = 20
tg = Telegram()
tg.push(message(77, '/start ' + code))
now, clock_fn, sleep_fn = timeline()
assert setup.wait_for_start(tg.token, code, flaky(tg, 1, Limited('Telegram rate limit.')), clock=clock_fn, sleep=sleep_fn, seconds=600)['id'] == 77
assert now['t'] == 20, 'the wait asked for by Telegram is kept'

# the confirmation of the queue after the code is only a courtesy
tg = Telegram()
tg.push(message(77, '/start ' + code))
now, clock_fn, sleep_fn = timeline()
def confirm_fails(token, method, data=None):
    if method == 'getUpdates' and data.get('timeout') == 0:
        raise RuntimeError('Telegram request failed (timed out). Check the token and internet connection.')
    return tg(token, method, data)
assert setup.wait_for_start(tg.token, code, confirm_fails, clock=clock_fn, sleep=sleep_fn, seconds=600)['id'] == 77

tg = Telegram()
tg.webhook = 'https://example.org/hook'
assert setup.clear_webhook(tg.token, tg) is True and tg.webhook == '' and setup.clear_webhook(tg.token, tg) is False


def run_setup(tg, saved=None, service=None, scripted=()):
    said, saved_records = [], []
    service = service if service is not None else {'installed': False, 'active': False, 'calls': []}

    class Run:
        def __call__(self, args, **kw):
            service['calls'].append(args[1])
            return type('R', (), {'returncode': 0 if service['active'] else 3})()
    with patch.object(setup, 'service_installed', lambda: service['installed']):
        done = setup.setup(tg, ask=lambda what: tg.token, problem=lambda text, again: said.append(text), say=said.append,
                           status=said.append, saved=saved, save=saved_records.append, run=Run(), clock=iter(range(0, 10 ** 6, 10)).__next__)
    return done, said, saved_records, service


tg = Telegram()
tg.webhook = 'https://example.org/hook'


def answer_start(method, data):
    if method == 'getUpdates' and not tg.queue and tg.webhook == '' and not getattr(tg, 'pushed', False):
        tg.pushed = True
        link = next(line for line in said_lines if 'https://t.me/' in line)
        tg.push(message(4242, '/start ' + link.split('start=')[1]))


said_lines = []
original_run = run_setup


def run_with_link(tg):
    said, records = [], []
    service = {'installed': True, 'active': True, 'calls': []}

    def say(text):
        said.append(text)
        said_lines.append(text)

    class Run:
        def __call__(self, args, **kw):
            service['calls'].append(args[1])
            return type('R', (), {'returncode': 0})()
    with patch.object(setup, 'service_installed', lambda: True):
        done = setup.setup(tg, ask=lambda what: tg.token, problem=lambda text, again: said.append(text), say=say, status=said.append,
                           saved=None, save=records.append, run=Run(), clock=iter(range(0, 10 ** 6, 10)).__next__)
    return done, said, records, service


tg.hook = answer_start
done, said, records, service = run_with_link(tg)
assert done is True and records == [{'token': tg.token, 'chat_id': 4242, 'user_id': 4242}], records
assert 'deleteWebhook' in tg.methods()
assert service['calls'] == ['is-active', 'stop', 'reset-failed', 'start', 'is-active'], 'the running bot is stopped while the code is read and started again'
assert said[-1] == 'Telegram is connected, a test message was sent' and 'sendMessage' in tg.methods()
assert tg.token not in ' '.join(said), 'the token is never printed'

tg = Telegram()
tg.hook = None
done, said, records, _ = run_setup(tg)                         # nobody uses the link: the clock runs out
assert done is False and records == [] and said[-1] == 'Nobody pressed Start in time, so the link no longer works.'

tg = Telegram()
saved = {'token': tg.token, 'chat_id': 5, 'user_id': 5}
done, said, records, _ = run_setup(tg, saved=saved)
assert done is True and records == [] and tg.methods() == ['sendMessage'] and said == ['Telegram is connected, a test message was sent'], 'an existing connection is only tested'

# The screen of step 8, with the waiting line and the address on its own.
import notifications
tg = Telegram()
def start_pressed(method, data):
    if method == 'getUpdates' and not getattr(tg, 'pushed', False) and 't.me/' in screen.getvalue():
        tg.pushed = True
        tg.push(message(4242, '/start ' + screen.getvalue().split('start=')[1].split()[0]))
tg.hook = start_pressed
screen, stored = io.StringIO(), []
with patch.object(notifications, 'telegram_request', tg), patch.object(notifications, 'ask', lambda *_a, **_k: tg.token), \
        patch.object(notifications, 'telegram_record', lambda: None), patch.object(notifications, 'save_telegram', stored.append), \
        patch.object(notifications, 'enable_telegram_channel'), patch.object(setup, 'service_installed', lambda: False), \
        patch.dict('os.environ', {'COLUMNS': '80', 'LC_ALL': 'C.UTF-8'}), contextlib.redirect_stdout(screen):
    assert notifications.setup_telegram() is True
shown = screen.getvalue()
assert 'TELEGRAM\n────────\n\n  Create your own bot for the alerts:\n\n  1. Open @BotFather in Telegram and send /newbot.\n' in shown, shown
assert 'Treat it like a password.\n\n' in shown and 'press Start:\n\n    https://t.me/' in shown, shown
assert shown.endswith('  ✓ Telegram is connected, a test message was sent\n') and len(stored) == 1 and tg.token not in shown, shown

# A connection that works can be changed to another bot; the saved one stays until the new one is ready.
def change(choices, *, answers=(), start=True, terminal=True, phase=''):
    """`choices`: what is typed at the questions, `answers`: the tokens. Returns done, the screen, the saved records and what was sent."""
    tg, choices, answers, screen, stored = Telegram(), list(choices), list(answers), io.StringIO(), []

    def request(token, method, data=None):
        if method == 'getMe' and token.startswith('123456:'):
            return {'id': 123456, 'username': 'first_bot'}
        if method == 'getUpdates' and start and not getattr(tg, 'pushed', False):
            tg.pushed = True
            tg.push(message(4242, '/start ' + screen.getvalue().rsplit('start=', 1)[1].split()[0]))
        return tg(token, method, data)

    def typed(prompt=''):
        if not choices:
            screen.write(prompt)
            raise EOFError
        print(prompt + choices[0])
        return choices.pop(0)
    clock = iter(range(0, 10 ** 6, 10)).__next__
    real = setup.setup
    with patch.object(notifications, 'telegram_request', request), patch('builtins.input', typed), \
            patch.object(notifications, 'ask', lambda *_a, **_k: answers.pop(0)), patch.object(setup, 'setup', lambda *a, **k: real(*a, clock=clock, **k)), \
            patch.object(notifications, 'telegram_record', lambda: {'token': '123456:ABC-def', 'chat_id': 5, 'user_id': 5}), \
            patch.object(notifications, 'save_telegram', stored.append), patch.object(notifications, 'enable_telegram_channel'), \
            patch.object(setup, 'service_installed', lambda: False), patch.object(notifications.sys, 'stdin', type('In', (), {'isatty': lambda self: terminal})()), \
            patch.dict('os.environ', {'COLUMNS': '80', 'LC_ALL': 'C.UTF-8', 'MLSK_PHASE': phase}), contextlib.redirect_stdout(screen):
        done = notifications.setup_telegram()
    assert not choices and not answers and '\n\n\n' not in screen.getvalue(), screen.getvalue()
    return done, screen.getvalue(), stored


done, shown, stored = change(['1'])
assert done is True and stored == [] and shown.endswith('a test message was sent\n\n  [1] Keep @first_bot\n  [2] Connect another bot\n\n  Choice: 1\n\n'), shown
for options in ({'terminal': False}, {'phase': 'telegram-connected'}):
    done, shown, stored = change([], **options)
    assert done is True and stored == [] and 'another bot' not in shown, 'nobody is asked without a terminal or when a step of the installation runs again'
assert change([])[0] is True and change([])[2] == [], 'Ctrl+D keeps the bot'
done, shown, stored = change(['2'], answers=['777777:NEW-bot'])
assert done is True and stored == [{'token': '777777:NEW-bot', 'chat_id': 4242, 'user_id': 4242}] and 'NEW-bot' not in shown, (stored, shown)
assert '  Create the other bot. If you have it already, send /mybots to @BotFather to\n  get its token.\n\n  1. Open @BotFather' in shown, shown
done, shown, stored = change(['2'], answers=['777777:NEW-bot'], start=False)
assert done is False and stored == [] and shown.endswith('Nobody pressed Start in time, so the link no longer works.\n  The bot from before stays connected.\n'), shown

saved_old = {'token': tg.token, 'chat_id': 5}                   # no user id: connected before the code existed
tg = Telegram()
done, said, records, _ = run_setup(tg, saved=saved_old)
assert done is False and 'getMe' in tg.methods(), 'a record without a user id is linked again'

# A token that is refused is asked for again, and Telegram that does not answer is tried again with the same token.
def refused(code):
    error = RuntimeError(f'Telegram request failed (HTTP {code}). Check the token and internet connection.')
    error.code = code
    return error


LOG = []


def failing(errors, choices, *, phase='telegram-connected'):
    """`errors`: what the first requests end with; then the connection works. Returns done, the screen and the tokens that were asked for."""
    tg, errors, choices, asked, screen = Telegram(), list(errors), list(choices), [], io.StringIO()

    def request(token, method, data=None):
        if errors and method == 'getMe':
            raise errors.pop(0)
        if method == 'getUpdates' and 'start=' in screen.getvalue() and not getattr(tg, 'pushed', False):
            tg.pushed = True
            tg.push(message(4242, '/start ' + screen.getvalue().rsplit('start=', 1)[1].split()[0]))
        return tg(token, method, data)

    def choose(prompt=''):
        if not choices:
            raise EOFError
        print(prompt + choices[0])
        return choices.pop(0)

    def asks(what, **options):
        asked.append(options.get('key'))
        notifications.print('  Telegram bot token (hidden):')
        return tg.token
    with patch.object(setup, 'TRY_AGAIN_SECONDS', 0), patch('cli.base._operations_log', LOG.append), patch.object(notifications, 'telegram_request', request), patch.object(notifications, 'ask', asks), patch('builtins.input', choose), \
            patch.object(notifications, 'telegram_record', lambda: None), patch.object(notifications, 'save_telegram'), \
            patch.object(notifications, 'enable_telegram_channel'), patch.object(setup, 'service_installed', lambda: False), \
            patch.dict('os.environ', {'COLUMNS': '80', 'LC_ALL': 'C.UTF-8', 'MLSK_PHASE': phase}), \
            contextlib.redirect_stdout(screen), contextlib.redirect_stderr(screen):
        done = notifications.setup_telegram()
    assert not errors and not choices and tg.token not in screen.getvalue()
    return done, screen.getvalue(), asked


for error in (ValueError('Invalid Telegram bot token.'), refused(401), refused(404)):
    done, shown, asked = failing([error], ['1'])
    assert done is True and asked == ['telegram_token', None], 'a prepared token that was refused is not used again'
    assert '  ✗ Telegram did not accept this token.\n\n  [1] Enter the token again\n  [2] Pause installation\n' in shown, shown
    assert shown.count('press Start') == 1 and '\n\n\n' not in shown, shown
# One dropped connection is not shown, only written down, without the token (found on the Raspberry Pi 26. 12. 2026).
dropped = 'Telegram request failed (Connection reset by peer) bot1234567890:AAfghijklmnopqrstuvwxyz0123456789ABC.'
LOG.clear()
done, shown, asked = failing([RuntimeError(dropped), RuntimeError(dropped)], [])
assert done is True and '✗' not in shown and len(LOG) == 2 and 'getMe' in LOG[0] and 'Connection reset by peer' in LOG[0], (shown, LOG)
assert 'ghijklmnopqrstuvwxyz' not in ''.join(LOG), LOG
import redact
address = redact.redact_secrets('https://api.telegram.org/bot1234567890:AAfghijklmnopqrstuvwxyz0123456789A-/getMe')
assert address == 'https://api.telegram.org/bot' + redact.REDACTED + '/getMe', address  # logs and reports show it like this
LOG.clear()
assert failing([refused(401)], ['1'])[0] is True and not LOG, 'a refused token is not asked again behind the back of the owner'
down = [RuntimeError('Telegram request failed (timed out).') for _ in range(setup.TRIES)]
done, shown, asked = failing([*down, refused(500)], ['1', '1'])
assert done is True and asked == ['telegram_token'], 'the token itself was not the problem'
assert '✗ Telegram does not answer. Check the internet connection.\n\n  [1] Try again\n' in shown and '✗ Telegram refused the request (HTTP 500).' in shown, shown
for choices in (['2'], []):
    assert failing([refused(401)], choices)[0] is False
assert '[2] Stop\n' in failing([refused(401)], ['2'], phase='')[1], 'outside the installation there is nothing to pause'

# rotate
tg = Telegram()
saved = {'token': '123456:ABC-def', 'chat_id': 5, 'user_id': 5}
record = setup.new_token(tg, saved, '123456:NEW-token')
assert record == {'token': '123456:NEW-token', 'chat_id': 5, 'user_id': 5} and tg.methods() == ['getMe', 'sendMessage']
for bad, text in (('nonsense', 'bot token'), ('999999:ABC', 'another bot')):
    try:
        setup.new_token(Telegram(), saved, bad)
    except ValueError as error:
        assert text in str(error)
    else:
        raise AssertionError(bad)
assert setup.bot_id('123:abc') == '123'


# --- 3. The bot ---------------------------------------------------------------------------------------------------------------------------
class Api:
    def __init__(self):
        self.sent, self.edited, self.answered, self.menu, self.fail = [], [], [], None, False

    def send(self, chat_id, text, buttons=None):
        self.sent.append((chat_id, text, buttons))
        return len(self.sent)

    def edit(self, chat_id, message_id, text, buttons=None):
        self.edited.append((chat_id, message_id, text, buttons))

    def answer(self, callback_id, text=''):
        self.answered.append((callback_id, text))

    def set_commands(self, commands):
        self.menu = commands

    def get_updates(self, offset, seconds):
        raise NotImplementedError


class Device(bot.System):
    def __init__(self):
        self.is_busy, self.ran = False, []
        self.rows = [{'app': 'Mailpit', 'container': 'mlsk-mailpit', 'id': 'c1', 'current': '1.32.0', 'new': '1.33.0', 'kind': 'minor', 'link': '', 'self': False},
                     {'app': 'Pi-hole', 'container': 'mlsk-pihole', 'id': 'c2', 'current': '2026.10.1', 'new': '2027.1.0', 'kind': 'major', 'link': 'https://example.org/notes', 'self': False},
                     {'app': 'wud', 'container': 'mlsk-wud', 'id': 'c3', 'current': '9.7.0', 'new': '9.8.0', 'kind': 'patch', 'link': '', 'self': True}]
        self.alerts = []

    def core_services(self):
        return [('vaultwarden', 'Vaultwarden'), ('pihole', 'Pi-hole'), ('wud', 'WUD')]

    def services(self):
        return [('Vaultwarden', 'RUNNING'), ('Pi-hole', 'STOPPED')]

    def status(self):
        return {'services_running': 1, 'services_total': 2, 'disk_pct': 61.0, 'disk_free': '12.0 GiB', 'memory_pct': 75.0, 'temperature': 52.0,
                'certificate_days': 58, 'alerts': self.alerts, 'last_run': 1000 - 120, 'last_sent': 1000 - 7200, 'backup_age': 3 * 3600, 'backup_running': self.is_busy}

    def backup_info(self):
        return {'age': 3 * 3600, 'targets': 'Local folder', 'pause': 'about 4 min', 'running': self.is_busy}

    def apps(self):
        return []

    def updates(self):
        return [dict(r) for r in self.rows]

    def busy(self):
        return self.is_busy

    def run_backup(self):
        self.ran.append('backup')
        return True, 'Backup finished.'

    def run_restart(self, slug):
        self.ran.append('restart ' + slug)
        return True, slug + ' restarted.'

    def run_update(self, row):
        self.ran.append('update ' + row['container'])
        return True, row['app'] + ' updated.'


OWNER = {'user_id': 42, 'chat_id': 42}


def make(actions=False):
    api, device, now, log = Api(), Device(), [1000.0], []
    robot = bot.Bot(api, device, OWNER, actions=actions, clock=lambda: now[0], log=log.append, spawn=lambda f: f(), rng=__import__('random').Random(1))
    robot.now = now
    return robot, api, device, now, log


def say(robot, text, user=42, step=7):
    robot.now[0] += step
    robot.handle(message(user, text))



def press(robot, data, user=42, message_id=9, step=7):
    robot.now[0] += step
    robot.handle({'callback_query': {'id': 'cb' + data, 'from': {'id': user, 'is_bot': False}, 'data': data,
                                     'message': {'message_id': message_id, 'chat': {'id': 42, 'type': 'private'}}}})


# one table: the menu, /help and the dispatch cannot differ (42.1)
names = [c.name for c in bot.COMMANDS]
assert len(names) == len(set(names)) and all(bot.COMMAND_NAME.fullmatch(n) for n in names)
assert [c['command'] for c in bot.menu(False)] == [c.name for c in bot.COMMANDS if c.kind == 'read']
assert [c['command'] for c in bot.menu(True)] == [c.name for c in bot.COMMANDS if c.kind != 'danger'] and all(len(c['description']) <= 256 for c in bot.menu(True))
assert [c['command'] for c in bot.menu(True, True)] == names and [c['command'] for c in bot.menu(False, True)] == [c.name for c in bot.COMMANDS if c.kind == 'read']
robot, api, device, now, log = make()
assert set(robot.handlers) == set(names)
say(robot, '/help')
help_text = api.sent[-1][1]
for command in bot.COMMANDS:
    assert (f'/{command.name} -' in help_text) == (command.kind == 'read'), command.name
assert '(off)' in help_text and 'sudo mlsk telegram bot actions enable' in help_text
robot2, api2, *_ = make(actions=True)
say(robot2, '/help')
assert all(f'/{c.name} -' in api2.sent[-1][1] for c in bot.COMMANDS if c.kind != 'danger') and 'each one asks first' in api2.sent[-1][1]
assert all(f'/{c.name} -' not in api2.sent[-1][1] for c in bot.COMMANDS if c.kind == 'danger') and 'bot danger enable' in api2.sent[-1][1]

# strangers: no answer at all
api.sent.clear()
for update in (message(1, '/status'), message(42, '/status', chat_type='group'), message(42, '/status', chat=99),
               {'callback_query': {'id': 'x', 'from': {'id': 1}, 'data': 'ok:abc', 'message': {'message_id': 1, 'chat': {'id': 1, 'type': 'private'}}}},
               {'message': {'from': {'id': 42, 'is_bot': True}, 'chat': {'id': 42, 'type': 'private'}, 'text': '/status'}}, {}):
    robot.handle(update)
assert api.sent == [] and api.answered == [] and api.edited == []

# reading commands
say(robot, '/unknown')
assert api.sent[-1][1] == 'There is no such command. All commands: /help'
say(robot, 'hello')
assert api.sent[-1][1] == 'There is no such command. All commands: /help'
say(robot, '/start')
assert api.sent[-1][1].startswith('<b>Look</b>')
say(robot, '/status@melsankel_x1y2_bot')
text = api.sent[-1][1]
assert 'Services: 1 of 2 running' in text and 'Disk: 61% full, 12.0 GiB free' in text and 'Last backup: 3 h ago' in text and 'Certificate: good for 58 days' in text
assert 'Last check: 2 min ago' in text and 'Last message: 2 h ago' in text and 'No open alerts' in text
device.alerts = [('disk-system', 'critical', 1000 - 3 * 3600, 'Disk / is 97% full.\nMake room.'), ('reboot', 'warning', None, 'A restart is needed <now>')]
say(robot, '/status')
assert '⚠️ 2 open alerts, see /alerts' in api.sent[-1][1]
say(robot, '/alerts')
text = api.sent[-1][1]
assert '\n\n🚨 Disk / is 97% full.\nMake room.\nFound 3 h ago\n\n' in text and text.endswith('⚠️ A restart is needed &lt;now&gt;'), text
device.alerts = []
say(robot, '/alerts')
assert api.sent[-1][1] == '✅ No open alerts'
say(robot, '/services')
assert api.sent[-1][1] == '<b>Services</b>\n⚠️ Pi-hole: stopped\n✅ Vaultwarden', 'what does not run comes first'
say(robot, '/backup')
assert 'Last one: 3 h ago' in api.sent[-1][1] and 'running now' not in api.sent[-1][1]
device.is_busy = True
say(robot, '/backup')
say(robot, '/status')
assert 'is running now' in api.sent[-2][1] and 'A backup or other work is running now' in api.sent[-1][1]
device.is_busy = False
say(robot, '/disk')
say(robot, '/cert')
assert api.sent[-2][1] == 'The disk is 61% full, 12.0 GiB free.' and api.sent[-1][1] == 'The certificate is good for 58 more days. It renews by itself.'
say(robot, '/updates')
assert 'Pi-hole: 2026.10.1 → 2027.1.0 (major)' in api.sent[-1][1] and 'actions are off' in api.sent[-1][1]

# actions are off by default and say how to turn them on
for command in ('/backup_now', '/restart', '/restart vaultwarden', '/update', '/update mailpit'):
    say(robot, command)
    assert api.sent[-1][1] == bot.ACTIONS_OFF, command
assert device.ran == []

# --- buttons ---------------------------------------------------------------------------------------------------------------------------
robot, api, device, now, log = make(actions=True)
say(robot, '/restart')
question, buttons = api.sent[-1][1], api.sent[-1][2]
assert question == 'Restart which service?' and [b[0]['callback_data'] for b in buttons] == ['pick:restart:vaultwarden', 'pick:restart:pihole', 'pick:restart:wud']
press(robot, 'pick:restart:vaultwarden')
text, buttons = api.edited[-1][2], api.edited[-1][3]
assert 'Restart <b>Vaultwarden</b>?' in text and [b['text'] for b in buttons[0]] == ['Confirm', 'Cancel']
ok_data = buttons[0][0]['callback_data']
assert device.ran == [], 'nothing happens before the second press'
edits = len(api.edited)
press(robot, ok_data, user=7)
assert device.ran == [] and len(api.edited) == edits and api.answered == [('cbpick:restart:vaultwarden', '')], 'a button pressed by somebody else does nothing and is not answered'
robot, api, device, now, log = make(actions=True)
say(robot, '/restart vaultwarden')
data = api.sent[-1][2][0][0]['callback_data']
press(robot, data)
assert device.ran == ['restart vaultwarden'] and api.edited[-1][2].startswith('✅ vaultwarden restarted (')
press(robot, data)
assert device.ran == ['restart vaultwarden'] and 'too old' in api.edited[-1][2], 'a button works once'
say(robot, '/restart vaultwarden')
cancel = api.sent[-1][2][0][1]['callback_data']
press(robot, cancel)
assert api.edited[-1][2] == 'Cancelled, nothing was done.' and device.ran == ['restart vaultwarden']
say(robot, '/restart vaultwarden')
data = api.sent[-1][2][0][0]['callback_data']
now[0] += 61
press(robot, data)
assert device.ran == ['restart vaultwarden'] and 'too old' in api.edited[-1][2], 'a button lasts one minute'
say(robot, '/restart nothing')
assert api.sent[-1][1] == 'There is no such service. Choose one: /restart'
say(robot, '/restart vaultwarden; rm -rf /')
assert api.sent[-1][1].startswith('There is no such service. Did you mean <b>Vaultwarden</b>?') and device.ran == ['restart vaultwarden'], 'a mistyped name never runs anything'
assert api.sent[-1][2] == [[{'text': 'Vaultwarden', 'callback_data': 'pick:restart:vaultwarden'}]]

# nothing starts while a backup holds the lock, neither at the question nor at the press
device.is_busy = True
say(robot, '/restart vaultwarden')
assert 'is running' in api.sent[-1][1]
device.is_busy = False
say(robot, '/restart vaultwarden')
data = api.sent[-1][2][0][0]['callback_data']
device.is_busy = True
press(robot, data)
assert device.ran == ['restart vaultwarden'] and 'Nothing was started' in api.edited[-1][2]
device.is_busy = False

# backup now
say(robot, '/backup_now')
text = api.sent[-1][1]
assert ' stop for about 4 min, Pi-hole too.' in text and 'The last backup was made 3 h ago.' in text, text
press(robot, api.sent[-1][2][0][0]['callback_data'])
assert device.ran[-1] == 'backup' and api.edited[-1][2].startswith('✅ ')

# updates: kind and versions are shown, a major one needs a second button, WUD itself warns
say(robot, '/update mailpit')
assert 'Update <b>Mailpit</b>: 1.32.0 → 1.33.0 (minor)?' in api.sent[-1][1] and 'The last backup was made 3 h ago.' in api.sent[-1][1]
press(robot, api.sent[-1][2][0][0]['callback_data'])
assert device.ran[-1] == 'update mlsk-mailpit'
say(robot, '/update vaultwarden')
assert api.sent[-1][1] == 'There is no update for it. /updates shows what is available.'
say(robot, '/update pihole')
text = api.sent[-1][1]
assert '(major)' in text and 'done by hand' in text and 'https://example.org/notes' in text
count = len(device.ran)
press(robot, api.sent[-1][2][0][0]['callback_data'])
assert len(device.ran) == count, 'the first press of a major update only asks again'
second = api.edited[-1]
assert second[2].startswith('⚠️ <b>Major update.</b>') and second[3][0][0]['text'] == 'I understand, update'
press(robot, second[3][0][0]['callback_data'])
assert device.ran[-1] == 'update mlsk-pihole'
say(robot, '/update wud')
assert "What's Up Docker is unreachable for a few minutes" in api.sent[-1][1]
say(robot, '/update')
assert [b[0]['text'] for b in api.sent[-1][2]] == ['Mailpit', 'Pi-hole', 'wud']
device.rows = []
say(robot, '/update')
assert api.sent[-1][1] == '✅ Everything is up to date.'

# a failing action is reported, not hidden
class Broken(Device):
    def run_restart(self, slug):
        raise OSError('secret path /root/x')
robot, api, device, now, log = make(actions=True)
robot.system = Broken()
say(robot, '/restart vaultwarden')
press(robot, api.sent[-1][2][0][0]['callback_data'])
assert api.edited[-1][2].startswith('⚠️ ') and 'OSError' in api.edited[-1][2] and 'secret' not in api.edited[-1][2]
assert robot.working is False

# at most thirty commands a minute
robot, api, device, now, log = make()
for _ in range(30):
    say(robot, '/disk', step=0)
count = len(api.sent)
say(robot, '/disk', step=0)
say(robot, '/disk', step=0)
assert len(api.sent) == count + 1 and api.sent[-1][1] == 'That was too much at once. Try again in a minute.', 'one warning, then silence'
now[0] += 61
say(robot, '/disk')
assert api.sent[-1][1].startswith('The disk is ')
assert all('secret' not in line and '123456' not in line for line in log)

# --- 4. The loop of the service ---------------------------------------------------------------------------------------------------------------
class Loop:
    def __init__(self, script):
        self.script, self.calls, self.menu = list(script), 0, []

    def get_updates(self, offset, seconds):
        self.calls += 1
        step = self.script.pop(0) if self.script else 'stop'
        if step == 'stop':
            raise KeyboardInterrupt
        if isinstance(step, Exception):
            raise step
        return step

    def set_commands(self, commands):
        self.menu.append([c['command'] for c in commands])

    def send(self, *a, **k):
        loop_sent.append(a)
        return 1

    def edit(self, *a, **k):
        pass

    def answer(self, *a, **k):
        pass


class Limited(RuntimeError):
    retry_after = 7


loop_sent, slept, logs = [], [], []
settings_now = {'enabled': True, 'actions': False}
api = Loop([RuntimeError('x'), RuntimeError('x'), Limited('429'), [message(42, '/disk') | {'update_id': 5}], [message(1, '/disk') | {'update_id': 6}]])
try:
    bot.run(api, Device(), OWNER, lambda: settings_now, log=logs.append, sleep=slept.append, clock=lambda: 1000.0, spawn=lambda f: f())
except KeyboardInterrupt:
    pass
assert logs.count('Telegram is not reachable. Trying again.') == 1, 'an outage is written down once'
assert 'Telegram is reachable again.' in logs
assert slept[:3] == [5, 10, 7], slept
assert len(loop_sent) == 1 and api.menu == [[c.name for c in bot.COMMANDS if c.kind == 'read']]
settings_now = {'enabled': False, 'actions': False}
calls = []
try:
    bot.run(Loop([]), Device(), OWNER, lambda: settings_now, log=logs.append, sleep=lambda s: (calls.append(s), (_ for _ in ()).throw(KeyboardInterrupt))[0] if False else calls.append(s) or (_ for _ in ()).throw(KeyboardInterrupt), clock=lambda: 0)
except KeyboardInterrupt:
    pass
assert calls == [5], 'a bot that is off asks Telegram nothing'

with tempfile.TemporaryDirectory(prefix='melsankel-bot-') as temp:
    base = Path(temp)
    (base / '_lab').mkdir()
    assert bot.settings(base) == {'enabled': False, 'actions': False, 'danger': False}
    bot.save_settings(base, {'enabled': True, 'actions': True})
    assert bot.settings(base) == {'enabled': True, 'actions': True, 'danger': False}
    # The owner reads it without sudo (`mlsk telegram bot status`, `mlsk doctor`): only root writes, everybody reads, whatever
    # the umask is. It holds three switches and no secret.
    before = os.umask(0o077)
    try:
        bot.save_settings(base, bot.settings(base))
    finally:
        os.umask(before)
    assert (base / bot.SETTINGS_FILE).stat().st_mode & 0o777 == 0o644
    assert set(json.loads((base / bot.SETTINGS_FILE).read_text())) == {'version', 'enabled', 'actions', 'danger'}
    (base / bot.SETTINGS_FILE).write_text('{broken')
    assert bot.settings(base) == {'enabled': False, 'actions': False, 'danger': False}

# --- 5. The Telegram calls of the bot ------------------------------------------------------------------------------------------------------
tg = Telegram()
real = bot.Api('1:a', tg)
real.get_updates(None, 20)
real.get_updates(9, 20)
real.send(1, 'x' * 5000, [[{'text': 'a', 'callback_data': 'b'}]])
real.edit(1, 2, 'hi')
real.answer('c', 'y' * 300)
real.set_commands(bot.menu(False))
data = {m: d for _, m, d in tg.calls}
assert data['getUpdates']['offset'] == 9 and data['getUpdates']['allowed_updates'] == ['message', 'callback_query']
assert len(data['sendMessage']['text']) == 4096 and data['sendMessage']['parse_mode'] == 'HTML' and data['sendMessage']['reply_markup']
assert data['editMessageText']['reply_markup'] == {'inline_keyboard': []} and len(data['answerCallbackQuery']['text']) == 200

# --- 6. The notice of a WUD self-update ------------------------------------------------------------------------------------------------------
e = wud_selfupdate.evaluate
assert e({'version': None, 'helper': None}, '9.7.0', None) == ({'version': '9.7.0', 'helper': None}, None), 'first sight says nothing'
assert e({'version': None, 'helper': None}, '9.7.0', ('h1', False))[0] == {'version': '9.7.0', 'helper': 'h1'}
assert e({'version': '9.7.0', 'helper': None}, None, None) == ({'version': '9.7.0', 'helper': None}, None), 'WUD does not answer: nothing is decided'
assert e({'version': '9.7.0', 'helper': None}, '9.7.0', ('h1', True)) == ({'version': '9.7.0', 'helper': None}, None), 'the helper still works'
record, message_ = e({'version': '9.7.0', 'helper': None}, '9.8.0', ('h1', False))
assert record == {'version': '9.8.0', 'helper': 'h1'} and message_['level'] == 'info' and (message_['title'], message_['body']) == ("What's Up Docker was updated", '9.7.0 → 9.8.0')
assert e(record, '9.8.0', ('h1', False)) == (record, None), 'said once'
record, message_ = e({'version': '9.7.0', 'helper': None}, '9.7.0', ('h2', False))
assert message_['level'] == 'warning' and message_['title'] == "What's Up Docker was not updated" and message_['body'] == 'The update failed, 9.7.0 runs again.\nSee why: docker logs wud-self-update'
assert record['helper'] == 'h2' and e(record, '9.7.0', ('h2', False))[1] is None, 'a failure is said once'
assert e({'version': '9.7.0', 'helper': 'h1'}, '9.9.0', None)[1]['body'] == '9.7.0 → 9.9.0', 'the helper may already be gone'

with tempfile.TemporaryDirectory(prefix='melsankel-wud-') as temp:
    base = Path(temp)
    (base / '_lab').mkdir()
    assert wud_selfupdate.load(base) == {'version': None, 'helper': None}
    wud_selfupdate.save(base, {'version': '9.7.0', 'helper': None})
    assert wud_selfupdate.load(base)['version'] == '9.7.0'

    class H(watch.Host):
        def __init__(self, version, helper):
            super().__init__(base)
            self.v, self.h = version, helper

        def wud_version(self):
            return self.v

        def wud_helper(self):
            return self.h
    ctx = watch.Context(H('9.8.0', ('h1', False)), watch_settings_defaults := __import__('watch_settings').defaults(), watch.new_state(), 5, readonly=True)
    reading = watch.check_wud_update(ctx)[0]
    assert reading.state == 'info' and reading.title('info') == "What's Up Docker was updated"
    assert wud_selfupdate.load(base)['version'] == '9.7.0', '`mlsk watch` only shows; nothing is saved'
    ctx.readonly = False
    assert watch.check_wud_update(ctx)[0].state == 'info' and wud_selfupdate.load(base) == {'version': '9.8.0', 'helper': 'h1'}
    assert watch.check_wud_update(ctx)[0].state == 'ok', 'the second run is quiet'
    state = watch.new_state()
    messages = watch.apply([watch.Reading('wud-update', 'wud', 'WUD update', 'warning', 'See: docker logs wud-self-update', headline='WUD update failed, rolled back to 9.7.0')], state, 1)
    assert [(m['level'], m['title']) for m in messages] == [('warning', 'WUD update failed, rolled back to 9.7.0')]
    assert watch.apply([watch.Reading('wud-update', 'wud', 'WUD update', 'ok', '')], state, 2) == [], 'no "back to normal" for a failed update'

    # the sent time and the numbers for /status
    host = H(None, None)
    host.sent = []
    host.send = lambda level, title, body, url, channel, command=None: 'SENT'
    state = watch.new_state()
    watch.deliver(host, [{'key': 'k', 'level': 'info', 'title': 'T', 'body': 'B', 'url': None}], state)
    assert state['last_sent'] is not None
readings = [watch.Reading('disk-system', 'disk', 'Disk /', 'ok', '/ is 61% full, 12.0 GiB free.'), watch.Reading('memory', 'memory', 'Memory', 'ok', '75% of the memory is available (6.0 GiB of 8.0 GiB).'),
            watch.Reading('temperature', 'temperature', 'CPU', 'ok', 'The processor is at 52 °C.'), watch.Reading('certificate', 'certificate', 'Cert', 'ok', 'The certificate expires in 58 days.')]
assert watch.facts(readings) == {'disk_pct': 61.0, 'disk_free': '12.0 GiB', 'memory_pct': 75.0, 'temperature': 52.0, 'certificate_days': 58}
assert watch.facts([])['disk_pct'] is None


# --- 7. The calls to WUD ----------------------------------------------------------------------------------------------------------------------
class Opener:
    def __init__(self, body=b'{}', error=None):
        self.requests, self.body, self.error = [], body, error

    def open(self, request, timeout=0):
        self.requests.append(request)
        if self.error:
            raise self.error
        return io.BytesIO(self.body)


opener = Opener(b'{"version": "9.7.0"}')
assert wud_api.app_version('wud:3000', 'u', 'p', opener) == '9.7.0' and opener.requests[0].full_url == 'http://wud:3000/api/app'
assert wud_api.app_version('wud:3000', 'u', 'p', Opener(error=OSError('x'))) is None
opener = Opener()
wud_api.run_update('wud:3000', 'u', 'PW-secret', 'abc123', opener)
request = opener.requests[0]
assert request.get_method() == 'POST' and request.full_url == 'http://wud:3000/api/containers/abc123/triggers/dockercompose/mel'
assert 'PW-secret' not in request.full_url
for bad in ('', 'a/b', 'x;y', '../x'):
    try:
        wud_api.run_update('wud:3000', 'u', 'p', bad, opener)
    except wud_api.WudError:
        pass
    else:
        raise AssertionError(bad)
import urllib.error
try:
    wud_api.run_update('wud:3000', 'u', 'p', 'abc', Opener(error=urllib.error.HTTPError('u', 500, 'x', {}, None)))
except wud_api.WudError as error:
    assert 'HTTP 500' in str(error)
assert wud_api.rows([{'updateAvailable': True, 'name': 'mlsk-mailpit', 'displayName': 'Mailpit', 'id': 'c1', 'image': {'tag': {'value': '1'}},
                      'updateKind': {'kind': 'tag', 'semverDiff': 'minor', 'localValue': '1.0', 'remoteValue': '1.1'}}])[0]['id'] == 'c1'

# --- 8. labctl: commands, units, rotate, uninstall, doctor, selftest --------------------------------------------------------------------------------------------
from cli import base as cli_base
from cli import diagnostics as cli_diagnostics
from cli import kuma as cli_kuma
from cli import main as cli_main
from cli import services as cli_services
from cli import telegram as cli_telegram
import backup_manager
import subprocess
import telegram_setup
import notifications
import selftest

assert 'ExecStart=/usr/local/bin/mlsk internal telegram-bot' in cli_telegram.TELEGRAM_UNIT
for line in ('NoNewPrivileges=true', 'PrivateTmp=true', 'ProtectSystem=full', 'Restart=always'):
    assert line in cli_telegram.TELEGRAM_UNIT, line
assert 'ProtectHome' not in cli_telegram.TELEGRAM_UNIT.split('# ')[0] and cli_telegram.UNIT_TELEGRAM.name == 'melsankel-telegram.service'
help_out = io.StringIO()
with contextlib.redirect_stdout(help_out):
    cli_main.help_all()
for row in ('mlsk telegram setup', 'sudo mlsk telegram rotate', 'sudo mlsk telegram bot enable|disable', 'sudo mlsk telegram bot actions enable|disable', 'mlsk telegram bot status'):
    assert row in help_out.getvalue(), row
assert 'telegram-setup' not in help_out.getvalue() and 'telegram-bot' not in help_out.getvalue()

with tempfile.TemporaryDirectory(prefix='melsankel-tg-') as temp:
    scratch = Path(temp)
    (scratch / '_lab').mkdir()
    (scratch / 'wud').mkdir()
    record = {'token': '123456:ABC-def', 'chat_id': 42, 'user_id': 42}
    (scratch / '_lab/telegram.json').write_text(json.dumps(record))
    with patch.object(cli_base, 'ROOT', scratch), patch.object(notifications, 'root', return_value=scratch), patch.object(cli_base, 'require_root'):
        assert cli_telegram.telegram_owner() == record
        (scratch / '_lab/telegram.json').write_text(json.dumps({'token': '1:a', 'chat_id': 42}))
        assert cli_telegram.telegram_owner() is None, 'a connection without a user id is not an owner'
        (scratch / '_lab/telegram.json').write_text(json.dumps(record))

        # bot enable / actions / disable
        calls, written = [], []
        with patch.object(cli_base, 'run', side_effect=lambda args, **k: calls.append(list(args))), patch.object(cli_telegram, '_telegram_unit_write', side_effect=lambda: written.append(1)), \
                patch.object(telegram_setup, 'service_installed', return_value=True), patch.object(telegram_setup, 'service_control', side_effect=lambda a: calls.append(['control', a]) or True), \
                patch.object(telegram_setup, 'service_active', return_value=True), patch.object(telegram_setup, 'service_off', side_effect=lambda: calls.append(['off'])), \
                patch.object(notifications, 'telegram_request', return_value=True) as request, contextlib.redirect_stdout(io.StringIO()) as out, \
                patch('subprocess.run', side_effect=lambda args, **k: calls.append(list(args)) or subprocess.CompletedProcess(args, 0, '', '')):
            cli_telegram.telegram_bot_command(['enable'])
            assert written == [1] and bot.settings(scratch) == {'enabled': True, 'actions': False, 'danger': False}
            assert ['systemctl', 'enable', 'melsankel-telegram.service'] in calls and ['control', 'restart'] in calls and any(x[0][1] == 'setMyCommands' for x in request.call_args_list)
            assert out.getvalue().endswith('The Telegram bot is on. Send /help to it.\n  Turn on actions with:\n\n    sudo mlsk telegram bot actions enable\n'), out.getvalue()
            calls.clear()
            for switch, state in (('actions', 'enable'), ('danger', 'enable'), ('danger', 'disable')):
                cli_telegram.telegram_bot_command([switch, state])
            assert bot.settings(scratch) == {'enabled': True, 'actions': True, 'danger': False}
            assert ['control', 'restart'] not in calls, 'a running bot reads its settings itself: no restart that systemd could refuse'
            cli_telegram.telegram_bot_command(['actions', 'disable'])
            assert bot.settings(scratch)['actions'] is False
            cli_telegram.telegram_bot_command(['disable'])
            assert bot.settings(scratch)['enabled'] is False and ['off'] in calls
            # The same switch once more changes nothing and says so. A bot that stopped is still started.
            def again(*command, running=True):
                calls.clear()
                with patch.object(telegram_setup, 'service_active', return_value=running), contextlib.redirect_stdout(io.StringIO()) as shown:
                    cli_telegram.telegram_bot_command(list(command))
                return shown.getvalue().replace('[i]', 'i'), bool(calls)
            assert again('disable', running=False) == ('  i The Telegram bot was off already.\n', False), again('disable', running=False)
            bot.save_settings(scratch, {'enabled': True, 'actions': True, 'danger': False})
            for command, text in ((('enable',), 'The Telegram bot is on already. Send /help to it.'), (('actions', 'enable'), 'Actions through the bot are on already.'),
                                  (('danger', 'disable'), 'Dangerous actions through the bot were off already.')):
                assert again(*command) == (f'  i {text}\n', False), (command, again(*command))
            assert 'already' not in again('enable', running=False)[0] and again('actions', 'enable', running=False)[1]
            bot.save_settings(scratch, {'enabled': True, 'actions': False, 'danger': True})
            assert 'were off already' in again('actions', 'disable')[0] and 'Dangerous actions through the bot are on already.' in again('danger', 'enable')[0]
            for wrong in (['actions'], ['actions', 'maybe'], ['enable', 'now'], []):
                try:
                    with contextlib.redirect_stderr(io.StringIO()):
                        cli_telegram.telegram_bot_command(wrong)
                except SystemExit as error:
                    assert error.code == 1, wrong
                else:
                    raise AssertionError(wrong)
        # A bot that does not start is said, and never called a success
        for command in (['enable'], ['actions', 'enable'], ['danger', 'enable']):
            bot.save_settings(scratch, {'enabled': True, 'actions': False})
            with patch.object(cli_telegram, '_telegram_unit_write'), patch.object(cli_telegram, 'quiet'), patch.object(telegram_setup, 'service_active', return_value=False), \
                    patch.object(telegram_setup, 'service_control', return_value=False), contextlib.redirect_stdout(io.StringIO()) as out:
                try:
                    cli_telegram.telegram_bot_command(command)
                except SystemExit as error:
                    assert error.code == 1
                else:
                    raise AssertionError(command)
            assert 'The bot does not run. See why with:\n\n    sudo journalctl -n 30 -u melsankel-telegram.service\n' in out.getvalue() and 'The Telegram bot is on' not in out.getvalue(), out.getvalue()
        # `mlsk telegram setup` needs sudo only while the bot really runs: the file of the service stays when the bot is off
        for active, stopped in ((True, True), (False, False)):
            with patch.object(telegram_setup, 'service_installed', return_value=True), patch.object(telegram_setup, 'service_active', return_value=active), \
                    patch.object(cli_telegram.os, 'geteuid', return_value=1000), patch.object(notifications, 'setup_telegram', return_value=True) as connect, \
                    patch.object(cli_services, 'is_running', return_value=False), patch.object(notifications, 'bot_hint'), \
                    contextlib.redirect_stderr(io.StringIO()) as err, contextlib.redirect_stdout(io.StringIO()):
                try:
                    cli_telegram.telegram_connect()
                except SystemExit:
                    pass
            assert (connect.call_count == 0) is stopped and ('it needs sudo' in err.getvalue()) is stopped
        # systemd counts the starts: the count is cleared first, and its words stay off the screen
        seen = []
        def systemctl(args, **options):
            seen.append((args[1], options.get('capture_output', False)))
            return subprocess.CompletedProcess(args, 0)
        assert telegram_setup.service_control('restart', systemctl) is True and telegram_setup.service_control('stop', systemctl) is True
        assert seen == [('reset-failed', True), ('restart', True), ('is-active', True), ('stop', True)], seen
        # Switched off after a start that failed: the mark of the failure goes too, or `mlsk watch` reports a bot that is off
        seen.clear()
        telegram_setup.service_off(systemctl)
        assert seen == [('disable', True), ('reset-failed', True)], seen
        assert telegram_setup.service_control('start', lambda args, **_: subprocess.CompletedProcess(args, 1)) is False
        with patch.object(telegram_setup, 'service_installed', return_value=True), patch.object(telegram_setup, 'service_active', return_value=False), contextlib.redirect_stdout(io.StringIO()) as out:
            bot.save_settings(scratch, {'enabled': True, 'actions': True})
            cli_telegram.telegram_bot_command(['status'])
            assert 'The bot is on, but it does not run.' in out.getvalue() and 'sudo mlsk telegram bot enable' in out.getvalue()
            with patch.object(notifications, 'channel', return_value='telegram'):
                assert ('WARNING', 'Telegram bot') in [row[:2] for row in cli_diagnostics._messages_part().rows]
        bot.save_settings(scratch, {'enabled': False, 'actions': False})
        with patch.object(notifications, 'channel', return_value='telegram'):
            assert 'Telegram bot' not in str(cli_diagnostics._messages_part().rows), 'a bot that is off is not a fault'

        # `mlsk telegram setup` with another bot: every sender gets it, and what fails keeps the old one and is said with the way on
        def connected(old, new, *, running=('wud', 'uptime-kuma'), kuma_error=None, enabled=True, done=True):
            steps, records = [], [old, new]
            (scratch / 'wud/notifications.env').write_text("WUD_TRIGGER_TELEGRAM_MEL_BOTTOKEN='1:a'\nWUD_TRIGGER_TELEGRAM_MEL_CHATID='5'\nWUD_TRIGGER_NTFY_MEL_URL='http://ntfy'\n")
            bot.save_settings(scratch, {'enabled': enabled, 'actions': False})

            def channels(replace=(), announce=True):
                steps.append(('kuma', tuple(replace), announce))
                if kuma_error:
                    raise RuntimeError(kuma_error)
            import phase_state
            with patch.object(notifications, 'telegram_record', side_effect=lambda: records.pop(0) if len(records) > 1 else records[0]), \
                    patch.object(notifications, 'setup_telegram', return_value=done), patch.object(phase_state, 'is_done', return_value=True), \
                    patch.object(cli_services, 'is_running', side_effect=lambda slug: slug in running), patch.object(cli_kuma, 'kuma_channels', side_effect=channels), patch.object(notifications, 'configure_wud'), \
                    patch.object(cli_base, 'compose', side_effect=lambda *a, **k: steps.append(a)), patch.object(telegram_setup, 'service_installed', return_value=True), \
                    patch.object(telegram_setup, 'service_active', return_value=True), patch.object(cli_telegram.os, 'geteuid', return_value=0), \
                    patch.dict('os.environ', {'COLUMNS': '80', 'LC_ALL': 'C.UTF-8', 'MLSK_PHASE': ''}), patch.object(notifications.os, 'chown'), contextlib.redirect_stdout(io.StringIO()) as out:
                try:
                    cli_telegram.telegram_connect()
                except SystemExit as ended:
                    code = ended.code
            assert '\n\n\n' not in out.getvalue(), out.getvalue()
            return code, out.getvalue(), steps, notifications.read_env(scratch / 'wud/notifications.env')
        one, other = {'token': '1:a', 'chat_id': 5, 'user_id': 5}, {'token': '2:b', 'chat_id': 6, 'user_id': 6}
        code, out, steps, env = connected(one, other)
        assert code == 0 and steps == [('wud', 'up', '-d', '--pull', 'never'), ('kuma', ('melSanKel Telegram',), False)], steps
        assert (env['WUD_TRIGGER_TELEGRAM_MEL_BOTTOKEN'], env['WUD_TRIGGER_TELEGRAM_MEL_CHATID'], env['WUD_TRIGGER_NTFY_MEL_URL']) == ('2:b', '6', 'http://ntfy')
        assert "  ✓ What's Up Docker, Uptime Kuma and the bot use it\n\n  The old bot gets no more messages." in out and '/deletebot' in out, out
        assert 'The old bot' not in connected(one, dict(one, token='1:c'))[1], 'a new token of the same bot'
        code, out, steps, env = connected(one, dict(one))
        assert steps[-1] == ('kuma', ('melSanKel Telegram',), True) and 'use it' not in out and 'old bot' not in out, 'the same bot is only set once more'
        _, out, _, _ = connected(one, other, kuma_error='the login was refused.')
        assert '  ! Uptime Kuma keeps the old bot: the login was refused.\n\n  Try again with:\n\n    sudo mlsk telegram setup\n' in out and "What's Up Docker and the bot use it" in out, out
        assert '/deletebot' not in out, 'not while Uptime Kuma still sends through it'
        _, out, _, _ = connected(one, other, running=('wud',), enabled=False)
        assert '  ! Uptime Kuma is not running, so it keeps the old bot.\n\n  Try again with:\n\n    mlsk start uptime-kuma\n    sudo mlsk telegram setup\n' in out, out
        code, out, steps, _ = connected(one, one, done=False)
        assert code == 3 and steps == [] and out.endswith('Try again with:\n\n    sudo mlsk telegram setup\n'), out

        # Telegram that is connected later, on a server that was installed with ntfy only: the other two senders use it as well
        import setup_config
        (scratch / 'wud/notifications.env').write_text("WUD_TRIGGER_NTFY_MEL_URL='http://ntfy'\nWUD_LOG_LEVEL='debug'\n")
        (scratch / '_lab/telegram.json').unlink()
        (scratch / 'ntfy').mkdir(exist_ok=True)
        (scratch / 'ntfy/.env').write_text('NTFY_PUBLISHER_TOKEN="tk_x"\n')
        (scratch / 'autokuma').mkdir(exist_ok=True)
        (scratch / 'autokuma/.env').write_text('AUTOKUMA__KUMA__USERNAME="someone"\nAUTOKUMA__KUMA__PASSWORD="x"\n')
        only_ntfy = sample_config()
        only_ntfy['notifications'] = {'channel': 'ntfy'}
        setup_config.save(scratch / 'private/config.toml', only_ntfy)
        given, started = [], []

        def connect():
            notifications.save_telegram(dict(record))
            notifications.enable_telegram_channel()
            return True
        import phase_state
        bot.save_settings(scratch, {'enabled': False, 'actions': False})
        with patch.dict('os.environ', {'MLSK_CONFIG': str(scratch / 'private/config.toml'), 'COLUMNS': '80', 'LC_ALL': 'C.UTF-8', 'MLSK_PHASE': ''}), \
                patch.object(cli_kuma.catalogue, 'CHANNEL', 'ntfy'), patch.object(notifications, 'setup_telegram', side_effect=connect), patch.object(phase_state, 'is_done', return_value=True), \
                patch.object(cli_services, 'is_running', return_value=True), patch.object(cli_base, 'compose', side_effect=lambda *a, **k: started.append(a)), \
                patch.object(telegram_setup, 'service_installed', return_value=False), patch.object(cli_telegram.os, 'geteuid', return_value=1000), \
                patch.object(cli_kuma.kuma_api, 'configure', side_effect=lambda *a, replace=(): given.extend(a[4]) or {'added': [n['name'] for n in a[4]], 'existing': []}), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            try:
                cli_telegram.telegram_connect()
            except SystemExit as ended:
                assert ended.code == 0
        env = notifications.read_env(scratch / 'wud/notifications.env')
        assert sorted(n['name'] for n in given) == ['melSanKel Telegram', 'melSanKel ntfy'], given
        assert env['WUD_TRIGGER_TELEGRAM_MEL_BOTTOKEN'] == record['token'] and env['WUD_LOG_LEVEL'] == 'debug' and ('wud', 'up', '-d', '--pull', 'never') in started
        assert "  ✓ What's Up Docker and Uptime Kuma use it\n" in out.getvalue() and 'old bot' not in out.getvalue(), out.getvalue()

        # rotate: four places, same bot only, nothing changes on a wrong token
        bot.save_settings(scratch, {'enabled': True, 'actions': False})
        (scratch / 'wud/notifications.env').write_text("WUD_TRIGGER_TELEGRAM_MEL_BOTTOKEN='123456:ABC-def'\nWUD_TRIGGER_NTFY_MEL_URL='http://ntfy'\n")
        steps = []
        with patch.object(cli_telegram, 'ask', side_effect=['999999:WRONG', 'nonsense', EOFError()]), patch.object(notifications, 'telegram_request', return_value=True), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            try:
                cli_telegram.telegram_rotate()
            except EOFError:
                pass
        assert 'belongs to another bot' in out.getvalue() and 'That is not a bot token.' in out.getvalue(), 'a wrong token is asked for again in the same place'
        assert json.loads((scratch / '_lab/telegram.json').read_text())['token'] == '123456:ABC-def', 'a different bot changes nothing'
        with patch.object(cli_telegram, 'ask', return_value='123456:NEW-token'), patch.object(notifications, 'telegram_request', return_value={'id': 123456, 'username': 'b'}), \
                patch.object(cli_services, 'is_running', return_value=True), patch.object(cli_base, 'compose', side_effect=lambda *a, **k: steps.append(('compose',) + a)), \
                patch.object(cli_kuma, 'kuma_channels', side_effect=lambda replace=(), announce=True: steps.append(('kuma', tuple(replace)))), patch.object(notifications, 'configure_wud'), \
                patch.object(telegram_setup, 'service_installed', return_value=True), patch.object(telegram_setup, 'service_control', side_effect=lambda a: steps.append(('bot', a)) or True), \
                contextlib.redirect_stdout(io.StringIO()) as shown:
            cli_telegram.telegram_rotate()
        assert json.loads((scratch / '_lab/telegram.json').read_text()) == dict(record, token='123456:NEW-token')
        assert 'NEW-token' in (scratch / 'wud/notifications.env').read_text() and 'ABC-def' not in (scratch / 'wud/notifications.env').read_text()
        assert "WUD_TRIGGER_NTFY_MEL_URL='http://ntfy'" in (scratch / 'wud/notifications.env').read_text()
        assert ('compose', 'wud', 'up', '-d', '--pull', 'never') in steps and ('kuma', ('melSanKel Telegram',)) in steps and ('bot', 'restart') in steps
        assert "What's Up Docker, Uptime Kuma and the bot use it" in shown.getvalue(), shown.getvalue()
        assert 'NEW-token' not in shown.getvalue() and 'ABC-def' not in shown.getvalue()
        assert (scratch / '_lab/telegram.json').stat().st_mode & 0o777 == 0o600

        # the real device pieces that need no Docker
        with patch.object(notifications, 'channel', return_value='ntfy'):
            system = cli_telegram.BotSystem()
        (scratch / '_lab/backup-result.json').write_text(json.dumps({'last_success': {'local': __import__('time').time() - 7200}, 'stopped_s': 240}))
        assert 7100 < system._backup_age() < 7300
        # the result, not what a terminal shows below it: an address, or the command for the next step
        opened = '  ✓ Vaultwarden accepts new accounts until 19:16 (1 hour)\n\n  Open:\n\n    https://vault.example.org\n\n  To close it now:\n\n    mlsk vault signups close\n'
        assert system._result_line(opened, True) == 'Vaultwarden accepts new accounts until 19:16 (1 hour)'
        assert system._result_line(opened.replace('✓', '[OK]'), True) == 'Vaultwarden accepts new accounts until 19:16 (1 hour)'
        assert system._result_line('  [X] Vaultwarden is not running. Start it with:\n\n    mlsk start vaultwarden\n', False) == 'Vaultwarden is not running. Start it with: mlsk start vaultwarden'
        assert system._result_line('x\n\x1b[31mERROR:\x1b[0m  it failed \n', False) == 'ERROR:  it failed'
        with patch.object(subprocess, 'run', side_effect=OSError('x')):
            assert system._mlsk(['backup', 'now'], 5) == (False, 'OSError')

    # busy follows the real lock
    with patch.object(backup_manager, 'operation_lock', side_effect=RuntimeError('Another melSanKel maintenance operation is running.')):
        assert cli_telegram.BotSystem.busy(object()) is True
    with patch.object(backup_manager, 'operation_lock', return_value=contextlib.nullcontext()):
        assert cli_telegram.BotSystem.busy(object()) is False

# uninstall: a bot made by the installation is stopped and its unit file is journaled
import uninstall
events = [{'kind': 'file_before', 'path': '/etc/systemd/system/melsankel-telegram.service', 'existed': False}]
assert uninstall._telegram_created(events) is True
assert uninstall._telegram_created([{'kind': 'file_before', 'path': '/etc/systemd/system/melsankel-telegram.service', 'existed': True}]) is False
assert uninstall._telegram_created([]) is False

# selftest
with tempfile.TemporaryDirectory(prefix='melsankel-tg-') as temp:
    stacks = Path(temp)
    (stacks / '_lab').mkdir()
    ctx = selftest.Context(sample_config(), stacks, run=lambda args, **k: (0, ''))
    assert selftest.telegram_bot_check(ctx).status == 'SKIPPED'
    bot.save_settings(stacks, {'enabled': True, 'actions': False})
    assert selftest.telegram_bot_check(ctx).status == 'PASS' and 'actions off' in selftest.telegram_bot_check(ctx).detail
    ctx = selftest.Context(sample_config(), stacks, run=lambda args, **k: (3, ''))
    result = selftest.telegram_bot_check(ctx)
    assert result.status == 'FAIL' and 'systemctl status melsankel-telegram.service' in result.detail

# the installation uses the new command name and the old one is gone
sources = ''.join(p.read_text() for p in [*(ROOT / 'src').glob('*.py'), *(ROOT / 'scripts').glob('*.sh')])
assert 'telegram-setup' not in sources and 'phase telegram-connected mlsk telegram setup' in (ROOT / 'scripts/continue.sh').read_text()

print('TELEGRAM OK: one-time code, rotate, bot commands and buttons, loop, WUD self-update notice, units, uninstall, selftest')
