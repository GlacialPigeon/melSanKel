"""Extra service: UrBackup backs up the Windows computers of the network. One file describes the Compose project of this service."""
import json
import subprocess
import time
from pathlib import Path

import catalogue as c

ID = 'urbackup'
LABEL = 'UrBackup'
ORDER = 150
FOR_IT = (4, 'can restore the files of every computer')  # a person with the role `it` may get its login (B42)
CHANGELOG = 'https://www.urbackup.org/changelog.html'
MEMORY_GB = 0.5
EXTRA = 'Backs up the Windows computers in your network by itself.\nIt needs little memory, but a lot of space for the backups.'
HOMEPAGE = ('Files & documents', 'urbackup', 'Backups of the computers', 21)
CREDENTIALS = ('URBACKUP_USER', 'URBACKUP_PASSWORD', None)
RESTART_ORDER = 22
KEEPS = 'backups of the computers'
PORTS = 'backups of the computers'
LEFT_BEHIND = ('Backed up PCs', 'remove the program UrBackup in Windows')
WEB, PORT = 55414, 55415  # the page, and the encrypted connection of the computers
SERVER = 'server'  # the place that is not a disk of its own
FILESYSTEMS = ('ext4', 'xfs', 'btrfs')  # an unchanged file is a hard link to the last backup
READY = 'MLSK_SET_UP'
LIST = 'computers.json'  # {name: {'added': seconds, 'kept': true when it was removed and its backups stay}}
PROGRAM = 'UrBackupUpdate.exe'
SILENT_DAYS = 3
WARNING = 'If this disk fails, the backups of the computers are gone too.'
INSTALLED_TEXT = ('The backups of the computers are only on this disk. They are not part of the backup of the server.',)
INSTALLED_NEXT = ('Add the first computer:', 'mlsk computer add')


def _space(size):
    return f'{size / 1024 ** 4:.1f} TiB' if size >= 1024 ** 4 else f'{size / 1024 ** 3:.1f} GiB'


def read_place(text):
    """(place, what is wrong). Whether a disk is there is checked before a start, because it can come back."""
    parts = Path(text).parts
    good = text == SERVER or (len(parts) > 2 and parts[:2] in (('/', 'mnt'), ('/', 'media')) and '..' not in parts and not set(text) & set(':\n,"$'))
    return (text, None) if good else ('', 'server, or the folder of a disk such as /mnt/backup is expected.')


def choose_place():
    """The disk for the backups: one of its own, or that of the server."""
    import shutil

    import host_storage
    import interaction
    from terminal_format import blank_line, status
    from terminal_format import output as print
    disks = [item['path'] for item in host_storage.external_mounts() if item['persistent'] and not item['read_only'] and item['fstype'] in FILESYSTEMS]
    own = 'On the disk of this server, ' + _space(shutil.disk_usage('/').free) + ' free'
    print('  Where should the backups of the computers go?')
    print('  They need a lot of space, best on a disk of their own.')
    print('  Only disks connected to this server can be used, not a NAS or a network share.')
    blank_line()
    for number, path in enumerate(disks, 1):
        usage = shutil.disk_usage(path)
        print(f'  [{number}] {path}   {_space(usage.total)}, {_space(usage.free)} free')
    print(f'  [{len(disks) + 1}] {own}')
    blank_line()
    number = int(interaction.choice(tuple(str(n) for n in range(1, len(disks) + 2))))
    if number <= len(disks):
        return disks[number - 1]
    blank_line()
    status('  !', WARNING, 'warning')
    return SERVER


OPTION = {'key': 'urbackup_place', 'read': read_place, 'choose': choose_place,
          'summary': lambda place: 'keeps the backups of the computers on ' + ('the disk of this server' if place == SERVER else place)}


def folder_of(place, root):
    """Always beside the folder of the service: a restore replaces that one, and the backups of the computers stay."""
    return Path(root) / 'computer-backups' if place == SERVER else Path(place) / 'melsankel-computers'


def kept_in(root):
    """Where the backups are, for `mlsk extra remove`."""
    return folder_of(c.read_env(root / ID / '.env').get('BACKUP_PLACE', SERVER), root)


NOT_IN_BACKUP = ('/backups',)  # the folder inside the container that the backup of the server leaves out


def _set_password(folder):
    """With the login from .env. Only while the service does not run."""
    import yaml
    image = yaml.safe_load((folder / 'compose.yaml').read_text())['services']['app']['image']
    done = subprocess.run(['docker', 'run', '--rm', '--network', 'none', '--env-file', str(folder / '.env'), '-v', f'{folder}/db:/var/urbackup', '--entrypoint', 'bash', image, '-c',
                           # The file of Compose has the values in quotes, `docker run` takes them as they are.
                           'strip() { local v="${1%\\"}"; echo "${v#\\"}"; }; export PUID="$(strip "$PUID")" PGID="$(strip "$PGID")"; '
                           'exec /usr/bin/entrypoint.sh reset-admin-pw -a "$(strip "$URBACKUP_USER")" -p "$(strip "$URBACKUP_PASSWORD")"'], capture_output=True, text=True)
    if done.returncode:
        raise RuntimeError('The password of UrBackup could not be set')


def change_password(new):
    """A backup of a computer that is running starts again later."""
    import cli.base as base
    import service_password
    old = c.read_env(base.ROOT / ID / '.env')['URBACKUP_PASSWORD']

    def put(password):
        base.compose(ID, 'stop')
        try:
            base.env_update(ID, {'URBACKUP_PASSWORD': password})
            _set_password(base.ROOT / ID)
        finally:
            service_password.with_settings(ID, {})
        api(base.ROOT).login()
    try:
        put(new)
    except BaseException:
        put(old)
        raise


def build(shared):
    """Creates the App of this service. `shared` carries values that a later service needs."""
    place = c.EXTRAS.get(OPTION['key'], SERVER)
    a = c.App(ID, LABEL, 'Files & documents', 'uroni/urbackup-server', WEB,
              ['./db:/var/urbackup'],
              {'PUID': str(c.USER_UID), 'PGID': str(c.USER_GID)},
              login='Sign in with URBACKUP_USER and URBACKUP_PASSWORD from .env (they are also in Vaultwarden).',
              source='https://www.urbackup.org/administration_manual.html')
    app = a.compose['services']['app']
    # Without its disk it must not start and fill the disk of the server instead.
    app['volumes'].append({'type': 'bind', 'source': str(folder_of(place, c.STACKS)), 'target': '/backups', 'bind': {'create_host_path': False}})
    # The computers connect here by themselves, encrypted and each with a key of its own. Nothing is searched for in the network.
    app['command'] = ['run', '--internet-only']
    app['ports'] = [f'127.0.0.1:{a.port}:{WEB}', f'{c.HOST}:{PORT}:{PORT}']
    app['tmpfs'] = ['/var/log']
    app['healthcheck'] = {'test': ['CMD', 'bash', '-c', f'</dev/tcp/127.0.0.1/{WEB}'], 'interval': '30s', 'timeout': '5s', 'retries': 5, 'start_period': '180s'}
    a.env.update({'URBACKUP_USER': c.ADMIN, 'URBACKUP_PASSWORD': c.password(), 'BACKUP_PLACE': place, READY: ''})  # not for the container


def api(root):
    from urbackup_api import UrBackup
    env = c.read_env(root / ID / '.env')
    return UrBackup(env['HOST_PORT'], env['URBACKUP_USER'], env['URBACKUP_PASSWORD'])


def listed(root):
    path = root / ID / LIST
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}


def save_list(root, data):
    import os
    path = root / ID / LIST
    new = path.with_suffix('.new')
    new.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    if os.geteuid() == 0:
        os.chown(new, c.USER_UID, c.USER_GID)
    new.replace(path)


def before_start():
    """The disk has to be there, and the page has its password before anybody can open it."""
    import os

    import cli.base as base
    folder, env = base.ROOT / ID, c.read_env(base.ROOT / ID / '.env')
    place = env['BACKUP_PLACE']
    if place != SERVER and not os.path.ismount(place):
        raise RuntimeError(f'The disk for the backups of the computers is not connected: {place}')
    target = folder_of(place, base.ROOT)
    if not target.is_dir():
        target.mkdir(mode=0o750)
        if os.geteuid() == 0:
            os.chown(target, c.USER_UID, c.USER_GID)
    if (folder / 'db/backup_server_settings.db').exists():
        return
    try:
        _set_password(folder)
    except RuntimeError as error:
        raise RuntimeError(f'{error}, so it was not started.') from None


def after_start():
    """The settings, once."""
    import cli.base as base
    env = c.read_env(base.ROOT / ID / '.env')
    if env.get(READY):
        return
    own_disk = env['BACKUP_PLACE'] != SERVER
    with base.one_line('Preparing UrBackup', 'UrBackup is prepared'):
        server = api(base.ROOT)
        # What UrBackup itself has to say, for example a damaged backup. Mailpit tells it to the administrator.
        server.change_mail(mail_servername='mailpit', mail_serverport=1025, mail_username='', mail_password='', mail_from=c.EMAIL,
                           mail_ssl_only=False, mail_check_certificate=False, mail_admin_addrs=c.EMAIL)
        server.change_settings(
            internet_server=env['APP_DOMAIN'], internet_server_port=PORT, internet_full_file_backups=True,
            # The whole disk of a computer too, once a week. On the disk of the server there is no room for that.
            internet_image_backups=own_disk, global_soft_fs_quota='90%' if own_disk else '80%',
            default_dirs='C:\\Users', exclude_files='*\\AppData\\Local\\Temp\\*;*\\AppData\\Local\\Microsoft\\Windows\\INetCache\\*',
            # It looks for old backups and removed computers once an hour, counted from its start. The backup of the server starts it again
            # at 3:00, so in its usual hour from 3 to 4 it hardly ever did (137).
            cleanup_window='1-7/3-7',
            # A person at the computer cannot switch it off or change what is backed up.
            client_set_settings=False, allow_config_paths=False, allow_pause=False, allow_tray_exit=False)
        base.env_update(ID, {READY: '1'})


def delete_data(root):
    """The backups of the computers, for good."""
    import shutil
    folder = kept_in(root)
    if folder.is_symlink():
        raise RuntimeError('Unexpected folder: ' + str(folder))
    if folder.is_dir():
        shutil.rmtree(folder)


def watch(root, now, Reading):
    """A computer that is off for a weekend is no problem, three days are worth a look."""
    from terminal_format import format_age
    known = listed(root)
    try:
        ub = api(root)
        found = ub.computers()
        full = ub.call('status')
    except (OSError, RuntimeError, KeyError):
        return [Reading('computers', 'computers', 'Computers', 'skipped', 'UrBackup does not answer')]
    result = []
    if full.get('nospc_stalled') or full.get('nospc_fatal'):
        result.append(Reading('computers-space', 'computers-space', 'Computers', 'critical', 'There is no space for new backups of the computers.', advice='Free some space on ' + str(kept_in(root))))
    for item in found:
        name = item['name']
        if known.get(name, {}).get('kept'):
            continue
        last = max(int(item.get('lastbackup') or 0), int(item.get('lastbackup_image') or 0))
        since = last or known.get(name, {}).get('added') or now
        if now - since > SILENT_DAYS * 86400:
            text = f'{name} was last backed up {format_age(now - last)}.' if last else f'{name} was added {format_age(now - since)} and has no backup yet.'
            advice = 'Turn it on and connect it to the network.' if last else f'Install the program on it: mlsk computer add {name}'
            result.append(Reading(f'computer-{item["id"]}', 'computers', name, 'warning', text, advice=advice))
        else:
            result.append(Reading(f'computer-{item["id"]}', 'computers', name, 'ok', f'backed up {format_age(now - last)}' if last else 'no backup yet'))
    return result


def program_ready(root, wait=180, sleep=time.sleep):
    """UrBackup fetches the program for the computers after its first start."""
    for _ in range(max(1, wait // 3)):
        if all((root / ID / 'db' / name).is_file() for name in (PROGRAM, 'UrBackupUpdate.sig2')):
            return True
        sleep(3)
    return False
