"""A certificate that this server makes itself, for a name that only this network knows (src/providers/lan.py).

An authority of our own signs it. It may only sign names below the domain of this server (name constraints), so a device that trusts
it cannot be cheated with a copy of another site. The authority stays the same for ten years; the certificate lasts about a year, as
long as Apple devices allow, and is renewed here. Every device installs the authority once, from http://ADDRESS/certificate."""
import datetime
import os
import subprocess
import tempfile
from pathlib import Path

import catalogue
import certificates
import cli.base as base
import cli.proxy as proxy
import default_site
import dhcp_probe
import domain_address
import history
from terminal_format import Progress, blank_line, status, web_address
from terminal_format import output as print

ID = 'own'
NPM_PROVIDER = 'other'  # what Nginx Proxy Manager calls an uploaded certificate
FILES = ('authority', 'certificate.crt')
AUTHORITY = 'authority/authority.crt'
PAGE = '/certificate'
AUTHORITY_DAYS, DAYS, RENEW = 3650, 397, 60
PAGE_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="robots" content="noindex, nofollow">
<title>Install the certificate</title>
<style>
body { margin: 0 auto; max-width: 640px; padding: 24px; background: #0b0b0f; color: #f5f5f5; font: 17px/1.5 system-ui, sans-serif; }
h1 { font-size: 26px; line-height: 1.25; }
h2 { font-size: 18px; margin: 28px 0 4px; }
p, ol { margin: 0; color: #c8c8d0; }
ol { padding-left: 22px; }
a { display: inline-block; margin: 8px 0; padding: 14px 20px; border-radius: 8px; background: #ef4444; color: #0b0b0f; font-weight: 700; text-decoration: none; }
</style>
</head>
<body>
<h1>Install the certificate of this server</h1>
<a href="/certificate.crt">Download the certificate</a>
<h2>iPhone, iPad</h2>
<ol>
<li>Settings &gt; General &gt; VPN &amp; Device Management: install the profile</li>
<li>Settings &gt; General &gt; About &gt; Certificate Trust Settings: turn it on</li>
</ol>
<h2>Android</h2>
<p>In Settings, search for "CA certificate" and choose the file.</p>
<h2>Windows</h2>
<p>Open the file, choose Install Certificate &gt; Local Machine &gt; Trusted Root Certification Authorities.</p>
<h2>Mac</h2>
<p>Open the file, then set it to Always Trust in Keychain Access.</p>
</body>
</html>
"""


def step_note(_provider):
    return 'About 5 minutes. You install a certificate on your devices.'


def _folder() -> Path:
    return base.ROOT / certificates.FOLDER / FILES[0]


def _openssl(*arguments):
    done = subprocess.run(['openssl', *map(str, arguments)], capture_output=True, text=True, check=False)
    if done.returncode:
        raise RuntimeError('The certificate could not be made: ' + (done.stderr.strip().splitlines() or ['openssl failed'])[-1])


def _keep(files: dict, folder: Path):
    """Puts finished files in their place, readable only for the owner of the folder. Nothing half written is ever used."""
    owner = folder.stat()
    for name, source in files.items():
        os.chmod(source, 0o644 if name.endswith('.crt') else 0o600)
        if os.geteuid() == 0:
            os.chown(source, owner.st_uid, owner.st_gid)
        os.replace(source, folder / name)


def make_authority(domain: str, folder: Path):
    if (folder / 'authority.crt').is_file() and (folder / 'authority.key').is_file():
        return
    with tempfile.TemporaryDirectory(dir=folder) as temporary:
        key, certificate = Path(temporary) / 'key', Path(temporary) / 'crt'
        _openssl('req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:P-256', '-nodes', '-days', AUTHORITY_DAYS, '-keyout', key, '-out', certificate,
                 '-subj', f'/CN=melSanKel {domain}', '-addext', 'basicConstraints=critical,CA:TRUE,pathlen:0', '-addext', 'keyUsage=critical,keyCertSign,cRLSign',
                 '-addext', f'nameConstraints=critical,permitted;DNS:{domain}')
        _keep({'authority.key': key, 'authority.crt': certificate}, folder)


def make_certificate(domain: str, folder: Path, use):
    """`use(certificate, key)` puts it into the proxy. Only then it is kept, so a renewal that failed is tried again."""
    with tempfile.TemporaryDirectory(dir=folder) as temporary:
        work = Path(temporary)
        (work / 'ext').write_text('basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=serverAuth\n'
                                  f'subjectAltName=DNS:{domain},DNS:*.{domain}\nauthorityKeyIdentifier=keyid\n')
        # Nginx Proxy Manager shows the name in the subject, and melSanKel finds the certificate by it.
        _openssl('req', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:P-256', '-nodes', '-keyout', work / 'key', '-out', work / 'csr', '-subj', f'/CN=*.{domain}')
        _openssl('x509', '-req', '-in', work / 'csr', '-CA', folder / 'authority.crt', '-CAkey', folder / 'authority.key', '-set_serial', '0x' + os.urandom(16).hex(),
                 '-days', DAYS, '-extfile', work / 'ext', '-out', work / 'crt')
        use((work / 'crt').read_text(), (work / 'key').read_text())
        _keep({'certificate.key': work / 'key', 'certificate.crt': work / 'crt'}, folder)


def lasts(folder: Path, days: int) -> bool:
    """Whether the certificate is there and still valid after so many days."""
    done = subprocess.run(['openssl', 'x509', '-in', str(folder / 'certificate.crt'), '-noout', '-checkend', str(days * 86400)], capture_output=True, check=False)
    return done.returncode == 0


def _upload(client):
    return lambda certificate, key: proxy.upload_certificate(client, base.WILDCARD, certificate, key)


def _ready(client):
    """The authority, the certificate, both in the proxy, and the address where a device gets the authority."""
    folder = _folder()
    folder.mkdir(mode=0o700, exist_ok=True)
    make_authority(catalogue.DOMAIN, folder)
    if not lasts(folder, RENEW):
        make_certificate(catalogue.DOMAIN, folder, _upload(client))
    elif not proxy.existing_wildcard(client):  # somebody deleted it in the proxy
        _upload(client)((folder / 'certificate.crt').read_text(), (folder / 'certificate.key').read_text())
    default_site.ensure_download(client.request, catalogue.HOST, {PAGE: ('text/html', PAGE_HTML), PAGE + '.crt': ('application/x-x509-ca-cert', (folder / 'authority.crt').read_text())})
    if not proxy.certificate_ready(client):
        raise RuntimeError('Nginx Proxy Manager did not take the certificate. Look at: mlsk logs nginx-proxy-manager')


def network_uses_this_server() -> bool:
    """Whether the devices of this network find the server: the router gives it to them as DNS, or passes the question on."""
    offered = dhcp_probe.dns_servers(base.load_setup()['network']['interface'])
    if catalogue.HOST in (offered or ()):
        return True
    return catalogue.HOST in (domain_address.ask(catalogue.ROUTER, domain_address.new_name(catalogue.DOMAIN)) or ())


def step(client):
    _ready(client)
    blank_line()
    print('  Install the certificate on every device. Open this address on the device:')
    web_address(f'http://{catalogue.HOST}{PAGE}')
    print(f'  In your router, set the DNS server to {catalogue.HOST}.')
    print('  If the router cannot do this, set it on every device.')
    choices = ('Done, check it',)
    while proxy.choose(*choices) == 1:
        with Progress('Checking the domain') as progress:
            found = network_uses_this_server()
            progress.clear()
        if found:
            status('', f'Checked with the DNS of your network: {catalogue.DOMAIN} leads to {catalogue.HOST}', 'success')
            return
        status('', f'Your router does not use {catalogue.HOST} as the DNS server. Only devices where you set it yourself find your services', 'warning')
        choices = ('Check again', 'I set it on every device, continue')


def renew():
    """Every five minutes with `mlsk watch`, so it only looks at the date. The authority on the devices stays the same."""
    folder = _folder()
    if not (folder / 'authority.key').is_file() or lasts(folder, RENEW):
        return
    client = proxy.Npm()
    client.authenticate(timeout=30, quiet=True)
    make_certificate(catalogue.DOMAIN, folder, _upload(client))
    history.add('certificate.renewed')
    base._operations_log(f'The certificate for {base.WILDCARD} was renewed on {datetime.date.today()}')
