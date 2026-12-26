"""melSanKel's own private rclone configuration file. What is specific to a destination lives in src/backup_targets/."""
import configparser
import subprocess
from pathlib import Path
import plugins


def config_path(root):return Path(root)/'_lab/rclone.conf'


def exists(name,root):
    config=configparser.ConfigParser(interpolation=None)
    config.read(config_path(root))
    return config.has_section('melsankel_'+name)


# Without the full stop at the end: the sentence around it adds one.
REASONS = (
    (('connection refused',), 'the computer {host} does not accept connections. Check that file sharing is on and that its firewall allows it'),
    (('i/o timeout', 'deadline exceeded', 'no route to host', 'network is unreachable', 'host is down'), 'the computer {host} does not answer. Check that it is on'),
    (('no such host', 'server misbehaving'), 'the name {host} is not known on this network. Use the IP address of that computer'),
    (('logon', 'bad username', 'account'), 'the user name or the password was refused by {host}'),
    (('bad network name', 'share name', 'bad_network_name'), 'the share does not exist on {host}. Its name may have changed'),
    (('access is denied', 'access denied', 'permission denied'), 'this user may not write to the share on {host}'),
    (('directory not found',), 'the folder of the backups is missing on {host}. The next backup makes it again'),
    (('disk full', 'not enough space', 'no space left'), 'the share on {host} is full'),
)


def reason(error, host, first=()):
    """Why rclone failed, in words. Without this the person sees only that the backup did not arrive."""
    lines = [line.strip() for line in (error or '').splitlines() if line.strip()]
    text = ' '.join(lines).lower()
    for words, sentence in (*first, *REASONS):
        if any(word in text for word in words):
            found = sentence.format(host=host or 'the share')
            if 'does not answer' in found and _tailscale(host):
                found += '. Its address belongs to Tailscale, so Tailscale must run on that computer too'
            return found
    import re
    from redact import redact_secrets
    last = re.sub(r'^\S+ \S+ (ERROR|CRITICAL|NOTICE|Failed)[ :]*', '', lines[-1]) if lines else 'no reason was given'
    return redact_secrets(last)[:160]


def _tailscale(host):
    import ipaddress
    try:
        return ipaddress.ip_address(host) in ipaddress.ip_network('100.64.0.0/10')
    except ValueError:
        return False


def reasons_of(remote):
    """What the destination behind an rclone address can explain better itself."""
    name = str(remote).split(':', 1)[0]
    return next((getattr(target, 'REASONS', ()) for target in plugins.load('backup_targets') if target.REMOTE_NAME == name), ())


def section(root, name):
    """The saved values of one connection, or {}."""
    config = configparser.ConfigParser(interpolation=None)
    config.read(config_path(root))
    return dict(config[name]) if config.has_section(name) else {}


def run(root, action, address):
    """One rclone call as the person who sets the connection up. RuntimeError says why it did not work."""
    result = subprocess.run(['rclone', '--config', str(config_path(root)), action, address, '--contimeout', '15s', '--timeout', '1m', '--retries', '1'],
                            capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(reason(result.stderr, host_of(root, address), reasons_of(address)))


def host_of(root, target):
    """The computer behind an rclone address such as `melsankel_samba:share/...`, or ''."""
    config = configparser.ConfigParser(interpolation=None)
    try:
        config.read(config_path(root))
    except (OSError, configparser.Error):
        return ''
    return config.get(str(target).split(':', 1)[0], 'host', fallback='')


def _call(root,*args,input=None):
    result=subprocess.run(['rclone','--config',str(config_path(root)),*args],
                          input=input,text=True,capture_output=True)
    if result.returncode:
        raise RuntimeError('Backup connection setup failed. Check the entered account and server details.')
    return result.stdout.strip()


def _save(root,name,values):
    path=config_path(root)
    config=configparser.ConfigParser(interpolation=None)
    if path.exists():config.read(path)
    config[name]=values
    temp=path.with_name('.rclone.conf.tmp')
    with temp.open('w') as stream:config.write(stream)
    temp.chmod(0o600);temp.replace(path)


def configure(name,root):
    """The guided setup of one destination: the plugin of that name does it."""
    try:
        target=plugins.get('backup_targets',name)
    except plugins.PluginError:
        raise ValueError('Unknown destination.') from None
    target.configure(root)
