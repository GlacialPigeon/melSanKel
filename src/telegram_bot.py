#!/usr/bin/env python3
"""The Telegram bot of melSanKel (21, 42).

A system service on the device (`melsankel-telegram.service`, not a container: during a backup the containers
are stopped, the bot must still answer). It asks Telegram for news (long polling, outgoing connections only; no
port, no webhook) and answers one person: the user id saved when Telegram was connected. Everybody else is ignored
without an answer.

* Reading commands work whenever the bot is on. Actions (`/backup_now`, `/restart`, `/update`, ...) are off until
  `mlsk telegram bot actions enable`, always ask first with buttons, and the button belongs to this action,
  this person and the next 60 seconds. Dangerous actions (`/reboot`, stopping Pi-hole ...) need `danger enable` as
  well and ask twice. The commands are the files of `src/bot_commands/`; nothing else can be started.
* One list of commands (`COMMANDS`, made from those files) makes the menu in Telegram, `/help` and the dispatch,
  so they cannot differ.
* All that touches the device goes through `System`, so the rules are checked offline with a fake one.
"""
from __future__ import annotations

import difflib
import json
import os
import re
import secrets
import string
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

import bot_text
import history_settings
import plugins
from bot_text import ACTIONS_OFF, DANGER_OFF, Proposal, ago, esc  # noqa: F401  (the bot's tests and commands use these names)

CODE_SECONDS = 60          # a button works for one minute (21.3)
RATE_PER_MINUTE = 30       # commands per minute (21.3); Telegram itself allows about one message a second per chat
RESULT_TRIES, RESULT_PAUSE = 6, 10  # the result of an action is sent again for about a minute when Telegram does not answer
POLL_SECONDS = 20          # one long poll
SETTINGS_FILE = '_lab/telegram-bot.json'
SETTINGS_VERSION = 1
COMMAND_NAME = re.compile(r'[a-z0-9_]{1,32}')
SERVICE_LIMIT = 48         # buttons per list


@dataclass(frozen=True)
class Command:
    name: str
    description: str
    kind: str  # 'read', 'action' or 'danger'
    module: object = None


def load_commands() -> tuple:
    """The commands: one per file in src/bot_commands/. Telegram wants lower case letters, digits and underscore, up to 32."""
    found = []
    for module in plugins.load('bot_commands'):
        if not COMMAND_NAME.fullmatch(module.ID):
            raise plugins.PluginError(f"bot command '{module.ID}': the name must be lower case letters, digits and underscore")
        if module.KIND not in KINDS:
            raise plugins.PluginError(f"bot command '{module.ID}': KIND must be one of {', '.join(KINDS)}")
        if module.KIND != 'read' and not (hasattr(module, 'confirm') and hasattr(module, 'execute')) and not hasattr(module, 'immediate'):
            pass  # an action may answer for itself in `run`; the contract test checks what it declares
        found.append(Command(module.ID, module.DESCRIPTION, module.KIND, module))
    return tuple(found)


def split_command(word: str, handlers) -> tuple[str, str]:
    """(`signups`, `1h`) from `signups_1h`: the longest command that takes a value (TAKES_VALUE) and the rest of the word.
    A word that is a command itself, such as `backup_now`, stays whole; so does one that nobody knows."""
    if word not in handlers:
        for name in sorted(handlers, key=len, reverse=True):
            if word.startswith(name + '_') and getattr(handlers[name], 'TAKES_VALUE', False):
                return name, word[len(name) + 1:].replace('_', ' ').strip()
    return word, ''


KINDS = ('read', 'action', 'danger')
COMMANDS = load_commands()


def menu(actions: bool, danger: bool = False) -> list[dict]:
    """What `setMyCommands` shows: actions only while they are on, dangerous ones only while both switches are on (42.1)."""
    return [{'command': c.name, 'description': c.description} for c in COMMANDS
            if c.kind == 'read' or (actions and (c.kind == 'action' or (c.kind == 'danger' and danger)))]


# --- the device -------------------------------------------------------------------------------------------------------------------------

class System:
    """What the bot asks of the device. The real one is BotSystem in cli/telegram.py; tests use a fake."""

    def core_services(self) -> list[tuple[str, str]]:
        """[(slug, name)] of the core services."""
        raise NotImplementedError

    def services(self) -> list[tuple[str, str]]:
        """[(name, state)]."""
        raise NotImplementedError

    def status(self) -> dict:
        """services_running, services_total, disk_pct, disk_free, memory_pct, temperature, certificate_days, alerts (list),
        last_run, last_sent (epoch or None), backup_age (seconds or None), backup_running (bool)."""
        raise NotImplementedError

    def backup_info(self) -> dict:
        """age (seconds or None), targets (text), pause (text), running (bool)."""
        raise NotImplementedError

    def updates(self) -> list[dict]:
        """Rows of wud_api.rows with `id` and `self` (this is What's Up Docker itself)."""
        raise NotImplementedError

    def check_updates(self) -> list[dict]:
        """Ask What's Up Docker to look for new versions now, then the rows like `updates()`. Raises RuntimeError with a readable reason."""
        raise NotImplementedError

    def watch_report(self) -> list[tuple[str, str, str]]:
        """[(label, state, detail)] of every host check that ran now (ok, warning, critical, info). Nothing is saved or sent."""
        raise NotImplementedError

    def logs(self, slug: str) -> tuple[str, bool]:
        """(the end of the log without secrets, was it cut)."""
        raise NotImplementedError

    def apps(self) -> list[dict]:
        """[{slug, name, kind ('core' or 'user'), state, url, deployment, backup}] of the core services and the user apps."""
        raise NotImplementedError

    def net(self) -> dict:
        """ip, domain, tailscale (state text), tailscale_ips (list)."""
        raise NotImplementedError

    def backup_sizes(self) -> list[tuple[str, int, int]]:
        """[(who, bytes, seconds away)] of the last backup, the core first."""
        raise NotImplementedError

    def history(self) -> list[dict]:
        """Rows of notify_history.read: time, level, channel, result, title; newest first."""
        raise NotImplementedError

    def dns(self) -> dict:
        """total, blocked, percent, clients, blocklist (Pi-hole). Raises RuntimeError with a readable reason."""
        raise NotImplementedError

    def blocking(self) -> dict:
        """Pi-hole: {'on': bool, 'left': seconds until it changes by itself, or None}. Raises RuntimeError with a readable reason."""
        raise NotImplementedError

    def set_blocking(self, on: bool, seconds=None) -> None:
        """Turn the blocking on, or off for so many seconds. Raises RuntimeError with a readable reason."""
        raise NotImplementedError

    def recent_blocked(self) -> list[str]:
        """The names that Pi-hole blocked last, each once. Raises RuntimeError with a readable reason."""
        raise NotImplementedError

    def allow_domain(self, domain: str) -> bool:
        """False when it was allowed already. Raises RuntimeError with a readable reason."""
        raise NotImplementedError

    def signups_until(self):
        """None while Vaultwarden accepts no new accounts, otherwise the end as an epoch (0: open without an end)."""
        raise NotImplementedError

    def mute_state(self) -> dict | None:
        """{'until', 'all'} while messages are muted, else None."""
        raise NotImplementedError

    def set_mute(self, seconds: int, everything: bool) -> None:
        raise NotImplementedError

    def clear_mute(self) -> None:
        raise NotImplementedError

    def run_start(self, slug: str) -> tuple[bool, str]:
        raise NotImplementedError

    def run_stop(self, slug: str) -> tuple[bool, str]:
        raise NotImplementedError

    def run_selftest(self) -> tuple[bool, str]:
        raise NotImplementedError

    def run_reboot(self) -> tuple[bool, str]:
        raise NotImplementedError

    def cancel_reboot(self) -> tuple[bool, str]:
        """Cancel a restart or a shutdown that is waiting. (True, text) when one was cancelled, (False, text) when none was."""
        raise NotImplementedError

    def open_signups(self, minutes: int) -> tuple[bool, str]:
        raise NotImplementedError

    def close_signups(self) -> tuple[bool, str]:
        raise NotImplementedError

    def busy(self) -> bool:
        """True while a backup or another maintenance operation holds the lock (21.3)."""
        raise NotImplementedError

    def run_backup(self) -> tuple[bool, str]:
        raise NotImplementedError

    def run_restart(self, slug: str) -> tuple[bool, str]:
        raise NotImplementedError

    def run_update(self, row: dict) -> tuple[bool, str]:
        raise NotImplementedError


# --- settings (written by `mlsk telegram bot ...`) ---------------------------------------------------------------------------

def settings(root) -> dict:
    """{'enabled', 'actions', 'danger'}; a missing or damaged file means off."""
    try:
        data = json.loads((Path(root) / SETTINGS_FILE).read_text())
        if data.get('version') == SETTINGS_VERSION:
            return {'enabled': bool(data.get('enabled')), 'actions': bool(data.get('actions')), 'danger': bool(data.get('danger'))}
    except (OSError, ValueError, AttributeError):
        pass
    return {'enabled': False, 'actions': False, 'danger': False}


def save_settings(root, values: dict) -> None:
    """Written by root, readable by everybody: there is no secret in it, and `mlsk telegram bot status` and `mlsk doctor` run
    without sudo (an unreadable file would look like a bot that is off)."""
    target, before = Path(root) / SETTINGS_FILE, settings(root)
    text = json.dumps({'version': SETTINGS_VERSION, 'enabled': bool(values['enabled']), 'actions': bool(values['actions']), 'danger': bool(values.get('danger'))}, indent=2) + '\n'
    temporary = target.with_name('.' + target.name + '.tmp')
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o644)
    with os.fdopen(fd, 'w') as stream:
        os.fchmod(stream.fileno(), 0o644)
        stream.write(text)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, target)
    history_settings.bot(root, before, values)


# --- Telegram ---------------------------------------------------------------------------------------------------------------------

class Api:
    """The few Telegram calls the bot makes. `request(token, method, data)` is notifications.telegram_request."""

    def __init__(self, token, request):
        self.token, self.request = token, request

    def get_updates(self, offset, seconds):
        data = {'timeout': seconds, 'allowed_updates': ['message', 'callback_query']}
        if offset is not None:
            data['offset'] = offset
        return self.request(self.token, 'getUpdates', data)

    def send(self, chat_id, text, buttons=None):
        data = {'chat_id': chat_id, 'text': text[:4096], 'parse_mode': 'HTML', 'disable_web_page_preview': True}
        if buttons:
            data['reply_markup'] = {'inline_keyboard': buttons}
        return self.request(self.token, 'sendMessage', data)['message_id']

    def edit(self, chat_id, message_id, text, buttons=None):
        data = {'chat_id': chat_id, 'message_id': message_id, 'text': text[:4096], 'parse_mode': 'HTML',
                'disable_web_page_preview': True, 'reply_markup': {'inline_keyboard': buttons or []}}
        self.request(self.token, 'editMessageText', data)

    def answer(self, callback_id, text=''):
        self.request(self.token, 'answerCallbackQuery', {'callback_query_id': callback_id, 'text': text[:200]})

    def set_commands(self, commands):
        self.request(self.token, 'setMyCommands', {'commands': commands})


# --- the bot ----------------------------------------------------------------------------------------------------------------------

def reason(error):
    """What the log says about a failure: the kind and, for a failed Telegram call, its text (it never holds the token)."""
    kind = type(error).__name__
    return f'{kind}: {error}' if isinstance(error, RuntimeError) and str(error) else kind


def _thread(function):
    threading.Thread(target=function, daemon=True).start()


class Bot:
    def __init__(self, api, system, owner, *, actions=False, danger=False, clock=time.time, log=print, spawn=_thread, rng=secrets):
        self.api, self.system, self.owner = api, system, owner
        self.actions, self.danger, self.clock, self.log, self.spawn, self.rng = actions, danger, clock, log, spawn, rng
        self.pending = {}
        self.calls = deque()
        self.limited_at = 0.0
        self.pause = time.sleep
        self.working = False  # or the action that runs now, for example 'restart since 16:21'
        self.commands = COMMANDS
        self.handlers = {c.name: c.module for c in COMMANDS}
        self.esc = esc

    # --- who may talk -------------------------------------------------------------------------------------------------------------
    def allowed(self, sender, chat):
        return (sender.get('id') == self.owner['user_id'] and chat.get('id') == self.owner['chat_id']
                and chat.get('type') == 'private' and not sender.get('is_bot'))

    def within_limit(self):
        now = self.clock()
        while self.calls and now - self.calls[0] > 60:
            self.calls.popleft()
        if len(self.calls) >= RATE_PER_MINUTE:
            return False
        self.calls.append(now)
        return True

    def gate(self, kind):
        """None when a command of this kind may run, else the text that says what to switch on."""
        if kind == 'read':
            return None
        if not self.actions:
            return ACTIONS_OFF
        if kind == 'danger' and not self.danger:
            return DANGER_OFF
        return None

    # --- one update ---------------------------------------------------------------------------------------------------------------
    def handle(self, update):
        message, callback = update.get('message'), update.get('callback_query')
        if message:
            if not self.allowed(message.get('from') or {}, message.get('chat') or {}):
                return  # strangers get no answer, not even an error (21.2)
            self._limited(lambda: self._message(message), message['chat']['id'])
        elif callback:
            chat = (callback.get('message') or {}).get('chat') or {}
            if not self.allowed(callback.get('from') or {}, chat):
                return
            self._limited(lambda: self._callback(callback), chat['id'], callback)

    def _limited(self, run, chat_id, callback=None):
        if self.within_limit():
            run()
            return
        if callback:
            self.api.answer(callback['id'], 'Too many commands')
        if self.clock() - self.limited_at > 60:
            self.limited_at = self.clock()
            self._send(chat_id, 'That was too much at once. Try again in a minute.')

    def _send(self, chat_id, text, buttons=None):
        self.api.send(chat_id, bot_text.copyable(text), buttons)

    def _edit(self, chat_id, message_id, text, buttons=None):
        self.api.edit(chat_id, message_id, bot_text.copyable(text), buttons)

    def say(self, chat_id, text, buttons=None):
        """Send a reply; a long one goes in several messages (the buttons belong to the last)."""
        pieces = bot_text.split_message(bot_text.copyable(text))
        for number, piece in enumerate(pieces):
            self._send(chat_id, piece, buttons if number == len(pieces) - 1 else None)

    def _message(self, message):
        chat_id, text = message['chat']['id'], (message.get('text') or '').strip()
        parts = text.split(None, 1)
        name = parts[0][1:].split('@', 1)[0].lower() if parts and parts[0].startswith('/') else ''
        name, value = split_command(name, self.handlers)
        argument = ' '.join([value, *parts[1:]]).strip()
        if name == 'start' and not argument:
            name = 'help'  # what Telegram sends when the chat with the bot is opened
        elif name == 'start':
            self._send(chat_id, 'To start a service: /start_service. All commands: /help')
            self.log('command start: renamed')
            return
        module = self.handlers.get(name)
        if module is None:
            self._send(chat_id, 'There is no such command. All commands: /help')
            self.log(f'command {name or "text"}: unknown')
            return
        closed = self.gate(module.KIND)
        if closed:
            self._send(chat_id, closed)
            self.log(f'command {name}: off')
            return
        try:
            reply = module.run(self, chat_id, argument)
        except Exception as error:  # one failed command must not stop the bot
            self.log(f'command {name}: failed ({reason(error)})')
            self._send(chat_id, 'That did not work. The reason is in the log of the bot, on the server:\njournalctl -u melsankel-telegram -n 20')
            return
        if reply:
            self.say(chat_id, reply)
        self.log(f'command {name}: done')

    # --- helpers for the command files --------------------------------------------------------------------------------------------
    @staticmethod
    def match(text, pairs):
        """The key of the pair that `text` names (its key, its name, or the key without `mlsk-`), else None."""
        plain = lambda value: re.sub(r'[-_\s]+', ' ', value.strip().lower())  # `/logs_uptime_kuma` means `uptime-kuma`
        wanted = plain(text)
        for key, name in pairs:
            if wanted in (plain(key), plain(name), plain(key).removeprefix('mlsk ')):
                return key
        return None

    @staticmethod
    def suggest(text, pairs):
        """The pair closest to a mistyped name, or None (5.4: "did you mean ...?")."""
        names = {}
        for key, name in pairs:
            for label in (key.lower().removeprefix('mlsk-'), name.lower()):
                names.setdefault(label, (key, name))
        close = difflib.get_close_matches(text.strip().lower(), list(names), n=1, cutoff=0.6)
        return names[close[0]] if close else None

    def resolve(self, chat_id, command, argument, pairs, unknown=None):
        """The key for a typed name. A mistyped name gets "Did you mean X?" with a button; returns None then."""
        key = self.match(argument, pairs)
        if key is not None:
            return key
        found = self.suggest(argument, pairs)
        text = (unknown or 'There is no such service.') + (f' Did you mean <b>{esc(found[1])}</b>?' if found else '' if unknown else f' Choose one: /{command}')
        self._send(chat_id, text, [[{'text': found[1], 'callback_data': f'pick:{command}:{found[0]}'}]] if found else None)
        return None

    def choose(self, chat_id, question, command, pairs, message_id=None):
        """One button per service. A press comes back as `pick:COMMAND:KEY` (21.3)."""
        buttons = [[{'text': name, 'callback_data': f'pick:{command}:{key}'}] for key, name in pairs[:SERVICE_LIMIT]]
        self._send(chat_id, question, buttons)
        return None

    def choose_and_propose(self, chat_id, command, question, pairs, argument, unknown=None):
        """For an action on one service: no name gives buttons, a name goes to the confirmation."""
        if not argument:
            return self.choose(chat_id, question, command, pairs)
        key = self.resolve(chat_id, command, argument, pairs, unknown)
        return None if key is None else self.propose(chat_id, command, key)

    def _code(self):
        return ''.join(self.rng.choice(string.ascii_lowercase + string.digits) for _ in range(10))

    def _busy(self, module):
        """Why an action has to wait: (text for the chat, text for the log), or None. The bot does one action at a time."""
        if not getattr(module, 'NEEDS_IDLE', True):
            return None
        if self.working:
            return f'The bot is still busy with /{self.working}.', f'still doing {self.working}'
        if self.system.busy():
            return 'A backup or other work is running on the server.', 'an operation on the server is running'
        return None

    def propose(self, chat_id, action, argument, step=1, message_id=None):
        """Show what an action will do with Confirm and Cancel; nothing happens before the button. Returns a text for the caller."""
        module = self.handlers[action]
        reason = self._busy(module)
        if reason:
            return reason[0] + ' Try again when it is done.'
        proposal = module.confirm(self, argument)
        if not isinstance(proposal, Proposal):
            return proposal or 'Nothing to do.'
        second = proposal.second is not None
        text = proposal.second if second and step == 2 else proposal.text
        code = self._code()
        self.pending[code] = {'action': action, 'argument': argument, 'step': step, 'second': second,
                              'expires': self.clock() + CODE_SECONDS, 'user': self.owner['user_id']}
        label = proposal.second_label if second and step == 2 else 'Confirm'
        buttons = [[{'text': label, 'callback_data': 'ok:' + code}, {'text': 'Cancel', 'callback_data': 'no:' + code}]]
        if message_id is None:
            self._send(chat_id, text, buttons)
        else:
            self._edit(chat_id, message_id, text, buttons)
        return None

    # --- buttons ------------------------------------------------------------------------------------------------------------------
    def _callback(self, callback):
        data, message = callback.get('data') or '', callback['message']
        chat_id, message_id = message['chat']['id'], message['message_id']
        kind, _, rest = data.partition(':')
        if kind == 'pick':
            self._pick(callback, chat_id, message_id, rest)
            return
        pending = self.pending.pop(rest, None) if kind in ('ok', 'no') else None
        if pending is None or self.clock() > pending['expires'] or pending['user'] != callback['from']['id']:
            self.api.answer(callback['id'], 'This button is too old')
            self._edit(chat_id, message_id, 'This button is too old. Send the command again.')
            self.log(f'button {kind}: expired')
            return
        if kind == 'no':
            self.api.answer(callback['id'], 'Cancelled')
            self._edit(chat_id, message_id, 'Cancelled, nothing was done.')
            self.log(f"{pending['action']}: cancelled")
            return
        closed = self.gate(self.handlers[pending['action']].KIND)
        if closed:
            self.api.answer(callback['id'])
            self._edit(chat_id, message_id, closed)
            return
        if pending['second'] and pending['step'] == 1:
            self.api.answer(callback['id'])
            reply = self.propose(chat_id, pending['action'], pending['argument'], step=2, message_id=message_id)
            if reply:
                self._edit(chat_id, message_id, reply)
            return
        self._try(lambda: self.api.answer(callback['id'], 'Started'))
        module = self.handlers[pending['action']]
        reason = self._busy(module)
        if reason:
            self._edit(chat_id, message_id, reason[0] + ' Nothing was started.')
            self.log(f"{pending['action']}: refused, {reason[1]}")
            return
        self.working = pending['action'] + ' since ' + time.strftime('%H:%M', time.localtime(self.clock()))
        # From here on nothing may leave `working` set: a connection that Telegram reset at this point once blocked every later
        # action until the bot was restarted. The person has confirmed, so a lost message does not stop the action.
        self._try(lambda: self._edit(chat_id, message_id, 'Working on it ...'))
        self.log(f"{pending['action']} {pending['argument']}: started")
        try:
            self.spawn(lambda: self._execute(chat_id, message_id, pending))
        except BaseException:
            self.working = False
            raise

    def _try(self, call, tries=1):
        """A message that must not stop the work when Telegram does not answer. True when it was delivered."""
        for left in range(tries - 1, -1, -1):
            try:
                call()
                return True
            except RuntimeError:
                if left:
                    self.pause(RESULT_PAUSE)
        return False

    def _pick(self, callback, chat_id, message_id, rest):
        """A button with a service name: a reading command runs, an action goes to its confirmation."""
        command, _, key = rest.partition(':')
        module = self.handlers.get(command)
        if module is None or self.gate(module.KIND):
            return
        self.api.answer(callback['id'])
        if module.KIND == 'read':
            reply = module.run(self, chat_id, key)
            if reply:
                self.say(chat_id, reply)
            return
        # What needs no confirmation, such as the end of a mute, is done at once.
        reply = module.run(self, chat_id, key) if key in getattr(module, 'AT_ONCE', ()) else self.propose(chat_id, command, key, message_id=message_id)
        if reply:
            self._edit(chat_id, message_id, reply)

    def _execute(self, chat_id, message_id, pending):
        try:
            ok, text = self.handlers[pending['action']].execute(self, pending['argument'])
        except Exception as error:
            ok, text = False, 'It did not work (' + type(error).__name__ + '). The reason is in the log of the bot.'
        finally:
            self.working = False
        stamp = time.strftime('%H:%M', time.localtime(self.clock()))
        first, _, rest = str(text).partition('\n')
        self._try(lambda: self._edit(chat_id, message_id, f"{'✅' if ok else '⚠️'} {esc(first.rstrip('.'))} ({stamp})" + (f'\n{esc(rest)}' if rest else '')), RESULT_TRIES)
        self.log(f"{pending['action']}: {'ok' if ok else 'failed'}")


# --- the loop of the service ------------------------------------------------------------------------------------------------------

def run(api, system, owner, read_settings, *, log=print, sleep=time.sleep, stop=lambda: False, clock=time.time, spawn=_thread):
    """Poll Telegram until `stop()`. A failing Telegram is written to the log once per outage (T7) and tried again
    with growing pauses; the settings are read every round, so `actions enable` needs no restart."""
    offset, failures, bot, shown = None, 0, None, None
    while not stop():
        values = read_settings()
        if not values['enabled']:
            sleep(5)
            continue
        if bot is None:
            bot = Bot(api, system, owner, actions=values['actions'], danger=values.get('danger', False), clock=clock, log=log, spawn=spawn)
        wanted = (values['actions'], values.get('danger', False))
        if shown != wanted:
            bot.actions, bot.danger = wanted
            try:
                api.set_commands(menu(*wanted))
                shown = wanted
            except RuntimeError:
                pass
        try:
            updates = api.get_updates(offset, POLL_SECONDS)
        except RuntimeError as error:
            wait = getattr(error, 'retry_after', None)  # Telegram's 429 says how long to wait
            if wait is not None:
                sleep(min(wait, 30))
                continue
            failures += 1
            if failures == 1:
                log('Telegram is not reachable. Trying again.')
            sleep(min(5 * failures, 60))
            continue
        if failures:
            log('Telegram is reachable again.')
            failures = 0
        for update in updates:
            offset = int(update['update_id']) + 1
            try:
                bot.handle(update)
            except Exception as error:  # a broken handler must not end the service
                log('update failed (' + reason(error) + ')')
