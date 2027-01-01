"""Small, explicit melSanKel operations on the core services."""
import argparse
import contextlib
import importlib
import os
import re
import select
import subprocess
import sys
import tarfile
from pathlib import Path
import acting
import docker_access
import interaction
import cli.base as base
import plugins
import cli.registry as registry
from terminal_format import blank_line, color as _terminal_color, status as _status, columns as _columns, heading as _heading, help_rows as _help_rows, command_block as _commands
from terminal_format import output as print

# Every file of cli/ except these is an area that registers commands: a new area is one new file.
_NOT_AREAS = {'__init__', 'base', 'main', 'registry'}
AREAS = tuple(sorted(p.stem for p in Path(__file__).resolve().parent.glob('*.py') if p.stem not in _NOT_AREAS))


def _load_areas():
    for name in AREAS:
        importlib.import_module('cli.' + name)


_load_areas()  # at import, so that the decorators run before anything is patched or parsed


def help_message():
    """`mlsk help`: the commands for every day, and where all the others are."""
    _load_areas()
    _heading('EVERY DAY')
    _columns([(_terminal_color(command, 'cyan'), text) for command, text in registry.EVERY_DAY])
    _heading('MORE')
    topics = [(registry.topic_of(title), registry.TOPIC_TEXT.get(registry.topic_of(title), title.capitalize()))
              for title, _ in registry.help_sections(advanced=True)]
    _columns([(_terminal_color('mlsk help ' + name, 'cyan'), text)
              for name, text in [*topics, ('all', 'Every command'), ('COMMAND', 'One command, for example: mlsk help backup')]])


def help_all():
    """`mlsk help all`: every command, by section."""
    _load_areas()
    for title, rows in registry.help_sections(advanced=True):
        _heading(title)
        _help_rows(rows)


@registry.command('help', help=argparse.SUPPRESS, runtime=False, rows=[('GET STARTED', 10, 'mlsk help [COMMAND or TOPIC]', 'Show the commands for every day, one command, one topic, or all of them (mlsk help all)')])
def _run_help(a):
    help_message()


def _internal_arguments(a):
    """`mlsk internal NAME [arguments]`: a hidden command may have arguments of its own, read by its own parser."""
    command = registry.get(a.name)
    if not command.setup:
        if a.rest:
            raise SystemExit(f'mlsk internal {a.name} takes no arguments.')
        a.cmd = a.name
        return a
    parser = argparse.ArgumentParser(prog=f'mlsk internal {a.name}')
    command.setup(parser)
    own = parser.parse_args(a.rest)
    own.cmd = a.name
    return own


class Wrong(Exception):
    """What argparse says about a command that it cannot read."""


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Wrong(message)


def _first_row(command):
    return min(command.rows, key=lambda row: (len(row[2].split()), row[1]))


def _say_wrong(arguments, message):
    """In the words of a person, with the help of this command below it. Everything goes to the error output."""
    with contextlib.redirect_stdout(sys.stderr):
        name = arguments[0]
        command = next((c for c in registry.visible() if c.name == name), None)
        if command is None:
            found = registry.similar(name)
            _status('', f'There is no command "{name}".' + (' Did you mean:' if found else ''), 'error')
            blank_line()
            if found:
                _columns([(_terminal_color('mlsk ' + c.name, 'cyan'), _first_row(c)[3]) for c in found], indent='    ')
                blank_line()
            print('  All commands: mlsk help')
        else:
            # Python 3.15 puts `, maybe you meant 'add'?` between the word and the choices.
            unknown = re.search(r"invalid choice: '(.*?)'(?: \(choose|, maybe )|unrecognized arguments: (.*)", message, re.DOTALL)
            _status('', f'mlsk {name} ' + (f'does not know "{unknown[1] or unknown[2]}"' if unknown else 'needs more than that'
                                            if 'arguments are required' in message or 'expected one argument' in message else f'cannot be used like this: {message}'), 'error')
            if command.rows:
                help_topic(name)
    raise SystemExit(2)


def build_parser():
    """The parser of `mlsk` with every visible command (also read by the tab completion and by `mlsk help NAME`)."""
    _load_areas()
    p = _Parser(prog='mlsk', description=__doc__)
    sp = p.add_subparsers(dest='cmd', required=True)
    for command in registry.visible():
        q = sp.add_parser(command.name, **({'help': command.help} if command.help else {}))
        if command.setup:
            command.setup(q)
    # The commands the installation runs itself: hidden, not in `mlsk help` (35).
    q = sp.add_parser('internal')
    q.add_argument('name', choices=[command.name for command in registry.internal()])
    q.add_argument('rest', nargs=argparse.REMAINDER)
    return p, sp


def _other_options(command):
    """The options of a command that no line of its help shows, for example `--full`."""
    if not command.setup:
        return []
    parser = argparse.ArgumentParser(add_help=False)
    command.setup(parser)
    shown = ' '.join(usage for _, _, usage, _ in command.rows)
    return [option for action in parser._actions for option in action.option_strings if option.startswith('--') and option not in shown]


def help_topic(name):
    """`mlsk help NAME`: one command, the commands of one section, or all of them."""
    _load_areas()
    name = name.strip().lower()
    if name == 'all':
        help_all()
        return
    command = next((c for c in registry.visible() if c.name == name), None)
    if command is not None and command.rows:
        _heading('mlsk ' + command.name)
        rows = [(usage, description) for _, _, usage, description in sorted(command.rows, key=lambda r: (r[0], r[1]))]
        _help_rows(rows, column=max(len(usage) for usage, _ in rows) + 2)
        options = _other_options(command)
        if options:
            print()
            print('  Other options: ' + ', '.join(options))
        return
    for title, rows in registry.help_sections(advanced=True):
        if registry.topic_of(title) == name:
            _heading(title)
            _help_rows(rows)
            return
    topics = ', '.join([*(registry.topic_of(title) for title, _ in registry.help_sections(advanced=True)), 'all'])
    base.abort(f"There is no command or topic '{name}'. Topics: {topics}.", 'mlsk help')


def _sign_in():
    """(user, address) of the SSH command that opens a new session."""
    config = base.load_setup()
    return config['system']['username'], config['network']['host_ip']


def main():
    if len(sys.argv) == 3 and sys.argv[1] == 'help' and not sys.argv[2].startswith('-'):
        help_topic(sys.argv[2])
        return
    if len(sys.argv) == 1 or sys.argv[1] in ('help', '-h', '--help'):
        help_message()
        return
    if sys.argv[1] not in ('uninstall', 'clean'):
        plugins.stop_if_broken()  # an uninstall must work even with a broken plugin
    arguments = sys.argv[1:]
    listed = next((c for c in registry.visible() if c.name == arguments[0] and c.rows), None)
    if listed and (arguments[1:] == ['help'] or {'-h', '--help'} & {*arguments[1:]}):
        help_topic(listed.name)
        return
    p, _ = build_parser()
    try:
        a = p.parse_args()
    except Wrong as wrong:
        if arguments[0] == 'internal':
            _status('', f'mlsk internal: {wrong}', 'error', file=sys.stderr)
            raise SystemExit(2)
        _say_wrong(arguments, str(wrong))
    acting.as_root(arguments)
    if a.cmd == 'internal':
        a = _internal_arguments(a)
    command = registry.get(a.cmd)
    if command.docker and docker_access.session_is_older():
        base.abort(docker_access.TEXT, *docker_access.reconnect(*_sign_in()))
    if command.runtime:
        base.apply_runtime()
    command.handler(a)


def reader_is_gone():
    """True when what this command writes goes to a pipe that nobody reads any more, as in `mlsk help | head`."""
    try:
        poll=select.poll();poll.register(sys.stdout.fileno(),0)
        return any(event&(select.POLLERR|select.POLLHUP) for _,event in poll.poll(0))
    except (OSError,ValueError,AttributeError):return False


def entry():
    """Run main() and turn the expected errors into a message and an exit status."""
    try:
        try:main()
        finally:sys.stdout.flush()
    except BrokenPipeError as e:
        if not reader_is_gone():  # a connection of the command itself: an error like any other
            from terminal_format import error as _error
            _error(str(e));sys.exit(1)
        os.dup2(os.open(os.devnull,os.O_WRONLY),sys.stdout.fileno())
        sys.exit(128+13)  # as every program that SIGPIPE ends
    except (interaction.Paused,EOFError):
        # Only a step of the installation goes on with `install.sh continue`; any other command just ends.
        if os.environ.get('MLSK_PHASE') or sys.argv[1:2]==['internal'] and not os.environ.get('MLSK_ACCESS'):interaction.paused()
        else:blank_line();print('  Stopped.')
        sys.exit(3)
    except (OSError,ValueError,RuntimeError,subprocess.CalledProcessError,tarfile.TarError,EOFError) as e:
        from terminal_format import error as _error
        _error(str(e) if not isinstance(e,subprocess.CalledProcessError) else 'Command failed; check the output above.')
        if getattr(e,'commands',None):_commands(*e.commands,file=sys.stderr)
        sys.exit(1)
    except SystemExit as e:
        if isinstance(e.code,str):
            from terminal_format import error as _error
            _error(e.code);sys.exit(1)
        raise
    except KeyboardInterrupt:
        print('\n  Interrupted.',file=sys.stderr);sys.exit(130)
    except Exception as e:  # nobody thought of this one
        import unexpected
        unexpected.tell(base.ROOT,e,sys.argv[1:]);sys.exit(1)
