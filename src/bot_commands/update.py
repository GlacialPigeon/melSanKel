"""/update: update one service through What's Up Docker, after a confirmation (a major update asks twice)."""
from bot_text import Proposal, esc, last_backup
from wud_api import change

ID = 'update'
DESCRIPTION = 'Update one service'
KIND = 'action'
ORDER = 220
TAKES_VALUE = True
QUESTION = 'Update which service?'
NO_UPDATE = 'There is no update for it. /updates shows what is available.'


def _row(bot, container):
    return next((row for row in bot.system.updates() if row['container'] == container), None)


def run(bot, chat_id, argument):
    rows = bot.system.updates()
    if not rows:
        return '✅ Everything is up to date.'
    return bot.choose_and_propose(chat_id, ID, QUESTION, [(row['container'], row['app']) for row in rows], argument, unknown=NO_UPDATE)


def confirm(bot, argument):
    row = _row(bot, argument)
    if row is None:
        return NO_UPDATE
    backup = last_backup(bot.system.backup_info().get('age'))
    text = f"Update <b>{esc(row['app'])}</b>: {esc(change(row))}?\n{backup}"
    if row.get('self'):
        text += '\nWhat\'s Up Docker is unreachable for a few minutes while it updates itself.'
    if row['kind'] == 'major':
        text += '\n⚠️ A major update can need something done by hand.' + (f"\nRead first what is new: {esc(row['link'])}" if row.get('link') else '')
        return Proposal(text, second='⚠️ <b>Major update.</b> ' + text + '\nPress the second button only when you have read the release notes.',
                        second_label='I understand, update')
    return Proposal(text)


def execute(bot, argument):
    row = _row(bot, argument)
    return (False, 'This update is gone meanwhile, see /updates.') if row is None else bot.system.run_update(row)
