"""/help: the commands the bot has, from the same files that make the menu."""
from bot_text import esc

ID = 'help'
DESCRIPTION = 'Show the commands'
KIND = 'read'
ORDER = 10


def run(bot, chat_id, argument):
    lines = ['<b>Look</b>']
    lines += [f'/{c.name} - {esc(c.description)}' for c in bot.commands if c.kind == 'read']
    lines += ['', '<b>Actions</b> ' + ('(each one asks first)' if bot.actions else '(off)')]
    if bot.actions:
        lines += [f'/{c.name} - {esc(c.description)}' for c in bot.commands if c.kind == 'action']
    else:
        lines += ['To turn them on, run this on the server:', 'sudo mlsk telegram bot actions enable']
    dangerous = [c for c in bot.commands if c.kind == 'danger']
    if dangerous:
        lines += ['', '<b>Dangerous</b> ' + ('(each one asks twice)' if bot.actions and bot.danger else '(off)')]
        if bot.actions and bot.danger:
            lines += [f'/{c.name} - {esc(c.description)}' for c in dangerous]
        else:
            lines += ['To turn them on, run this on the server:', 'sudo mlsk telegram bot danger enable']
    return '\n'.join(lines)
