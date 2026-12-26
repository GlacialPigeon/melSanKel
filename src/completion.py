"""Tab completion of `mlsk` in bash (7.7).

The shell asks `mlsk internal complete -- WORDS`; the answer is read from the parser of `mlsk` itself, so a new
command or option is completed without a second list to keep up to date. Service names come from the registry
of the installation. Nothing here may print an error: a completion that fails shows nothing.
"""
import argparse
import json
from pathlib import Path

# Positional arguments that name a service or an application.
SLUG_ARGUMENTS = ('slug', 'service')
APP_ACTIONS_WITH_SLUG = ('deploy', 'remove', 'recover')


def slugs(root):
    try:
        entries = json.loads((Path(root) / '_lab/apps.json').read_text(encoding='utf-8'))
        return sorted(str(e['slug']) for e in entries if isinstance(e, dict) and e.get('slug'))
    except (OSError, ValueError, KeyError, TypeError):
        return []


def _subcommands(parser):
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return action.choices
    return {}


def _positionals(parser):
    return [a for a in parser._actions if not a.option_strings and not isinstance(a, (argparse._SubParsersAction, argparse._HelpAction))]


def candidates(parser, words, service_names, topics=()):
    """The words that can follow `words` (the last one is the part being typed, maybe empty)."""
    *done, typing = words if words else ['']
    current, spoken = parser, []
    for word in done:
        choices = _subcommands(current)
        if word in choices:
            current = choices[word]
            spoken.append(word)
            continue
        if not word.startswith('-'):
            spoken.append(word)
    found = []
    command = spoken[0] if spoken else ''
    if typing.startswith('-'):
        found = [o for a in current._actions for o in a.option_strings if o.startswith('--')]
    elif _subcommands(current):
        found = list(_subcommands(current))
        if current is parser:
            found = [name for name in found if name != 'internal']
    elif command == 'help':
        found = list(_subcommands(parser)) + list(topics) + ['all']
        found = [name for name in found if name != 'internal'] if len(spoken) == 1 else []
    else:
        plain = [w for w in spoken[1:] if w not in _subcommands(current)]
        index = len(plain)
        positionals = _positionals(current)
        if index < len(positionals):
            action = positionals[index]
            if action.choices:
                found = [str(c) for c in action.choices]
            elif action.dest in SLUG_ARGUMENTS or (command == 'app' and action.dest == 'file'
                                                   and plain and plain[0] in APP_ACTIONS_WITH_SLUG):
                found = list(service_names)
    return sorted({w for w in found if w.startswith(typing)})
