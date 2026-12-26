"""/watch: run the checks of the server now; `/watch_all` shows every answer. Nothing is sent and nothing is remembered."""
from bot_text import esc

ID = 'watch'
DESCRIPTION = 'Check the server now'
KIND = 'read'
ORDER = 100
TAKES_VALUE = True
MARK = {'ok': '✅', 'info': 'ℹ️', 'warning': '⚠️', 'critical': '🚨'}


def run(bot, chat_id, argument):
    rows = bot.system.watch_report()
    if not rows:
        return 'The checks gave no answer.'
    everything = argument.strip().lower() == 'all'
    lines = ['<b>Checks</b>']
    for label, state, detail in sorted(rows, key=lambda r: ('critical', 'warning', 'info', 'ok').index(r[1]) if r[1] in MARK else 9):
        if state != 'ok' or everything:
            lines.append(f'{MARK.get(state, "•")} {esc(label)}: {esc(detail)}')
    fine = sum(1 for _, state, _ in rows if state == 'ok')
    if fine and not everything:
        which = 'All' if fine == len(rows) else 'The other'
        lines.append(f'✅ {which} {fine} checks are fine' if fine > 1 else '✅ The other check is fine')
        lines.append('Every answer: /watch_all')
    return '\n'.join(lines)
