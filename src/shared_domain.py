"""A domain that a website or mail uses already (B41): melSanKel adds only the names of its services, and everything else stays as it is.

Without it the domain is only for this server: one record leads every name here, and nothing in this file is used.
With it every name has a record of its own at the provider, and Pi-hole answers only for these names, so that the website and the mail
server of the company are still found. Both follow the list of services after every change (`follow`, from `mlsk repair proxy` and every start)."""
import ipaddress
import json
import os
from pathlib import Path

NAMES = '_lab/domain-names.json'  # [names that have a record at the provider]
SETTING = 'FTLCONF_misc_dnsmasq_lines'  # of Pi-hole


def uses(config) -> bool:
    return bool((config or {}).get('domain', {}).get('in_use'))


def saved() -> bool:
    import setup_config
    try:
        return uses(setup_config.load())
    except (OSError, ValueError, RuntimeError, KeyError):
        return False


def names(apps, more=()) -> list[str]:
    """Every name that this server answers for. `apps`: as in apps.json; `more`: devices that are opened through this server."""
    found = []
    for app in apps:
        if not app.get('always', False) and app.get('deployment') != 'deployed':
            continue
        if app.get('url') and app.get('hostname'):
            found.append(app['hostname'])
        found += [route[0] for route in app.get('routes', [])]
    return sorted(dict.fromkeys([*found, *more]))


def line(hosts, address: str) -> str:
    """One setting of dnsmasq for all names. Everything else is asked outside."""
    return f"address=/{'/'.join(hosts)}/{address}"


def _known(root) -> list[str]:
    try:
        return json.loads((Path(root) / NAMES).read_text())
    except (OSError, ValueError):
        return []


def names_now() -> list[str]:
    """Those that have a record already."""
    import cli.base as base
    return _known(base.ROOT)


def remember(root, hosts) -> None:
    import catalogue
    path = Path(root) / NAMES
    path.unlink(missing_ok=True)  # a file of root could not be written later by the person
    path.write_text(json.dumps(sorted(hosts)))
    path.chmod(0o644)
    if os.geteuid() == 0:
        os.chown(path, catalogue.USER_UID, catalogue.USER_GID)


def forget(root) -> None:
    """The next `follow` looks at every record again."""
    (Path(root) / NAMES).unlink(missing_ok=True)


def in_the_way(domain: str, hosts, asker=None) -> list[str]:
    """The names that exist on the internet already. An answer that every name gets, or an address of a network at home, is no obstacle."""
    import domain_address
    asker = asker or domain_address.ask

    def public(name):
        return next((found for server in domain_address.PUBLIC if (found := asker(server, name)) is not None), None) or set()
    everybody = public(domain_address.random_name(domain))
    return [host for host in hosts if (found := public(host)) and found != everybody and not all(ipaddress.ip_address(item).is_private for item in found)]


def follow(root, hosts, token, provider, domain: str, address: str, opened=None, force=False) -> tuple[list[str], str]:
    """(names that lead here, what the person has to know or ''). `token`: () -> the token; only asked for when a name is new or gone."""
    before = _known(root)
    if not force and before == sorted(hosts):
        return list(hosts), ''
    secret = token()
    if not secret:
        return list(hosts), f'The names of the services could not be changed at {provider.LABEL}, because its token was not found'
    refused, problem = provider.follow_names(domain, address, secret, hosts, [name for name in before if name not in hosts], opened)
    good = [name for name in hosts if name not in refused]
    if problem:
        return good, problem
    remember(root, hosts)
    return good, ' '.join(provider.foreign_record(name) for name in refused)
