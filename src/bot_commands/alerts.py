"""/alerts: what the host checks say is wrong now."""
from bot_text import ago, esc

ID = 'alerts'
DESCRIPTION = 'What needs attention now'
KIND = 'read'
ORDER = 40


def run(bot, chat_id, argument):
    alerts = bot.system.status().get('alerts') or []
    if not alerts:
        return '✅ No open alerts'
    now = bot.clock()
    lines = []
    for key, state, since, detail in alerts:
        mark = '🚨' if state == 'critical' else '⚠️'
        what, _, advice = detail.partition('\n')
        lines += ['', f'{mark} {esc(what)}'] + ([esc(advice)] if advice else []) + ([f'Found {ago(now - since)}'] if since else [])
    return '\n'.join(['<b>Open alerts</b>', *lines])
