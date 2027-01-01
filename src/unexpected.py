"""An error that nobody thought of (finding 128). The person gets three lines instead of a page of code; the page is saved for the report."""
import os
import sys
import traceback
from pathlib import Path

NAME = '_lab/unexpected.log'
HERE = Path(__file__).resolve().parent


def where(error: BaseException) -> str:
    """`TypeError in cli/base.py, line 30`: the last place in the code of melSanKel, not in that of Python."""
    ours = [frame for frame in traceback.extract_tb(error.__traceback__) if Path(frame.filename).resolve().is_relative_to(HERE)]
    return error.__class__.__name__ + (f' in {Path(ours[-1].filename).resolve().relative_to(HERE)}, line {ours[-1].lineno}' if ours else '')


def save(root, error: BaseException, arguments=()) -> bool:
    import datetime

    import catalogue
    import redact
    text = f'== {datetime.datetime.now().isoformat(timespec="seconds")} mlsk {" ".join(arguments[:2])} ==\n' + ''.join(traceback.format_exception(error))
    try:
        file = os.open(Path(root) / NAME, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        with os.fdopen(file, 'w') as stream:
            if os.geteuid() == 0:
                os.fchown(file, catalogue.USER_UID, catalogue.USER_GID)
            stream.write(redact.redact(text) + '\n')
    except OSError:
        return False
    return True


def tell(root, error: BaseException, arguments=()) -> None:
    """Raises the error again when it cannot be saved: then the page of code is all there is."""
    from terminal_format import blank_line, command_block, output, status
    if not save(root, error, arguments):
        raise error
    status('', 'This is a mistake in melSanKel, not yours\n' + where(error), 'error', file=sys.stderr)
    blank_line(file=sys.stderr)
    output('  The details are saved. Make a report and send it to the developer:', file=sys.stderr)
    blank_line(file=sys.stderr)
    command_block('bash install.sh report', file=sys.stderr)


def saved(root, lines: int = 120) -> str:
    """The end of the file, for the report."""
    try:
        return '\n'.join((Path(root) / NAME).read_text(errors='replace').splitlines()[-lines:])
    except OSError:
        return ''
