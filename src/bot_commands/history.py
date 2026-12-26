"""/history: what melSanKel sent, newest first (200 messages or 90 days)."""
import datetime

import notifications
from bot_text import esc

ID = 'history'
DESCRIPTION = 'The messages of the last 90 days'
KIND = 'read'
ORDER = 160
CHANNEL = {'telegram': 'Telegram'}
TOGETHER = 60  # seconds: the same message on the other channel


def _merged(rows):
    """[(time, level, title, {channel: result})]: the same message on both channels is one."""
    found = []
    for row in rows:
        last = found[-1] if found else None
        if last and (last[1], last[2]) == (row['level'], row['title']) and abs(last[0] - row['time']) <= TOGETHER and row['channel'] not in last[3]:
            last[3][row['channel']] = row['result']
        else:
            found.append((row['time'], row['level'], row['title'], {row['channel']: row['result']}))
    return found


def _unusual(results, channels):
    """What was not as it should be: ` (Telegram failed)`, ` (muted)`, ` (only ntfy)`; nothing for a message that came everywhere."""
    spoken = lambda names: ' and '.join(CHANNEL.get(name, name) for name in sorted(names))
    notes = []
    failed = [name for name, result in results.items() if result == 'FAILED']
    if failed:
        notes.append('not sent' if len(failed) == len(results) == len(channels) else spoken(failed) + ' failed')
    if 'MUTED' in results.values():
        notes.append('muted')
    if not notes and len(results) < len(channels):
        notes.append('only ' + spoken(results))
    return f' ({", ".join(notes)})' if notes else ''


def run(bot, chat_id, argument):
    rows = bot.system.history()
    if not rows:
        return 'No message was sent yet.'
    channels = {row['channel'] for row in rows}
    lines, day = ['<b>Messages</b>, newest first'], None
    for time, level, title, results in _merged(rows):
        moment = datetime.datetime.fromtimestamp(time)
        if moment.date() != day:
            day = moment.date()
            lines += ['', f'<b>{day.isoformat()}</b>']
        mark = notifications.LEVELS.get(level, {}).get('emoji', '•')
        lines.append(f'{mark} {moment:%H:%M} {esc(title)}{esc(_unusual(results, channels))}')
    return '\n'.join(lines)
