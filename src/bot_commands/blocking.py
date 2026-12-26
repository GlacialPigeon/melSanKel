"""/blocking: buttons for how long. /blocking_30m: Pi-hole blocks nothing for a while and starts again by itself; `/blocking_on` ends it now."""
import math
import re

from bot_text import Proposal, esc

ID = 'blocking'
DESCRIPTION = 'Pause the ad blocking of Pi-hole'
KIND = 'action'
ORDER = 250
NEEDS_IDLE = False
TAKES_VALUE = True
AT_ONCE = ('on',)
CHOICES = [('5m', '5 minutes'), ('30m', '30 minutes'), ('2h', '2 hours')]
LONGEST = 24 * 3600
TIME = re.compile(r'(\d{1,4})\s*([mh])')


def seconds(argument):
    """The seconds of `5m` or `2h`, from one minute to 24 hours, or None for anything else."""
    match = TIME.fullmatch(argument.strip().lower())
    value = int(match[1]) * (60 if match[2] == 'm' else 3600) if match else 0
    return value if 60 <= value <= LONGEST else None


def spoken(length):
    """`5 minutes`, `1 hour`: whole minutes, never less than what is left."""
    minutes = max(1, math.ceil(length / 60))
    count, unit = (minutes // 60, 'hour') if minutes % 60 == 0 else (minutes, 'minute')
    return f'{count} {unit}' + ('' if count == 1 else 's')


def run(bot, chat_id, argument):
    if argument.strip().lower() == 'on':
        try:
            if bot.system.blocking()['on']:
                return 'Pi-hole was blocking already.'
            bot.system.set_blocking(True)
        except RuntimeError as error:
            return esc(error)
        return 'Pi-hole blocks ads and trackers again.'
    if seconds(argument) is not None:
        return bot.propose(chat_id, ID, argument.strip().lower())
    try:
        now = bot.system.blocking()
    except RuntimeError as error:
        return esc(error)
    if now['on']:
        text, choices = 'Pi-hole blocks ads and trackers.\nPause it for how long?', CHOICES
    else:
        text = 'Blocking is ' + ('off.' if now['left'] is None else f'paused for {spoken(now["left"])} more.') + '\nTurn it on, or pause it from now:'
        choices = [('on', 'Turn it on'), *CHOICES]
    return bot.choose(chat_id, ('The time is from 1 minute to 24 hours, for example /blocking_30m\n' if argument.strip() else '') + text, ID, choices)


def confirm(bot, argument):
    return Proposal(f'Pause blocking for {spoken(seconds(argument))}?\nUntil then ads and trackers come through on all devices.')


def execute(bot, argument):
    length = seconds(argument)
    try:
        bot.system.set_blocking(False, length)
    except RuntimeError as error:
        return False, str(error)
    return True, f'Blocking is paused for {spoken(length)}, then it turns on by itself\nTurn it on now: /blocking_on'
