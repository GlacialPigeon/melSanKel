"""/disk: free space."""
from bot_text import esc

ID = 'disk'
DESCRIPTION = 'Disk space'
KIND = 'read'
ORDER = 60


def run(bot, chat_id, argument):
    s = bot.system.status()
    if s.get('disk_pct') is None:
        return 'The disk cannot be read.'
    return f"The disk is {s['disk_pct']:.0f}% full, {esc(s.get('disk_free', ''))} free."
