#!/usr/bin/env python3
"""Terminal output for melSanKel: one style system for screen, files and pipes.

Rules (terminal layout, section 39 of the review):
- Only the 16 named ANSI colours; the colour is applied to a symbol or a state
  label, never to a whole line, and is never the only signal (a symbol or a
  word always accompanies it).
- Colours are off whenever the stream is not a terminal or TERM=dumb. There is
  no user setting for this; it keeps logs, reports and pipes free of escapes.
- Without a UTF-8 locale the symbols fall back to ASCII.
- Only headings start at the edge. Text and results stand two columns in (INDENT), commands four (COMMAND_INDENT).
- Commands are plain, indented and never wrapped, so they copy cleanly.
- At most one blank line is printed in a row, even across separate processes.
"""
import atexit
import contextlib
import datetime
import locale
import os
import re
import shutil
import sys
import threading
import time
import unicodedata

_ANSI = re.compile(r'\x1b\[[0-9;?]*[A-Za-z]')

INDENT = '  '
COMMAND_INDENT = '    '
# `- item`, `1. item` and `[1] item`: the next line of a long item starts below its text, not below its mark.
_ITEM = re.compile(r'(?:-|\d+\.|\[\d+\]) +(?=\S)')

# ---------------------------------------------------------------------------
# Style and symbols
# ---------------------------------------------------------------------------

_STYLES = {
    "bold": "1",
    "dim": "2",          # the "dim" attribute; "bright black" vanishes on some themes
    "green": "32",
    "yellow": "1;33",    # bold yellow stays readable on light backgrounds
    "red": "31",
    "cyan": "36",
}


def colors_enabled(stream=None):
    """Colour only an interactive terminal; never a file, a pipe, TERM=dumb or when NO_COLOR is set (no-color.org)."""
    if os.environ.get("NO_COLOR"):
        return False
    stream = stream if stream is not None else sys.stdout
    try:
        interactive = stream.isatty()
    except (AttributeError, ValueError):
        interactive = False
    return interactive and os.environ.get("TERM") != "dumb"


def color(value, name, *, file=None):
    """Apply one named style only when the destination is an interactive terminal."""
    code = _STYLES[name]
    stream = file if file is not None else sys.stdout
    if not colors_enabled(stream):
        return value
    return f"\033[{code}m{value}\033[0m"


def utf8_terminal():
    """True when the locale charmap is UTF-8 (what `locale charmap` reports).

    Python 3.7+ silently coerces the C locale to C.UTF-8 and exports
    LC_CTYPE=C.UTF-8, which would hide a plain C locale. That coercion pattern
    (no LC_ALL, LANG unset or C/POSIX, LC_CTYPE exactly C.UTF-8) is treated as
    the C locale it came from.
    """
    env = os.environ
    if (not env.get("LC_ALL") and env.get("LC_CTYPE") == "C.UTF-8"
            and env.get("LANG", "") in ("", "C", "POSIX")):
        return False
    try:
        locale.setlocale(locale.LC_CTYPE, "")
        charset = locale.nl_langinfo(locale.CODESET)
    except (locale.Error, AttributeError, ValueError):
        return False
    return charset.upper().replace("-", "") == "UTF8"


def symbol(kind):
    """The mark for a state class: success, warning, error or info; `next` is where something goes on."""
    if utf8_terminal():
        return {"success": "✓", "warning": "!", "error": "✗", "info": "i", "next": "→"}[kind]
    return {"success": "[OK]", "warning": "[!]", "error": "[X]", "info": "[i]", "next": "[>]"}[kind]


def rule(width):
    """Heading underline."""
    return ("─" if utf8_terminal() else "-") * width


_KIND_STYLE = {"success": "green", "warning": "yellow", "error": "red"}

# One table of state labels. Terminal colours, notifications (33.1) and the
# diagnostic report all classify states through it.
STATE_CLASSES = {
    "success": ("DONE", "RUNNING", "VERIFIED", "COMPLETE", "REMOVED",
                "REVERTED", "UNMOUNTED", "READY", "PASS", "OK", "SENT",
                "HEALTHY", "UP", "DEPLOYED"),
    "warning": ("PENDING", "STOPPED", "STALE", "NOT VERIFIED", "NOT USED",
                "SKIPPED", "PRESERVED", "MANUAL_REVIEW",
                "MANUAL_ACTION_REQUIRED", "REQUIRES_EXPLICIT_DATA_CONFIRMATION",
                "INCOMPLETE", "UNKNOWN", "NOT READY", "WARNING", "CREATED",
                "EXITED", "PAUSED", "RESTARTING", "REMOVING"),
    "error": ("FAILED", "FAIL", "FAILED_UNMOUNT", "ERROR", "UNREACHABLE", "CRITICAL",
              "DEAD", "UNHEALTHY"),
}
_STATUS_COLORS = STATE_CLASSES  # name kept for existing callers and tests


def state_kind(value):
    """Class of a state label: success, warning, error, or info for anything else."""
    normalized = value.strip().rstrip(":").upper()
    for kind, labels in STATE_CLASSES.items():
        if normalized in labels or any(normalized.startswith(label + "_") for label in labels):
            return kind
    return "info"


def display_width(value):
    """Return the terminal column width of a Unicode string."""
    width = 0
    for character in _ANSI.sub('', value):
        if unicodedata.combining(character):
            continue
        width += 2 if unicodedata.east_asian_width(character) in ("W", "F") else 1
    return width


# ---------------------------------------------------------------------------
# Blank-line state. Every `section` in a bash script is a separate Python
# process, so "the last line was blank" has to survive between processes.
# terminal.sh exports MLSK_OUT_STATE (a one-byte file) for the whole run.
# ---------------------------------------------------------------------------

_last_blank = False


def _state_path():
    return os.environ.get("MLSK_OUT_STATE") or None


_private_rows = None  # inside `private_screen`: how many rows were written so far


def _on_screen(stream):
    """False when the text goes to /dev/null, into a variable or to another program: it says nothing about the last
    line on the screen. terminal.sh names the two streams of the run in MLSK_OUT_SCREEN (device:inode)."""
    screen = os.environ.get("MLSK_OUT_SCREEN", "").split()
    if not screen or not _state_path():
        return True
    try:
        if stream.isatty():
            return True
        info = os.fstat(stream.fileno())
    except (AttributeError, OSError, ValueError):
        return True
    return f"{info.st_dev}:{info.st_ino}" in screen


def _was_blank(stream=None):
    path = _state_path() if stream is None or _on_screen(stream) else None
    if path:
        try:
            with open(path, "r") as stream:
                return stream.read(1) == "1"
        except OSError:
            pass
    return _last_blank


def _remember(blank, stream=None):
    global _last_blank
    _last_blank = blank
    path = _state_path() if stream is None or _on_screen(stream) else None
    if path:
        try:
            # Never O_CREAT: a removed file stays removed, and root may not open a file of another user in /tmp with it.
            state = os.open(path, os.O_WRONLY | os.O_TRUNC)
        except OSError:
            return
        try:
            os.write(state, b"1" if blank else b"0")
        finally:
            os.close(state)


@contextlib.contextmanager
def same_screen(owner=None):
    """What the environment of another program of melSanKel needs: then it knows whether the last line is blank, and so does this one
    afterwards. `owner`: the account it runs as."""
    if _state_path():
        yield {}
        return
    import tempfile
    with tempfile.NamedTemporaryFile('w+', prefix='mlsk-screen-') as file:
        file.write('1' if _last_blank else '0')
        file.flush()
        if owner is not None:
            os.chown(file.name, owner, -1)
        yield {'MLSK_OUT_STATE': file.name}
        with open(file.name) as after:
            _remember(after.read(1) == '1')


def _writable(text, stream):
    """What this terminal cannot show becomes a question mark. A letter such as č must not end a command."""
    encoding = getattr(stream, 'encoding', None) or 'utf-8'
    try:
        text.encode(encoding)
        return text
    except UnicodeEncodeError:
        return text.encode(encoding, 'replace').decode(encoding)


def _emit(lines, *, file=None, end='\n', flush=False):
    """Print lines, dropping blank lines that would double up an earlier one."""
    stream = file if file is not None else sys.stdout
    previous_blank = _was_blank(stream)
    kept = []
    for line in lines:
        if line.strip() == '':
            if previous_blank:
                continue
            kept.append('')
            previous_blank = True
        else:
            kept.append(line)
            previous_blank = False
    if not kept:
        return
    count_rows('\n'.join(kept), stream)
    print(_writable('\n'.join(kept), stream), end=end, file=stream, flush=flush)
    _remember(previous_blank if end.endswith('\n') else False, stream)


def after_input():
    """The user pressed Enter, so the last line on screen is not blank.

    Without this a heading right after a prompt would lose its blank line.
    """
    _remember(False)


def after_ctrl_c():
    """Ctrl+C that no question of ours took: the terminal wrote ^C after the last line, and what follows needs a line of its own (140)."""
    if _was_blank():
        sys.stdout.write('\n')
        sys.stdout.flush()
        _remember(False)


def printed_elsewhere():
    """Another program wrote to the screen: its last line was not blank, so the next blank line is written."""
    _remember(False)


def blank_line(*, file=None):
    """One blank line unless the previous line is already blank."""
    _emit([''], file=file)


# ---------------------------------------------------------------------------
# Text
# ---------------------------------------------------------------------------

def wrap_text(value, *, initial_indent="", subsequent_indent="", width=None):
    """Wrap authored lines without counting ANSI sequences as terminal columns."""
    width = width or max(12, shutil.get_terminal_size((80, 24)).columns)
    result = []
    for paragraph in value.split('\n'):
        if not paragraph:
            result.append('')
            continue
        # A coloured line starts with the colour code and then its spaces: the code is not part of the indentation.
        leading = re.match(r'(?:\x1b\[[0-9;]*m|\s)*', paragraph).group()
        mark = _ITEM.match(paragraph[len(leading):])
        continuation = subsequent_indent or initial_indent + _ANSI.sub('', leading) + ' ' * (len(mark.group()) if mark else 0)
        line = initial_indent + leading
        for token in re.findall(r'[^\S\xa0]+|[\S\xa0]+', paragraph[len(leading):]):
            if token.isspace():
                line += token
            else:
                if display_width(line + token) > width and _ANSI.sub('', line).strip():
                    result.append(line.rstrip())
                    line = continuation
                if display_width(token) > max(1, width - display_width(line)):
                    for character in re.findall(r'\x1b\[[0-9;]*m|.', token):
                        if display_width(line + character) > width and _ANSI.sub('', line).strip():
                            result.append(line.rstrip())
                            line = continuation
                        line += character
                    continue
                line += token
        result.append(line.rstrip())
    return '\n'.join(result).replace('\xa0', ' ')


def name_list(values):
    """`Beszel, What's Up Docker`, for the screen: a line breaks between the names, never inside one."""
    return ', '.join(str(value).replace(' ', '\xa0') for value in values)


def output(*values, sep=' ', end='\n', file=None, flush=False):
    """Ordinary user-facing text, wrapped while retaining authored indentation."""
    text = wrap_text(sep.join(str(value) for value in values))
    _emit(text.split('\n'), file=file, end=end, flush=flush)


def indented(value):
    """The same text with every line that starts at the edge moved to the common indentation."""
    return '\n'.join(INDENT + line if line and not _ANSI.sub('', line)[:1].isspace() else line for line in value.split('\n'))


def wrapped(value, *, initial_indent="", subsequent_indent=""):
    """Write text to the current terminal width while retaining authored breaks."""
    output(wrap_text(value, initial_indent=initial_indent, subsequent_indent=subsequent_indent))


def literal(*lines, indent="  ", file=None, style=None):
    """Print lines exactly as given: never wrapped, never re-indented.

    For values that must stay copyable, such as the recovery key (R2).
    """
    stream = file if file is not None else sys.stdout
    rendered = [indent + (color(line, style, file=stream) if style else line) for line in lines]
    _emit(rendered, file=stream)


def _terminal_size(stream):
    try:
        return os.get_terminal_size(stream.fileno())
    except (AttributeError, OSError, ValueError):
        return shutil.get_terminal_size((80, 24))


def count_rows(text, stream=None):
    """Add the rows this text takes on the screen to the ones `private_screen` erases. A question counts with its Enter."""
    global _private_rows
    if _private_rows is None:
        return
    columns_ = max(1, _terminal_size(stream if stream is not None else sys.stdout).columns)
    _private_rows += sum(max(1, -(-display_width(_ANSI.sub('', line)) // columns_)) for line in text.split('\n'))


@contextlib.contextmanager
def private_screen(*, file=None):
    """A place for a secret that is shown once; yields True when the terminal can remove it again.

    The text is written below the earlier one, and at the end exactly its rows are erased. Nothing is cleared or switched:
    some terminals keep a cleared or a separate screen in their history (Windows Terminal left an empty page there).
    What does not fit on the screen moves into the history, so a very small terminal gets the alternate screen.
    Without an interactive terminal the text is printed in place and stays.
    """
    global _private_rows
    stream = file if file is not None else sys.stdout
    live = stream.isatty() and os.environ.get("TERM") not in (None, "", "dumb")
    if not live:
        yield False
        return
    size = _terminal_size(stream)
    fits = size.lines >= (18 if size.columns >= 80 else 30)
    before = _was_blank(stream)
    if fits:
        _private_rows = 0
    else:
        stream.write("\033[?1049h\033[2J\033[H")
        stream.flush()
        _remember(True)
    try:
        yield True
    finally:
        rows, _private_rows = _private_rows, None
        if fits:
            stream.write(f"\r\033[{rows}A\033[J" if rows else "")
        else:
            stream.write("\033[2J\033[H\033[?1049l")
        stream.flush()
        _remember(before)


def heading(title, *, file=None):
    """Bold title with an underline: `STEP 3/10: TAILSCALE`, no colour."""
    stream = file if file is not None else sys.stdout
    title = title.upper() if not title.startswith('melSanKel') else 'melSanKel' + title[9:].upper()
    blank_line(file=stream)
    _emit([color(title, "bold", file=stream), rule(display_width(title))], file=stream)
    blank_line(file=stream)


def note(value, *, indent="  ", file=None):
    """Secondary text (durations, meta data) in the dim attribute."""
    stream = file if file is not None else sys.stdout
    _emit([indent + color(value, "dim", file=stream)], file=stream)


def status(mark, message, kind, *, file=None):
    """Colour the status mark only; keep its message in the default colour.

    `mark` may be '✓', '  ✓' or '✗'; only its leading indentation counts, and it is
    never less than the common one. The glyph comes from the locale-aware symbol set.
    A long message goes on below its own text, not below the glyph.
    """
    stream = file if file is not None else sys.stdout
    lead = max(INDENT, mark[:len(mark) - len(mark.lstrip())], key=len)
    glyph = color(symbol(kind), _KIND_STYLE[kind], file=stream) if kind in _KIND_STYLE else symbol(kind)
    below = lead + ' ' * (len(symbol(kind)) + 1)
    first, *rest = str(message).split('\n')
    lines = wrap_text(f"{lead}{glyph} {first}", subsequent_indent=below).split('\n')
    for line in rest:
        lines.extend(wrap_text(below + line).split('\n') if line else [''])
    _emit(lines, file=stream)


def info(message, *, file=None):
    """A neutral line with the info symbol."""
    status('', message, 'info', file=file)


def status_text(value, kind, *, file=None):
    """Colour a status label only, leaving its surrounding output untouched."""
    if kind == "info":
        return value
    return color(value, _KIND_STYLE[kind], file=file)


def color_status(value, *, file=None):
    """Colour a recognised status token or a documented compound status."""
    kind = state_kind(value)
    return value if kind == "info" else status_text(value, kind, file=file)


def table(rows, *, head=None, file=None):
    """Rows of (state, name, detail): the state word first, in colour, then the columns below each other.

    `head` names the columns. A long detail goes on below itself. An address is never broken: when it does not
    fit, it stands on a line of its own.
    """
    stream = file if file is not None else sys.stdout
    rows = [(str(state), str(name), str(detail or '')) for state, name, detail in rows]
    measured = [*rows, tuple(head)] if head else rows
    first, second = (max((display_width(row[index]) for row in measured), default=0) for index in (0, 1))
    columns = max(40, shutil.get_terminal_size((80, 24)).columns)

    def show(state, name, detail, shown):
        start = f"{INDENT}{shown}{' ' * (first - display_width(state))}  {name}"
        left = len(INDENT) + first + 2 + second + 2
        if not detail:
            return [start.rstrip()]
        line = start + ' ' * (second - display_width(name)) + '  ' + detail
        if display_width(line) <= columns:
            return [line]
        if '://' in detail and ' ' not in detail or columns - left < 24:
            below = ' ' * (len(INDENT) + first + 2)
            return [start, *([below + detail] if ' ' not in detail else wrap_text(detail, initial_indent=below, width=columns).split('\n'))]
        return wrap_text(line, subsequent_indent=' ' * left, width=columns).split('\n')

    lines = show(*head, head[0]) if head else []
    for state, name, detail in rows:
        lines.extend(show(state, name, detail, color_status(state, file=stream)))
    _emit(lines, file=stream)


def color_container_status(value):
    """Colour Docker's state word and optional health label only."""
    match = re.match(r"^(Up|Exited|Created|Restarting|Paused|Dead|Removing)(?=\s|$)", value, re.IGNORECASE)
    if match:
        label = match.group(1)
        kind = "success" if label.lower() == "up" else "error" if label.lower() == "dead" else "warning"
        value = status_text(label, kind) + value[match.end():]
    return re.sub(
        r"\((healthy|unhealthy)\)",
        lambda item: "(" + status_text(item.group(1), "success" if item.group(1).lower() == "healthy" else "error") + ")",
        value, flags=re.IGNORECASE,
    )


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

WHERE = {
    "server": "Run on the server:",
    "computer": "Run on your computer:",
}


def command_block(*commands, indent=COMMAND_INDENT, file=None, where=None):
    """Print commands one per line: two columns further in than the text above, cyan, no frame, never wrapped.

    A frame would be copied together with the command when selecting with the
    mouse (T30). `where` names the machine that runs the commands: "server",
    "computer" or any short sentence.
    """
    stream = file if file is not None else sys.stdout
    lines = []
    if where:
        lines.append(INDENT + WHERE.get(where, where))
    lines.extend(indent + color(line, "cyan", file=stream)
                 for command in commands for line in str(command).split('\n'))
    _emit(lines, file=stream)


def web_address(url, *, file=None):
    """An address the person opens in the browser: on its own, with a blank line above and below."""
    blank_line(file=file)
    command_block(url, file=file)
    blank_line(file=file)


def columns(rows, *, indent=INDENT, file=None):
    """Rows of (label, text): the texts below each other, also the lines a long text goes on with. An empty label is a blank line."""
    stream = file if file is not None else sys.stdout
    width = max((display_width(label) for label, _ in rows), default=0) + 2
    lines = []
    for label, text in rows:
        lines.extend(wrap_text(indent + label + ' ' * (width - display_width(label)) + text, subsequent_indent=' ' * (len(indent) + width)).split('\n')
                     if label else [''])
    _emit(lines, file=stream)


def grid(names, *, indent=COMMAND_INDENT, file=None):
    """Short names below and beside each other, in as few lines as the terminal allows; read from the top down."""
    stream = file if file is not None else sys.stdout
    width = shutil.get_terminal_size((80, 24)).columns
    for rows in range(1, len(names) + 1):
        parts = [names[start:start + rows] for start in range(0, len(names), rows)]
        widths = [max(display_width(name) for name in part) for part in parts]
        if rows == len(names) or len(indent) + sum(widths) + 3 * (len(widths) - 1) <= width:
            _emit([(indent + '   '.join(part[row] + ' ' * (size - display_width(part[row])) for part, size in zip(parts, widths) if row < len(part))).rstrip()
                   for row in range(rows)], file=stream)
            return


def check_rows(sections, *, file=None):
    """The answers of checks by subject. `sections`: (title, rows); a row is (checked, name, lines), one value per line.

    What was checked has the mark of success. What was not has none, but its texts stand in the same column. Returns how wide a
    name at the common indentation must be for its text to stand in that column as well.
    """
    stream = file if file is not None else sys.stdout
    width = max((display_width(name) for _, rows in sections for _, name, _ in rows), default=0)
    blank = ' ' * (len(symbol('success')) + 1)
    for title, rows in sections:
        blank_line(file=stream)
        output('  ' + title, file=stream)
        table = []
        for checked, name, (first, *more) in rows:
            padded = name + ' ' * (width - display_width(name))
            table.append((color(symbol('success'), 'green', file=stream) + ' ' + padded if checked else padded + blank, first))
            table += [(blank + ' ' * width, line) for line in more]
        columns(table, indent='    ', file=stream)
    return len(INDENT) + len(blank) + width


def help_rows(rows, *, file=None, column=None):
    """Commands left, descriptions right, wrapped below themselves.

    On a narrow terminal the column is only as wide as the longest command; when a description would
    still get under 24 columns, it stands below its command. `column`: where the descriptions of a page start in all its sections.
    """
    stream = file if file is not None else sys.stdout
    width = shutil.get_terminal_size((80, 24)).columns
    longest = max((len(command) for command, _ in rows), default=0)
    column = max(column if column and width - 2 - column >= 24 else 48 if width >= 100 and not column else 0, longest + 2)
    beside = width - 2 - column >= 24
    lines = []
    for command, description in rows:
        shown = INDENT + color(command, "cyan", file=stream)
        if beside:
            lines.extend(wrap_text(shown + ' ' * (column - len(command)) + description, subsequent_indent=' ' * (2 + column)).split('\n'))
        else:
            lines.append(shown)
            lines.extend(wrap_text(description, initial_indent='      ', subsequent_indent='      ').split('\n'))
    _emit(lines, file=stream)


def help_page(text):
    """A page of help from a shell script: `# TITLE`, `command<TAB>description`, `> command` on its own or a line of text."""
    rows = []
    column = max((len(line.partition('\t')[0]) for line in text.splitlines() if '\t' in line), default=0) + 2

    def flush():
        if rows:
            help_rows(rows, column=column)
            rows.clear()
    for line in text.splitlines():
        command, tab, description = line.partition('\t')
        if tab:
            rows.append((command, description))
            continue
        flush()
        if line.startswith('# '):
            heading(line[2:])
        elif line.startswith('> '):
            command_block(line[2:])
        else:
            output(indented(line))
    flush()


def error(message, *, log=None, step=None, resume=None, file=None):
    """The one error block: the message, where to read more, one way on.

      ✗ message
      Details: /path/install-details.log (step S07)
      Resume:
        bash install.sh continue
    """
    stream = file if file is not None else sys.stderr
    status("", message, "error", file=stream)
    if log:
        where = f" (step {step})" if step else ""
        output(f"  Details: {color(str(log), 'cyan', file=stream)}{where}", file=stream)
    if resume:
        output("  Resume:", file=stream)
        command_block(resume, file=stream)


# ---------------------------------------------------------------------------
# Durations and progress
# ---------------------------------------------------------------------------

def format_duration(seconds):
    """`4 s`, `42 s`, `3 min 5 s`, `1 h 2 min`."""
    whole = int(round(max(0.0, float(seconds))))
    if whole < 60:
        return f"{whole} s"
    minutes, rest = divmod(whole, 60)
    if minutes < 60:
        return f"{minutes} min {rest} s" if rest else f"{minutes} min"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes} min" if minutes else f"{hours} h"


def format_age(seconds):
    """How long ago: `just now`, `12 min ago`, `3 h ago`, `1 day ago`, `5 days ago`."""
    whole = max(0, int(seconds))
    if whole < 90:
        return "just now"
    if whole < 3600:
        return f"{whole // 60} min ago"
    if whole < 86400:
        return f"{whole // 3600} h ago"
    return "1 day ago" if whole < 2 * 86400 else f"{whole // 86400} days ago"


def format_time(moment):
    """`2027-03-24 19:02` in the time zone of the server, for a timestamp or a datetime with a zone."""
    if not isinstance(moment, datetime.datetime):
        moment = datetime.datetime.fromtimestamp(moment)
    elif moment.tzinfo is not None:
        moment = moment.astimezone()
    return moment.strftime("%Y-%m-%d %H:%M")


# The verb of a line while it runs and when it is done: `Downloading x` becomes `Downloaded x`.
_DONE = {"Adding": "Added", "Checking": "Checked", "Copying": "Copied", "Downloading": "Downloaded", "Installing": "Installed",
         "Looking": "Looked", "Removing": "Removed", "Restarting": "Restarted", "Starting": "Started", "Stopping": "Stopped", "Updating": "Updated"}


def done_text(label):
    """The label of a finished step in the past tense; an unknown verb stays as it is."""
    first, space, rest = label.partition(" ")
    return _DONE.get(first, first) + space + rest


_HIDDEN_CURSOR = False


def _show_cursor(stream):
    global _HIDDEN_CURSOR
    if _HIDDEN_CURSOR:
        try:
            stream.write("\033[?25h")
            stream.flush()
        except (OSError, ValueError):
            pass
        _HIDDEN_CURSOR = False


class Progress:
    """An active operation: label first, then a spinner with elapsed time.

    - The first line is printed at once (under 100 ms).
    - On a terminal, after `quiet_for` seconds the line turns into a spinner
      with the elapsed time and an optional note on what is being checked.
    - Without a terminal one line is printed per step, plus a sign of life
      every `keepalive` seconds.
    - The cursor is always restored, including on Ctrl+C.
    """

    listed = False  # one line of a list where the others have a time: then a very short one says so too

    def __init__(self, label, *, file=None, indent="  ", quiet_for=3.0, keepalive=60.0):
        self.label = label
        self.stream = file if file is not None else sys.stdout
        self.indent = indent
        self.quiet_for = quiet_for
        self.keepalive = keepalive
        self.detail = ""
        self.started = 0.0
        self.live = colors_enabled(self.stream)
        self._stop = threading.Event()
        self._thread = None
        self._spinning = False

    @property
    def elapsed(self):
        return time.monotonic() - self.started

    def note(self, text):
        """Say what is being checked during a long wait."""
        self.detail = text

    def __enter__(self):
        self.started = time.monotonic()
        if self.live:
            self.stream.write(f"{self.indent}{self.label} ...")
            self.stream.flush()
            _remember(False)
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        return self

    def _frames(self):
        return "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏" if utf8_terminal() else "|/-\\"

    def _line(self, frame):
        extra = f" - {self.detail}" if self.detail else ""
        return f"{self.indent}{frame} {self.label} ({format_duration(self.elapsed)}){extra}"

    def _run(self):
        global _HIDDEN_CURSOR
        if self.live:
            if self._stop.wait(self.quiet_for):
                return
            self._spinning = True
            self.stream.write("\033[?25l")
            _HIDDEN_CURSOR = True
            atexit.register(_show_cursor, self.stream)
            frames = self._frames()
            index = 0
            while not self._stop.is_set():
                columns = max(20, shutil.get_terminal_size((80, 24)).columns)
                text = self._line(frames[index % len(frames)])
                if display_width(text) >= columns:
                    text = text[:columns - 2]
                self.stream.write("\r" + text + "\033[K")
                self.stream.flush()
                index += 1
                self._stop.wait(0.1)
        else:
            while not self._stop.wait(self.keepalive):
                extra = f" - {self.detail}" if self.detail else ""
                output(f"{self.indent}{self.label} ... still running ({format_duration(self.elapsed)}){extra}",
                       file=self.stream, flush=True)

    def _finish(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1)
        if self.live:
            self.stream.write("\r\033[K")
            _show_cursor(self.stream)
            self.stream.flush()

    def done(self, ok=True, detail=None):
        """Replace the progress line with its result line. Without `detail` the label itself, in the past tense."""
        self._finish()
        duration = format_duration(self.elapsed)
        suffix = f" ({duration})" if self.elapsed >= 1 else " (under 1 s)" if ok and self.listed else ""
        text = (detail or (done_text(self.label) if ok else self.label)) + suffix
        status(self.indent, text, "success" if ok else "error",
               file=self.stream if ok else sys.stderr)

    def clear(self):
        """End without a result line: the step is only a part of one that is shown."""
        self._finish()

    def __exit__(self, exc_type, exc, traceback):
        if self._thread is not None and self._thread.is_alive():
            self._finish()
        return False


# ---------------------------------------------------------------------------
# Entry point for shell scripts (scripts/terminal.sh)
# ---------------------------------------------------------------------------

def _usage():
    raise SystemExit('Unknown terminal formatting action.')


def _option(values, name):
    """Remove `--name VALUE` from values and return VALUE (or None)."""
    if name in values:
        index = values.index(name)
        if index + 1 >= len(values):
            _usage()
        value = values[index + 1]
        del values[index:index + 2]
        return value
    return None


if __name__ == '__main__':
    if len(sys.argv) < 2:
        _usage()
    action, *values = sys.argv[1:]
    if action == 'commands':
        where = _option(values, '--where')
        command_block(*values, where=where)
    elif action == 'heading':
        heading(' '.join(values))
    elif action == 'blank':
        blank_line()
    elif action == 'address':
        web_address(values[0])
    elif action == 'text':
        output(indented(' '.join(values) if values else sys.stdin.read().rstrip('\n')))
    elif action == 'help':
        help_page(sys.stdin.read())
    elif action == 'columns':
        columns([tuple(line.split('\t', 1)) if '\t' in line else ('', '') for line in sys.stdin.read().strip('\n').split('\n')])
    elif action == 'literal':
        literal(*values)
    elif action == 'note':
        note(' '.join(values))
    elif action == 'status':
        kind = values[0]
        if kind not in _KIND_STYLE and kind != 'info':
            _usage()
        if kind == 'info':
            info(' '.join(values[1:]))
        else:
            status('', ' '.join(values[1:]), kind)
    elif action == 'error':
        log = _option(values, '--log')
        step = _option(values, '--step')
        resume = _option(values, '--resume')
        error(' '.join(values), log=log, step=step, resume=resume)
    elif action == 'duration':
        print(format_duration(float(values[0])))
    else:
        _usage()
