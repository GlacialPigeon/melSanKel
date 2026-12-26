"""Small shared parts of the Telegram bot: text helpers, the split of long replies and the confirmation of an action.

Kept apart from `telegram_bot` so that the command files in `src/bot_commands/` can use them without importing the bot
(the bot imports the commands, so the other way round would be a circle).
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass

from terminal_format import format_age

MESSAGE_LIMIT = 4096           # Telegram refuses longer messages
CHUNK = 3800                   # a reply is cut into pieces of at most this many characters
ACTIONS_OFF = 'Actions are off. To turn them on, run this on the server:\n<code>sudo mlsk telegram bot actions enable</code>'
DANGER_OFF = 'Dangerous actions are off. To turn them on, run this on the server:\n<code>sudo mlsk telegram bot danger enable</code>'


def command(name, value) -> str:
    """A command with its value as one word that can be tapped: `/logs_uptime_kuma`. Telegram ends a command at the first character
    that is not a letter, a digit or `_`, and after 32 of them; the bot reads `_` as the space between the command and its value."""
    word = f"{name}_{str(value).replace('-', '_').replace(' ', '_')}"
    return '/' + word if re.fullmatch(r'[A-Za-z0-9_]{1,32}', word) else f'/{name} {value}'


_SERVER = re.compile(r'<(pre|code)>.*?</\1>|(?<![\w/.-])(?:sudo |mlsk |bash install\.sh|systemctl |journalctl |docker logs |timedatectl )(?:[^\n.,<]|[.,](?=\S))*[^\s.,<]', re.DOTALL)


def copyable(text) -> str:
    """A reply (HTML) in which every command for the server is `<code>`: a tap copies it. It ends at the end of the line or the sentence;
    what is marked already, and logs, stay as they are, so a second time changes nothing."""
    return _SERVER.sub(lambda found: found[0] if found[1] else f'<code>{found[0]}</code>', text)


def esc(value) -> str:
    return html.escape(str(value), quote=False)


def ago(seconds) -> str:
    if seconds is None:
        return 'never'
    return format_age(seconds)


def last_backup(age) -> str:
    """The sentence before something that is better done with a backup."""
    return 'There is no backup yet.' if age is None else f'The last backup was made {ago(age)}.'


def states(rows) -> list[str]:
    """[(name, state)] as lines: what does not run first, with its state in words; what runs is only its name."""
    wrong = [f'⚠️ {esc(name)}: {esc(str(state).lower())}' for name, state in rows if str(state).lower() != 'running']
    return wrong + [f'✅ {esc(name)}' for name, state in rows if str(state).lower() == 'running']


def split_message(text: str, limit: int = CHUNK) -> list[str]:
    """Cut a reply at line ends into pieces Telegram accepts. A `<pre>` block that spans two pieces is closed and opened again."""
    if len(text) <= limit:
        return [text]
    pieces, current, in_pre = [], '', False
    lines = text.split('\n')
    for line in lines:
        while len(line) > limit - 20:  # one very long line is cut where it must be
            head, line = line[:limit - 20], line[limit - 20:]
            if current:
                pieces.append(current + ('</pre>' if in_pre else ''))
                current = '<pre>' if in_pre else ''
            pieces.append(current + head + ('</pre>' if in_pre else ''))
            current = '<pre>' if in_pre else ''
        if current and len(current) + len(line) + 1 > limit - 6:
            pieces.append(current + ('</pre>' if in_pre else ''))
            current = '<pre>' if in_pre else ''
        current = current + '\n' + line if current else line
        opened, closed = line.rfind('<pre>'), line.rfind('</pre>')
        if opened > closed:
            in_pre = True
        elif closed > opened:
            in_pre = False
    if current:
        pieces.append(current)
    return [piece for piece in pieces if piece.strip()]


@dataclass(frozen=True)
class Proposal:
    """What the bot shows before an action: the text, and an optional second text with its own button.

    `second` is for what needs a second, deliberate press: a major update, a restart of the device, a stop of Pi-hole.
    """
    text: str
    second: str | None = None
    second_label: str = 'I understand'
