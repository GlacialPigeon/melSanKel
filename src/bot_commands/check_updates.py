"""/check_updates: ask What's Up Docker to look for new versions now."""
from bot_text import esc
from wud_api import change

ID = 'check_updates'
DESCRIPTION = "Look for new versions now (What's Up Docker)"
KIND = 'read'
ORDER = 90


def run(bot, chat_id, argument):
    try:
        rows = bot.system.check_updates()
    except RuntimeError as error:
        return esc(error)
    if not rows:
        return '✅ Checked, everything is up to date.'
    lines = ['<b>Updates</b>']
    for row in rows:
        lines.append(f"{esc(row['app'])}: {esc(change(row))}")
    lines.append('Update one with /update' + ('' if bot.actions else ' (actions are off)'))
    return '\n'.join(lines)
