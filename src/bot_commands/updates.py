"""/updates: the updates What's Up Docker has found."""
from bot_text import esc
from wud_api import change

ID = 'updates'
DESCRIPTION = "Updates that What's Up Docker has found"
KIND = 'read'
ORDER = 80


def run(bot, chat_id, argument):
    rows = bot.system.updates()
    if not rows:
        return '✅ Everything is up to date.'
    lines = ['<b>Updates</b>']
    for row in rows:
        lines.append(f"{esc(row['app'])}: {esc(change(row))}")
    lines.append('Update one with /update' + ('' if bot.actions else ' (actions are off)'))
    return '\n'.join(lines)
