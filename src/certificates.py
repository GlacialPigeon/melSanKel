"""Which certificate this installation uses (src/certificate_ways/), and who has to be told to trust it."""
import ssl
from pathlib import Path

import catalogue
import plugins

FOLDER = 'nginx-proxy-manager'  # everything about the certificate is in the folder of the proxy, so every backup has it


def of(provider):
    """The way that belongs to a domain provider."""
    return plugins.get('certificate_ways', getattr(provider, 'CERTIFICATE', 'letsencrypt'))


def way():
    """The way of this installation."""
    return of(plugins.get('providers', catalogue.PROVIDER))


def files(root, glob):
    """Every certificate that is on this server. `glob(folder, pattern)` looks."""
    return [path for one in plugins.load('certificate_ways') for path in glob(Path(root) / FOLDER / one.FILES[0], one.FILES[1])]


def authority() -> Path | None:
    """The file with the authority of our own, or None when every program knows the certificate already."""
    if not catalogue.CONFIGURED:
        return None
    name = getattr(way(), 'AUTHORITY', '')
    return Path(catalogue.STACKS) / FOLDER / name if name else None


def context() -> ssl.SSLContext:
    """For a request to one of our own addresses."""
    found, own = ssl.create_default_context(), authority()
    if own and own.is_file():
        found.load_verify_locations(cafile=own)
    return found


def node_environment() -> dict:
    """What a program that runs with Node.js on this server needs."""
    own = authority()
    return {'NODE_EXTRA_CA_CERTS': str(own)} if own else {}


def trusted_in(app) -> None:
    """The same for a container that asks our own addresses."""
    own = authority()
    if own:
        service = app.compose['services']['app']
        service['volumes'] = [*service['volumes'], f'{own}:/etc/ssl/own-authority.crt:ro']
        service['environment']['NODE_EXTRA_CA_CERTS'] = '/etc/ssl/own-authority.crt'
