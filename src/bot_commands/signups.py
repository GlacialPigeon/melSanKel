"""/signups: buttons for how long. /signups_1h: let new Vaultwarden accounts be created for a while (1 to 4 hours, the limit of `mlsk vault signups open`). It closes by itself; `/signups_close` closes it now."""
import re

import vault_admin
from bot_text import Proposal

ID = 'signups'
DESCRIPTION = 'Allow new Vaultwarden accounts for 1 to 4 hours'
KIND = 'action'
ORDER = 240
TAKES_VALUE = True
CLOSED = 'Registration was closed already.'
LONGEST = vault_admin.MAXIMUM_MINUTES // 60
CHOICES = [('1h', '1 hour'), ('2h', '2 hours'), ('4h', '4 hours')]
HOURS = re.compile(r'(\d{1,2})\s*h?')


def hours(argument):
    """The whole hours of `1h`, `3` or `4h`, or None for anything else."""
    match = HOURS.fullmatch(argument.strip().lower())
    return int(match.group(1)) if match and 1 <= int(match.group(1)) <= LONGEST else None


def run(bot, chat_id, argument):
    if argument.strip().lower() == 'close':
        return bot.propose(chat_id, ID, 'close')
    if hours(argument) is None:
        until = bot.system.signups_until()
        if until is None:
            text, choices = 'Vaultwarden does not accept new accounts.\nOpen it for how long?', CHOICES
        else:
            text = 'Vaultwarden accepts new accounts' + (f' until {vault_admin.clock(until)}' if until else '') + '.\nClose it, or open it again from now:'
            choices = [('close', 'Close now'), *CHOICES]
        return bot.choose(chat_id, (f'It can be open for 1 to {LONGEST} hours.\n' if argument else '') + text, ID, choices)
    return bot.propose(chat_id, ID, f'{hours(argument)}h')


def confirm(bot, argument):
    if argument == 'close':
        return CLOSED if bot.system.signups_until() is None else Proposal('Close the registration in Vaultwarden now?')
    count = int(argument.removesuffix('h'))
    return Proposal(f'Open the registration in Vaultwarden for {count} hour{"" if count == 1 else "s"}?\nAnyone in your network can create an account until then. It closes by itself.')


def execute(bot, argument):
    if argument == 'close':
        return bot.system.close_signups()
    return bot.system.open_signups(int(argument.removesuffix('h')) * 60)
