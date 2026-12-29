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
    return sorted((module for module in modules() if hasattr(module, 'EXTRA')), key=lambda module: getattr(module, 'EXTRA_ORDER', module.ORDER))


def listed(text: str) -> list[str]:
    """`nextcloud, paperless` as a person writes it; `none` is an empty list."""
    return [] if text.strip() == NONE else [name.strip() for name in text.split(',')]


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
    """What is wrong with a saved or prepared answer; it has to be in the form that `read` makes."""
    found, wrong = module.OPTION['read'](value if isinstance(value, str) else '')
    return wrong


def option_value(module, text: str) -> str:
    return module.OPTION['read'](text)[0]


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
    from terminal_format import blank_line, command_block
    from terminal_format import output as print
    if not hasattr(module, 'OPTION'):
        return {}
    option = module.OPTION
    if 'choose' in option:
        return {option['key']: option['choose']()}
    print('  ' + option['question'])
    if 'note' in option:
        print('  ' + option['note'])
    print('  ' + option['link_text'])
    blank_line()
    command_block(option['link'], indent='  ')
    blank_line()
    typed = interaction.ask(option['ask'], called=option['called'], check=lambda text: option['read'](text)[1])
    return {option['key']: option['read'](typed)[0]}
