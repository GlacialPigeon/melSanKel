"""/backup: the last backup and whether one is running."""
from bot_text import ago, esc

ID = 'backup'
DESCRIPTION = 'When the last backup was made and where it is'
KIND = 'read'
ORDER = 50


def run(bot, chat_id, argument):
    info = bot.system.backup_info()
    lines = ['<b>Backup</b>', 'Last one: ' + ago(info.get('age'))]
    if info.get('targets'):
        lines.append('Destinations: ' + esc(info['targets']))
    away = info.get('downtime') or []
    if len(away) == 1:
        own = any(row['kind'] == 'user' for row in bot.system.apps())
        lines.append(f"{esc(away[0][0]) if own else 'All services'} were stopped for {away[0][1]}")
    elif away:
        lines += ['', 'Stopped while they were copied:'] + [f'{esc(what)}: {time}' for what, time in away]
    if info.get('running'):
        lines.append('A backup or other work is running now.')
    return '\n'.join(lines)
