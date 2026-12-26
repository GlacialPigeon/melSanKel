"""/app NAME: one app or service in detail."""
from bot_text import command, esc

ID = 'app'
DESCRIPTION = 'One application or service in detail'
KIND = 'read'
ORDER = 130
TAKES_VALUE = True
QUESTION = 'Which one?'


def run(bot, chat_id, argument):
    rows = bot.system.apps()
    pairs = [(r['slug'], r['name']) for r in rows]
    if not argument:
        return bot.choose(chat_id, QUESTION, ID, pairs)
    slug = bot.resolve(chat_id, ID, argument, pairs, 'There is no such application.')
    if slug is None:
        return None
    row = next(r for r in rows if r['slug'] == slug)
    lines = [f'<b>{esc(row["name"])}</b>', 'State: ' + esc(str(row['state']).lower())]
    if row.get('deployment') and row['deployment'] != 'deployed':
        lines.append('It was added, but never started.')
    if row.get('url'):
        lines.append('Address: ' + esc(row['url']))
    if row.get('backup'):
        lines.append('In the backup: ' + esc(row['backup']))
    lines.append('Logs: ' + esc(command('logs', row['slug'])))
    return '\n'.join(lines)
