"""/logs: the end of the log of one service, secrets removed. Without a name: buttons."""
from bot_text import esc

ID = 'logs'
DESCRIPTION = 'Show the end of the log of a service'
KIND = 'read'
ORDER = 110
TAKES_VALUE = True
QUESTION = 'Logs of which service?'


def run(bot, chat_id, argument):
    pairs = bot.system.core_services()
    if not argument:
        return bot.choose(chat_id, QUESTION, ID, pairs)
    slug = bot.resolve(chat_id, ID, argument, pairs)
    if slug is None:
        return None
    text, _ = bot.system.logs(slug)
    name = next((n for s, n in pairs if s == slug), slug)
    if not text:
        return f'<b>{esc(name)}</b> has written nothing to its log.'
    count = len(text.splitlines())
    return f"<b>{esc(name)}</b>, the last {'line' if count == 1 else f'{count} lines'}\n<pre>{esc(text)}</pre>\nAll of it, on the server: mlsk logs {esc(slug)}"
