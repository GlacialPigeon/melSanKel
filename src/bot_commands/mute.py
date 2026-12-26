"""/mute: buttons for how long. /mute_2h: no messages for a while. Critical ones still come; `/mute_2h_all` silences those too;
`/mute_off` ends it."""
import notify_mute

from bot_text import Proposal
from terminal_format import format_duration

ID = 'mute'
DESCRIPTION = 'No messages for a while'
KIND = 'action'
ORDER = 230
NEEDS_IDLE = False
TAKES_VALUE = True
AT_ONCE = ('off',)
QUESTION = 'Mute them for how long? Critical ones still come, /mute_2h_all silences them too.'
CHOICES = [('30m', '30 minutes'), ('2h', '2 hours'), ('8h', '8 hours')]


def parse(argument):
    """(seconds, everything) from `2h` or `2h all`; raises notify_mute.MuteError with the reason."""
    words = argument.split()
    everything = bool(words) and words[-1].lower() == 'all'
    if everything:
        words = words[:-1]
    return notify_mute.parse_duration(''.join(words)), everything


def run(bot, chat_id, argument):
    if argument.strip().lower() == 'off':
        if not bot.system.mute_state():
            return 'Messages were not muted.'
        bot.system.clear_mute()
        return 'Messages come again.'
    if not argument.strip():
        state = bot.system.mute_state()
        return bot.choose(chat_id, notify_mute.describe(state, bot.clock()) + '\n' + ('End it, or mute them again from now:' if state else QUESTION), ID,
                          ([('off', 'End it now')] if state else []) + CHOICES)
    try:
        parse(argument)
    except notify_mute.MuteError as error:
        return str(error)
    return bot.propose(chat_id, ID, argument.strip().lower())


def confirm(bot, argument):
    seconds, everything = parse(argument)
    text = f'Mute messages for {format_duration(seconds)}?'
    text += '\nCritical ones too, so you will not hear about a failing disk.' if everything else '\nCritical ones still come.'
    text += ' Those of Uptime Kuma and What\'s Up Docker are not muted.'
    return Proposal(text)


def execute(bot, argument):
    seconds, everything = parse(argument)
    bot.system.set_mute(seconds, everything)
    return True, 'Muted' + (', critical ones too.' if everything else ', only critical ones still come.') + ' End it: /mute_off'
