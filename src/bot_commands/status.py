"""/status: one look at the whole device."""
from bot_text import ago, esc

ID = 'status'
DESCRIPTION = 'The server at a glance'
KIND = 'read'
ORDER = 20


def run(bot, chat_id, argument):
    s = bot.system.status()
    lines = ['<b>Status</b>']
    alerts = s.get('alerts') or []
    lines.append(f'⚠️ {len(alerts)} open alert{"" if len(alerts) == 1 else "s"}, see /alerts' if alerts else '✅ No open alerts')
    if s.get('backup_running'):
        lines.append('A backup or other work is running now, so some services are off on purpose.')
    lines.append(f"Services: {s['services_running']} of {s['services_total']} running")
    if s.get('disk_pct') is not None:
        lines.append(f"Disk: {s['disk_pct']:.0f}% full, {esc(s.get('disk_free', ''))} free")
    if s.get('memory_pct') is not None:
        lines.append(f"Memory: {s['memory_pct']:.0f}% free")
    if s.get('temperature') is not None:
        lines.append(f"Temperature: {s['temperature']:.0f} °C")
    lines.append('Last backup: ' + ago(s.get('backup_age')))
    if s.get('certificate_days') is not None:
        lines.append(f"Certificate: good for {s['certificate_days']} days")
    now = bot.clock()
    lines.append('Last check: ' + ago(None if not s.get('last_run') else now - s['last_run']))
    lines.append('Last message: ' + ago(None if not s.get('last_sent') else now - s['last_sent']))
    return '\n'.join(lines)
