"""/start_service NAME: start one service that is stopped. (/start is what Telegram sends when the chat is opened, so it only shows /help.)"""
from bot_text import Proposal

ID = 'start_service'
DESCRIPTION = 'Start one stopped service'
KIND = 'action'
ORDER = 250
TAKES_VALUE = True
QUESTION = 'Start which service?'
RUNS = ('RUNNING', 'UNHEALTHY', 'NOT READY')  # any other state, also one that Docker does not say, can be tried


def run(bot, chat_id, argument):
    rows = bot.system.apps()
    if argument:
        return bot.choose_and_propose(chat_id, ID, QUESTION, [(row['slug'], row['name']) for row in rows], argument)
    stopped = [(row['slug'], row['name']) for row in rows if row['state'] not in RUNS]
    return bot.choose(chat_id, QUESTION, ID, stopped) if stopped else 'All services run already.'


def confirm(bot, argument):
    row = next((row for row in bot.system.apps() if row['slug'] == argument), {'name': argument, 'state': ''})
    name = row['name']
    if row['state'] in RUNS:
        return f'{bot.esc(name)} runs already.'
    return Proposal(f'Start <b>{bot.esc(name)}</b>?')


def execute(bot, argument):
    return bot.system.run_start(argument)
