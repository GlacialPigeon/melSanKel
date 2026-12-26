"""/selftest: the self-test of the device (DNS, HTTPS, backup, Tailscale ...). It changes nothing, but it takes a while."""
from bot_text import Proposal

ID = 'selftest'
DESCRIPTION = 'Test everything (takes a minute or two)'
KIND = 'action'
ORDER = 270


def run(bot, chat_id, argument):
    return bot.propose(chat_id, ID, '')


def confirm(bot, argument):
    return Proposal('Test everything now? It takes a minute or two and changes nothing.')


def execute(bot, argument):
    return bot.system.run_selftest()
