"""/allow: a page does not open because Pi-hole blocks a name it needs. The names that were blocked last are buttons; `/allow example.com` allows any."""
import re

from bot_text import Proposal, esc

ID = 'allow'
DESCRIPTION = 'Allow a page that Pi-hole blocks'
KIND = 'action'
ORDER = 260
NEEDS_IDLE = False
TAKES_VALUE = True
SHOWN = 8
NAME = re.compile(r'(?=.{4,253}$)(?:[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}')


def domain(argument):
    """`example.com` from what was typed; the address of a page works too. None when it is neither."""
    name = re.sub(r'^https?://', '', argument.strip().lower()).split('/')[0].split(':')[0].rstrip('.')
    return name if NAME.fullmatch(name) else None


def run(bot, chat_id, argument):
    if argument.strip():
        name = domain(argument)
        return bot.propose(chat_id, ID, name) if name else 'Write the name of the page, for example: /allow example.com'
    try:
        blocked = bot.system.recent_blocked()
    except RuntimeError as error:
        return esc(error)
    # Telegram takes at most 64 bytes for a button; a longer name can still be typed.
    names = [name for name in blocked if domain(name) == name and len(f'pick:{ID}:{name}') <= 64][:SHOWN]
    if not names:
        return 'Nothing was blocked lately.\nTo allow a page: /allow example.com'
    return bot.choose(chat_id, 'Which of these should open? They were blocked last.\nAnother one: /allow example.com', ID, [(name, name) for name in names])


def confirm(bot, argument):
    return Proposal(f'Allow <b>{esc(argument)}</b> on all devices?')


def execute(bot, argument):
    try:
        added = bot.system.allow_domain(argument)
    except RuntimeError as error:
        return False, str(error)
    if not added:
        return True, f'{argument} was allowed already\nIf the page still does not open, it needs another name too: /allow'
    return True, f'{argument} is allowed\nUndo it in Pi-hole, under Domains.'
