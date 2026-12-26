"""/dns: the statistics of Pi-hole."""
from bot_text import esc

ID = 'dns'
DESCRIPTION = 'What Pi-hole blocked today'
KIND = 'read'
ORDER = 170


def run(bot, chat_id, argument):
    try:
        stats = bot.system.dns()
    except RuntimeError as error:
        return esc(error)
    return '\n'.join(['<b>Pi-hole today</b>', f"Asked: {stats['total']} times", f"Blocked: {stats['blocked']} ({stats['percent']:.1f}%)",
                      f"Devices: {stats['clients']}", f"Blocked names on the lists: {stats['blocklist']}"])
