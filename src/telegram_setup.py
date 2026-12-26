#!/usr/bin/env python3
"""Connecting Telegram: `mlsk telegram setup` and `mlsk telegram rotate` (32, T2 to T5, T7).

The bot is linked to the owner with a one-time code: the installation shows
`https://t.me/<bot>?start=<code>`, the owner opens it and Telegram sends `/start <code>` to the bot. Only a
private chat that sends the right code, within ten minutes, becomes the owner (T2). There is no list of chats
to choose from, so a stranger who wrote to the bot before cannot be picked by mistake.

Everything that talks to Telegram goes through `request(token, method, data)` so the rules are checked
offline with a fake Telegram.
"""
from __future__ import annotations

import contextlib
import hmac
import re
import secrets
import string
import subprocess
import time
from pathlib import Path

SERVICE = 'melsankel-telegram.service'
SERVICE_FILE = Path('/etc/systemd/system/' + SERVICE)
CODE_SECONDS = 10 * 60          # a code is valid for ten minutes (T2)
POLL_SECONDS = 10               # one long poll
PATIENCE_SECONDS = 60           # how long Telegram may keep failing before the wait gives up
RETRY_SECONDS = 3
TRIES, TRY_AGAIN_SECONDS = 3, 2     # a call outside the wait: a connection that drops once is no failure
_ALPHABET = string.ascii_letters + string.digits


def new_code() -> str:
    """16 characters Telegram allows in a start parameter (A-Z a-z 0-9 _ -)."""
    return ''.join(secrets.choice(_ALPHABET) for _ in range(16))


def bot_id(token: str) -> str:
    return token.split(':', 1)[0]


def start_link(username: str, code: str) -> str:
    return f'https://t.me/{username}?start={code}'


def match_start(updates: list, code: str):
    """The user who sent `/start CODE` in a private chat, or None. Anything else is ignored without an answer."""
    for event in updates:
        message = event.get('message') or {}
        chat, sender = message.get('chat') or {}, message.get('from') or {}
        text = message.get('text') or ''
        if chat.get('type') != 'private' or sender.get('is_bot') or sender.get('id') is None:
            continue
        parts = text.split(' ', 1)
        if parts[0] == '/start' and len(parts) == 2 and hmac.compare_digest(parts[1].strip().encode(), code.encode()):
            return sender
    return None


def wait_for_start(token, code, request, *, clock=time.monotonic, seconds=CODE_SECONDS, sleep=time.sleep,
                   patience=PATIENCE_SECONDS, notice=None):
    """Poll Telegram until the right code arrives or the code expires. Every update read is confirmed
    (the offset moves on), so what strangers sent is gone and the bot service starts from a clean queue.

    One failed request does not end a ten minutes wait (a name lookup that hiccups, a dropped connection, a
    rate limit): it is repeated, and only a failure that lasts `patience` seconds is raised."""
    deadline, offset, failing = clock() + seconds, None, None
    while clock() < deadline:
        data = {'timeout': POLL_SECONDS, 'allowed_updates': ['message']}
        if offset is not None:
            data['offset'] = offset
        try:
            updates = request(token, 'getUpdates', data)
        except RuntimeError as error:
            now = clock()
            if failing is None:
                failing = now
                if notice:
                    notice(str(error))
            if now - failing >= patience:
                raise
            sleep(max(RETRY_SECONDS, getattr(error, 'retry_after', 0) or 0))
            continue
        if failing is not None and notice:
            notice('')  # it answers again
        failing = None
        if updates:
            offset = max(int(event['update_id']) for event in updates) + 1
        sender = match_start(updates, code)
        if sender is not None:
            try:
                request(token, 'getUpdates', {'timeout': 0, 'offset': offset, 'allowed_updates': ['message']})
            except RuntimeError:
                pass  # only the confirmation of the queue; the bot ignores what is left
            return sender
    return None


def steady(request, log, sleep=time.sleep):
    """`request` that repeats a call when the connection failed. What Telegram itself refused (a wrong token) is raised at once.
    Every reason goes to `log`: on the screen it only says that Telegram does not answer."""
    def call(token, method, data=None):
        for left in range(TRIES - 1, -1, -1):
            try:
                return request(token, method, data)
            except RuntimeError as error:
                if getattr(error, 'code', None):
                    raise
                log(f'Telegram, {method}: {error}')
                if not left:
                    raise
                sleep(max(TRY_AGAIN_SECONDS, min(getattr(error, 'retry_after', 0) or 0, 30)))
    return call


def clear_webhook(token, request) -> bool:
    """`getUpdates` fails (409) while a webhook is set (T5). True when one was removed."""
    info = request(token, 'getWebhookInfo')
    if info.get('url'):
        request(token, 'deleteWebhook', {'drop_pending_updates': False})
        return True
    return False


# --- the service of the bot: stopped while a code is read, started again after (T5) -----------------------------------

def service_installed() -> bool:
    return SERVICE_FILE.exists()


def service_active(run=subprocess.run) -> bool:
    return run(['systemctl', 'is-active', '--quiet', SERVICE], capture_output=True).returncode == 0


def service_control(action, run=subprocess.run) -> bool:
    """`stop`, `start` or `restart`, without the words of systemd. True when it worked; after a start, when the bot runs."""
    if action != 'stop':
        # Five starts within ten seconds and systemd refuses the next one: switches that are changed one after the other are no crash.
        run(['systemctl', 'reset-failed', SERVICE], check=False, capture_output=True)
    code = run(['systemctl', action, SERVICE], check=False, capture_output=True).returncode
    return code == 0 and (action == 'stop' or service_active(run))


def service_off(run=subprocess.run) -> None:
    """Stop the bot for good. A bot that could not start stays `failed` in systemd after it is stopped, and `mlsk watch` would
    report that for a bot nobody wants to run."""
    for command in (['disable', '--now'], ['reset-failed']):
        run(['systemctl', *command, SERVICE], check=False, capture_output=True)


# The name is up to the owner and groups are not mentioned: the bot answers only its owner, in a private chat.
INSTRUCTIONS = (
    '1. Open @BotFather in Telegram and send /newbot.',
    '2. Choose a name, then a username that ends in bot, such as my_server_bot.',
    '3. Copy the token you get. Treat it like a password.',
)


class _Quiet:
    """The waiting line when nobody watches it."""
    def note(self, _text):
        pass


def setup(request, *, ask, say, status, problem, link=None, waiting=None, saved=None, save=None, another=None, clock=time.monotonic, run=subprocess.run,
          log=lambda _text: None, sleep=time.sleep):
    """The whole connection. Returns True when Telegram is connected.

    `saved` is the current record or None, `save(record)` writes it. `ask(what, secret=True)` reads a value,
    `problem(text, again)` says what failed and returns True when the owner chose `again`,
    `say(text)` prints, `status(text)` prints a success line, `link(url)` shows an address for the browser and `waiting()` is a
    context manager with `note(text)` for the time until the owner presses Start. `another(username)` is asked when the saved
    connection works: True connects a different bot, and the saved one stays until that is done. Nothing is asked about the test message:
    Start with the right code proves who the owner is, and Telegram answers with an error when a message is not accepted.
    `log(text)` keeps the reason of a failed connection.
    """
    was_active = service_installed() and service_active(run)
    if was_active:
        service_control('stop', run)  # a running bot would take the updates (T5)
    try:
        return _setup(request, ask=ask, say=say, status=status, problem=problem, link=link or say, waiting=waiting or (lambda: contextlib.nullcontext(_Quiet())),
                      saved=saved, save=save, another=another, clock=clock, log=log, sleep=sleep)
    finally:
        if was_active:
            service_control('start', run)


CONNECTED = 'Telegram is connected, a test message was sent'
VALID = f'the link works for {CODE_SECONDS // 60} minutes'


def _failure(error) -> tuple[str, str]:
    """What went wrong, and the name of the choice that tries again."""
    code = getattr(error, 'code', None)
    if isinstance(error, ValueError) or code in (401, 404):  # not a token at all, or one that Telegram does not know
        return 'Telegram did not accept this token.', 'Enter the token again'
    if code:
        return f'Telegram refused the request (HTTP {code}).', 'Try again'
    return 'Telegram does not answer. Check the internet connection.', 'Try again'


def _connect(request, token, *, say, link, waiting, clock, log, sleep):
    """The record of the connection, or None when nobody pressed Start in time."""
    call = steady(request, log, sleep)
    bot = call(token, 'getMe')
    clear_webhook(token, call)  # one that was set earlier would keep the messages away from the bot
    code = new_code()
    say('Open this link on your phone or computer and press Start:')
    link(start_link(bot['username'], code))

    def notice(why):
        if why:
            log(f'Telegram, getUpdates: {why}')
        wait.note('Telegram does not answer, trying again' if why else VALID)
    with waiting() as wait:
        wait.note(VALID)
        sender = wait_for_start(token, code, request, clock=clock, sleep=sleep, notice=notice)
    if sender is None:
        return None
    call(token, 'sendMessage', {'chat_id': sender['id'], 'text': 'melSanKel · Test notification'})
    return {'token': token, 'chat_id': sender['id'], 'user_id': sender['id']}


def _username(request, token):
    try:
        return request(token, 'getMe').get('username', '')
    except (RuntimeError, ValueError):
        return ''


def _setup(request, *, saved, another, say, status, **rest):
    works = False
    if saved and saved.get('user_id') is not None:
        try:
            request(saved['token'], 'sendMessage', {'chat_id': saved['chat_id'], 'text': 'melSanKel - Telegram connection test'})
            status(CONNECTED)
            works = True
        except (RuntimeError, ValueError, KeyError):
            say('Saved Telegram connection needs to be configured again.')
        if works and not (another and another(_username(request, saved['token']))):
            return True
    if works:
        say('Create the other bot. If you have it already, send /mybots to @BotFather to get its token.')
    else:
        say('Create your own bot for the alerts:')
    say('')
    if _link_bot(request, say=say, status=status, **rest):
        return True
    if works:
        say('The bot from before stays connected.')
    return False


def _link_bot(request, *, ask, say, status, problem, link, waiting, save, clock, log, sleep):
    """From the instructions to a saved record. False when the owner stopped or nobody pressed Start."""
    for line in INSTRUCTIONS:
        say(line)
    say('')
    token = ''
    while True:
        if not token:
            token = ask('Telegram bot token')
            say('')
        try:
            record = _connect(request, token, say=say, link=link, waiting=waiting, clock=clock, log=log, sleep=sleep)
        except (RuntimeError, ValueError) as error:
            text, again = _failure(error)
            if not problem(text, again):
                return False
            if again != 'Try again':
                token = ''
            continue
        if record is None:
            say('Nobody pressed Start in time, so the link no longer works.')
            return False
        save(record)
        status(CONNECTED)
        return True


def new_token(request, saved, token):
    """For `rotate`: the new token must belong to the same bot and reach the saved chat. Returns the new record.

    Nothing is written here; the caller writes the four places once this has passed (T4).
    """
    if not re.fullmatch(r'\d+:[A-Za-z0-9_-]+', token):
        raise ValueError('That is not a bot token. It looks like 123456789:ABC...')
    if bot_id(token) != bot_id(saved['token']):
        raise ValueError('This token belongs to another bot. To change to that bot, stop here with Ctrl+C and use: sudo mlsk telegram setup')
    try:
        request(token, 'getMe')
        request(token, 'sendMessage', {'chat_id': saved['chat_id'], 'text': 'The new token of the bot works.'})
    except RuntimeError as error:
        raise RuntimeError(_failure(error)[0]) from None
    return dict(saved, token=token)
