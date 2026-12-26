"""The optional services (`Which extras do you want?`, `mlsk extra`): files in src/services/ with EXTRA or EXTRA_OF.

The choice is in the settings, `[extras]`: `services` holds the IDs with commas between them, or `none`, and every answer to the
question of a service (`OPTION`) is next to it under its key."""
import plugins

NONE = 'none'


def modules() -> list:
    """Every service that is not there unless it is chosen."""
    return [module for module in plugins.load('services') if hasattr(module, 'EXTRA') or hasattr(module, 'EXTRA_OF')]


def offered() -> list:
    """Those that a person chooses in a list. One with EXTRA_OF has a command of its own."""
    return [module for module in modules() if hasattr(module, 'EXTRA')]


def saved(config) -> dict:
    return (config or {}).get('extras') or {'services': NONE}


def chosen(config) -> list[str]:
    value = saved(config).get('services', NONE)
    return [] if value == NONE else value.split(',')


def with_added(config, name: str, answers=None) -> dict:
    names = chosen(config)
    return {**saved(config), **(answers or {}), 'services': ','.join([*names, *([] if name in names else [name])])}


def without(config, *names) -> dict:
    """The answers stay: a service that is added again with its old data goes on with them."""
    return {**saved(config), 'services': ','.join(item for item in chosen(config) if item not in names) or NONE}


def option_problem(module, value) -> str | None:
    known = [name for name, _ in module.OPTION['choices']]
    names = value.split(',') if isinstance(value, str) else ['']
    return None if len(names) == len(set(names)) and set(names) <= set(known) else 'one or more of ' + ', '.join(known) + ' with commas between them is expected.'


def problem(config) -> str | None:
    """What is wrong with the saved choice."""
    names, known = chosen(config), {module.ID: module for module in modules()}
    if len(names) != len(set(names)) or not set(names) <= set(known):
        return 'Unknown extra service.'
    for name in names:
        module = known[name]
        if getattr(module, 'EXTRA_OF', name) not in names:
            return f'{module.LABEL} needs {known[module.EXTRA_OF].LABEL}.'
        if hasattr(module, 'OPTION') and option_problem(module, saved(config).get(module.OPTION['key'])):
            return f'The settings of {module.LABEL} are not complete.'
    return None


def ask_option(module) -> dict:
    """The one question of a service, as {key: value}."""
    import interaction
    from terminal_format import blank_line
    from terminal_format import output as print
    if not hasattr(module, 'OPTION'):
        return {}
    option = module.OPTION
    print('  ' + option['question'])
    print('  You can enter more numbers, for example 1 2.')
    blank_line()
    for number, (_, label) in enumerate(option['choices'], 1):
        print(f'  [{number}] {label}')
    blank_line()
    picked = interaction.choices([str(number) for number in range(1, len(option['choices']) + 1)])
    return {option['key']: ','.join(option['choices'][int(number) - 1][0] for number in picked)}
