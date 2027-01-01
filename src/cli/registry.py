"""The list of mlsk commands. Each area registers its own commands with `@command(...)`, so adding a command is
changing only the file of its area. `mlsk help` is built from the help rows the commands declare."""
from dataclasses import dataclass, field
from typing import Callable, Optional

# The order of the sections of `mlsk help`. A section appears only when a command has a row in it.
SECTIONS = ('GET STARTED', 'YOUR OWN APPS', 'START AND STOP', 'ACCOUNTS AND SERVICES', 'MAIL',
            'NOTIFICATIONS AND CHECKS', 'BACKUP AND MAINTENANCE', 'ADVANCED')
# The commands the installation runs for the owner (7.8). They still run as `mlsk NAME`; `mlsk help advanced` lists them.
HIDDEN_SECTION = 'ADVANCED'


# The short name of each section for `mlsk help TOPIC`.
TOPICS = {'GET STARTED': 'basics', 'YOUR OWN APPS': 'apps', 'START AND STOP': 'services',
          'ACCOUNTS AND SERVICES': 'accounts', 'MAIL': 'sending', 'NOTIFICATIONS AND CHECKS': 'notifications',
          'BACKUP AND MAINTENANCE': 'maintenance', 'ADVANCED': 'advanced'}
# What a person finds in each topic, for the short `mlsk help`. A section without a line here is shown with its title.
TOPIC_TEXT = {'basics': 'Checks, list, version, report', 'apps': 'Your own applications', 'services': 'Start, stop, restart, logs',
              'accounts': 'Vaultwarden, new people, updates', 'sending': 'Mail to people, printers and cameras', 'notifications': 'ntfy, Telegram, checks of the server',
              'maintenance': 'Backups, repair, clean up, uninstall', 'advanced': 'What the installation runs for you'}
# The commands most people need, in the words of a person who does not know the others.
EVERY_DAY = (('mlsk status', 'The state of the server on one page'),
             ('mlsk list', 'Your services and their addresses'),
             ('mlsk doctor', 'Finds out why something does not work'),
             ('mlsk updates', 'Shows which services have an update'),
             ('mlsk restart SERVICE', 'Restarts one service'),
             ('mlsk logs SERVICE', 'Shows what a service writes'),
             ('sudo mlsk backup now', 'Makes a backup now'))


def topic_of(title):
    return TOPICS.get(title, title.lower().replace(' ', '-'))


@dataclass
class Command:
    name: str
    handler: Callable
    setup: Optional[Callable] = None      # (parser) -> None; adds the arguments of the command
    help: Optional[str] = None            # one line for argparse
    internal: bool = False                # run as `mlsk internal NAME`, not listed in the help
    runtime: bool = True                  # load the saved settings before the handler runs
    docker: bool = False                  # does nothing useful without Docker: a session without access is told so first
    rows: list = field(default_factory=list)  # (section, order, usage, description) lines of `mlsk help`
    also: tuple = ()                      # other words that people type for it; they only lead to it


_COMMANDS: dict[str, Command] = {}


def command(name, *, setup=None, help=None, internal=False, runtime=True, docker=False, rows=(), also=()):
    """Decorator for the function that runs a command. The function takes the parsed arguments."""
    def register(handler):
        if name in _COMMANDS:
            raise RuntimeError(f"the command '{name}' is registered twice")
        _COMMANDS[name] = Command(name, handler, setup, help, internal, runtime, docker, list(rows), tuple(also))
        return handler
    return register


def get(name):
    return _COMMANDS[name]


def visible():
    return [c for c in _COMMANDS.values() if not c.internal]


def similar(word, most=3):
    """The commands that somebody may have meant, the likeliest first."""
    import difflib
    word, known = word.casefold(), [c for c in visible() if c.rows]
    close = difflib.get_close_matches(word, [c.name for c in known], n=most, cutoff=0.6)
    found = [*(c for c in known if word in c.also), *(next(c for c in known if c.name == name) for name in close),
             *(c for c in known if any(word in usage.casefold().split() for _, _, usage, _ in c.rows))]
    return list({c.name: c for c in found}.values())[:most]


def internal():
    return [c for c in _COMMANDS.values() if c.internal]


def help_sections(advanced=False):
    """[(title, [(usage, description), ...]), ...] in the order of SECTIONS and of the row numbers.

    The advanced section is only included when asked for (`mlsk help all` and `mlsk help advanced`)."""
    found = {title: [] for title in SECTIONS}
    for c in _COMMANDS.values():
        for section, order, usage, description in c.rows:
            found[section].append((order, usage, description))
    return [(title, [(u, d) for _, u, d in sorted(rows)]) for title, rows in found.items()
            if rows and (advanced or title != HIDDEN_SECTION)]
