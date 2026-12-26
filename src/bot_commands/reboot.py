"""/reboot: restart the whole device in one minute. Dangerous: it needs the danger switch and a second press."""
from bot_text import Proposal

ID = 'reboot'
DESCRIPTION = 'Restart the server (dangerous: asks twice)'
KIND = 'danger'
ORDER = 300


def run(bot, chat_id, argument):
    return bot.propose(chat_id, ID, '')


def confirm(bot, argument):
    text = 'Restart the whole server?'
    return Proposal(text, second='⚠️ <b>Dangerous.</b> The server restarts in one minute. All services, Pi-hole and this bot are off for a few minutes.', second_label='I understand, restart')


def execute(bot, argument):
    return bot.system.run_reboot()
