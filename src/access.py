"""How the services are reached from outside the own network: one file each in src/access_ways/, or not at all.

The choice is in the settings (`access.outside`): the IDs with commas between them, or `none`. In the own network the services work
without any of them: the domain leads to the address of the server (src/domain_address.py)."""
import plugins

NONE = 'none'


def saved(config) -> str:
    return (config or {}).get('access', {}).get('outside', NONE)


def chosen(config) -> list:
    names = saved(config).split(',')
    return [way for way in plugins.load('access_ways') if way.ID in names]


def uses(config, name: str) -> bool:
    return name in saved(config).split(',')


def valid(value) -> bool:
    known = {way.ID for way in plugins.load('access_ways')}
    names = value.split(',') if isinstance(value, str) else ['']
    return value == NONE or len(names) == len(set(names)) and set(names) <= known


def offered(provider: str) -> list:
    """The ways that work with a domain of this provider."""
    return [way for way in plugins.load('access_ways') if getattr(way, 'PROVIDER', provider) == provider]


def with_added(value: str, name: str) -> str:
    names = [] if value == NONE else value.split(',')
    return ','.join([*names, name]) if name not in names else value


def without(value: str, name: str) -> str:
    return ','.join(item for item in value.split(',') if item != name) or NONE


if __name__ == '__main__':  # the line below the heading of step 8, for the Bash part
    import sys
    import setup_config
    if sys.argv[1:] == ['restore']:  # what the backup holds is not asked again
        print(' '.join(way.RESTORE_NOTE for way in chosen(setup_config.load()) if hasattr(way, 'RESTORE_NOTE')) or 'About 1 minute. You do not need to do anything.')
    else:
        print(' '.join(way.STEP_NOTE for way in chosen(setup_config.load())))
