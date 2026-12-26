"""/backups: the size of every part of the last backup and how long it was stopped."""
from backup_estimate import size_text
from bot_text import esc

ID = 'backups'
DESCRIPTION = 'The last backup in detail: size and time per part'
KIND = 'read'
ORDER = 150


def run(bot, chat_id, argument):
    rows = bot.system.backup_sizes()
    if not rows:
        return 'The last backup has no list of parts yet. It appears after the next backup.'
    own = any(row['kind'] == 'user' for row in bot.system.apps())
    lines = ['<b>Last backup</b>']
    for who, bytes_, seconds in rows:
        if who == 'the core':
            who = 'The core services' if own else 'All services'
        lines.append(f'{esc(who)}: {size_text(bytes_)}, stopped for {max(1, round(seconds / 60))} min')
    if len(rows) > 1:
        lines.append(f'Together: {size_text(sum(r[1] for r in rows))}')
    return '\n'.join(lines)
