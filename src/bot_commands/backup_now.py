"""/backup_now: a full backup, after a confirmation."""
from bot_text import Proposal, last_backup

ID = 'backup_now'
DESCRIPTION = 'Make a backup now (all services stop for a few minutes)'
KIND = 'action'
ORDER = 200


def run(bot, chat_id, argument):
    return bot.propose(chat_id, ID, '')


def confirm(bot, argument):
    info = bot.system.backup_info()
    own = any(row['kind'] == 'user' for row in bot.system.apps())
    return Proposal('Make a backup now?\n' + ('The core services stop for ' if own else 'All services stop for ') + bot.esc(info.get('pause', 'a while')) + ', Pi-hole too.'
                    + (' Then your applications stop one at a time while they are copied.' if own else '') + '\n' + last_backup(info.get('age')))


def execute(bot, argument):
    return bot.system.run_backup()
