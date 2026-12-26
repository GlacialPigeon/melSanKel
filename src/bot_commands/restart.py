"""/restart: restart one service, after a confirmation."""
from bot_text import Proposal

ID = 'restart'
DESCRIPTION = 'Restart one service'
KIND = 'action'
ORDER = 210
TAKES_VALUE = True
QUESTION = 'Restart which service?'


def run(bot, chat_id, argument):
    return bot.choose_and_propose(chat_id, ID, QUESTION, bot.system.core_services(), argument)


def confirm(bot, argument):
    name = next((n for s, n in bot.system.core_services() if s == argument), argument)
    return Proposal(f'Restart <b>{bot.esc(name)}</b>? It is off for a moment.')


def execute(bot, argument):
    return bot.system.run_restart(argument)
