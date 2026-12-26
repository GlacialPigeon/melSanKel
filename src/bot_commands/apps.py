"""/apps: your own apps and the core services at a glance."""
from bot_text import states

ID = 'apps'
DESCRIPTION = 'Your applications and the services of melSanKel'
KIND = 'read'
ORDER = 120


def run(bot, chat_id, argument):
    rows = bot.system.apps()
    if not rows:
        return 'There are no applications.'
    lines = []
    for title, kind in (('Your applications', 'user'), ('melSanKel', 'core')):
        group = [r for r in rows if r['kind'] == kind]
        if group:
            lines += ['<b>' + title + '</b>'] + states([(r['name'], r['state']) for r in group]) + ['']
    lines.append('One of them in detail: /app')
    return '\n'.join(lines)
