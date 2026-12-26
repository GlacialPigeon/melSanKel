"""/services: every service and whether it runs."""
from bot_text import states

ID = 'services'
DESCRIPTION = 'List the services and their state'
KIND = 'read'
ORDER = 30


def run(bot, chat_id, argument):
    rows = bot.system.services()
    return '\n'.join(['<b>Services</b>'] + states(rows))
