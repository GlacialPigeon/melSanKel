"""Extra service: Nextcloud, files, calendars and contacts for everybody. One file describes the Compose project of this service."""
import json
import re
import subprocess

import catalogue as c
import core_images

ID = 'nextcloud'
LABEL = 'Nextcloud'
ORDER = 140
CHANGELOG = 'https://nextcloud.com/changelog/'
EXTRA = 'Files, calendars and contacts for everybody, on computers and phones.\nIt needs about 1 GB of memory and 3 GB of disk space, and room for the files.'
EXTRA_ORDER = 1  # the first in the question of the extras
HOMEPAGE = ('Files & documents', 'nextcloud', 'Files and calendars', 19)
CREDENTIALS = ('NEXTCLOUD_ADMIN_USER', 'NEXTCLOUD_ADMIN_PASSWORD', None)
MAIL_SENDER = 'MAIL_SENDER'
FROM_OUTSIDE = ('Everybody on the internet can open the login page of Nextcloud.\n'
                'Turn on two-factor authentication in it first: your picture, then Personal settings, then Security.')
RESTART_ORDER = 19
START_SECONDS = 900  # the first start and a new version prepare the database; a small device needs minutes
SPACE_GIB = 6
CHANGES_ONLY = True  # its files go into the backup as changes only (backup_changes.py)
KEEPS = 'files'
WEB = 33  # www-data inside the image
FOLDERS_APP = 'groupfolders'
EVERYBODY, OWNERS = 'everybody', 'owners'
SHARED = ((EVERYBODY, 'Everybody', 'Company', 'for everybody'), (OWNERS, 'Owners', 'Management', 'only for owners'))
RIGHTS = ('write', 'share', 'delete')
READY = 'MLSK_SET_UP'  # in the .env file: the first setup is finished

# Our settings in one file. Nextcloud reads every *.config.php beside its own config.php, and these come first.
SETTINGS_FILE = r"""<?php
$sender = explode('@', getenv('MAIL_SENDER') ?: 'noreply@localhost', 2);
$CONFIG = array(
  'trusted_domains' => array('localhost', getenv('NEXTCLOUD_DOMAIN')),
  'trusted_proxies' => array(getenv('PROXY_NETWORK')),
  'overwritehost' => getenv('NEXTCLOUD_DOMAIN'),
  'overwriteprotocol' => 'https',
  'overwritecondaddr' => '^(?!127\.0\.0\.1$).*$',
  'overwrite.cli.url' => 'https://' . getenv('NEXTCLOUD_DOMAIN'),
  'htaccess.RewriteBase' => '/',
  'apps_paths' => array(
    array('path' => OC::$SERVERROOT . '/apps', 'url' => '/apps', 'writable' => false),
    array('path' => OC::$SERVERROOT . '/custom_apps', 'url' => '/custom_apps', 'writable' => true),
  ),
  'memcache.local' => '\OC\Memcache\APCu',
  'memcache.distributed' => '\OC\Memcache\Redis',
  'memcache.locking' => '\OC\Memcache\Redis',
  'redis' => array('host' => 'redis', 'port' => 6379),
  'mail_smtpmode' => 'smtp',
  'mail_smtphost' => 'mailpit',
  'mail_smtpport' => 1025,
  'mail_smtpauth' => false,
  'mail_from_address' => $sender[0],
  'mail_domain' => $sender[1],
  'default_language' => 'en',
  'maintenance_window_start' => 1,
  'updatechecker' => false,
  'upgrade.disable-web' => true,
);
"""


def build(shared):
    """Creates the App of this service. `shared` carries values that a later service needs."""
    database = c.password(24)
    # Both containers share the program, the settings and the files.
    env = {'POSTGRES_HOST': 'db', 'POSTGRES_DB': 'nextcloud', 'POSTGRES_USER': 'nextcloud', 'POSTGRES_PASSWORD': database, 'REDIS_HOST': 'redis',
           'NEXTCLOUD_DOMAIN': 'nextcloud.__MLSK_DOMAIN__', 'PROXY_NETWORK': '__MLSK_PROXY_CIDR__', 'MAIL_SENDER': c.EMAIL,
           'PHP_MEMORY_LIMIT': '512M', 'PHP_UPLOAD_LIMIT': '16G'}
    a = c.App(ID, LABEL, 'Files & documents', 'nextcloud', 80, ['./html:/var/www/html'],
              {**env, 'NEXTCLOUD_ADMIN_USER': c.USER, 'NEXTCLOUD_ADMIN_PASSWORD': c.password(20)}, uid=WEB,
              login='Sign in with NEXTCLOUD_ADMIN_USER and NEXTCLOUD_ADMIN_PASSWORD from .env (they are also in Vaultwarden).',
              source='https://docs.nextcloud.com')
    a.env[READY] = ''
    a.dirs['html/config'] = WEB
    a.file('html/config/melsankel.config.php', SETTINGS_FILE, 0o644)
    app = a.compose['services']['app']
    app['depends_on'] = {'db': {'condition': 'service_healthy'}, 'redis': {'condition': 'service_healthy'}}
    app['healthcheck'] = {'test': ['CMD-SHELL', 'curl -fsS http://localhost/status.php | grep -q \'"installed":true,"maintenance":false,"needsDbUpgrade":false\''],
                          'interval': '30s', 'timeout': '10s', 'retries': 5, 'start_period': f'{START_SECONDS}s'}
    cron = a.add('cron', 'nextcloud', dict(env), ['./html:/var/www/html'], uid=WEB)
    cron['entrypoint'] = ['/cron.sh']
    cron['depends_on'] = {'app': {'condition': 'service_healthy'}}
    # Only the same major version: the next one needs steps of its own (`mlsk nextcloud upgrade`).
    exact = core_images.MODE == 'verified'
    major = core_images.entry(f'{ID}/app')['tag'].split('.')[0]
    for service in (app, cron):
        service['labels']['wud.tag.include'] = rf'^{major}\.\d+\.\d+$$' if exact else f'^{major}$$'
    db = a.add('db', 'postgres', {'POSTGRES_DB': 'nextcloud', 'POSTGRES_USER': 'nextcloud', 'POSTGRES_PASSWORD': database},
               ['./postgres:/var/lib/postgresql'], uid=0, net=False)
    db['healthcheck'] = {'test': ['CMD-SHELL', 'pg_isready -h 127.0.0.1 -U nextcloud -d nextcloud'], 'interval': '30s', 'timeout': '5s', 'retries': 5, 'start_period': '120s'}
    db['labels']['wud.tag.include'] = '^18$$'
    redis = a.add('redis', 'redis', net=False)
    redis['command'] = ['redis-server', '--save', '', '--appendonly', 'no']
    redis['healthcheck'] = {'test': ['CMD', 'redis-cli', 'ping'], 'interval': '30s', 'timeout': '5s', 'retries': 5, 'start_period': '60s'}
    redis['labels']['wud.tag.include'] = r'^8\.\d+\.\d+$$' if exact else '^8$$'


def occ(*args, allow='') -> str:
    """The command line of Nextcloud. `allow`: words of a refusal that is no problem."""
    result = subprocess.run(['docker', 'exec', '-u', str(WEB), 'mlsk-' + ID, 'php', 'occ', '--no-interaction', '--no-ansi', *args], capture_output=True, text=True)
    said = (result.stdout + result.stderr).strip()
    if result.returncode and not (allow and allow in said.lower()):
        raise RuntimeError('Nextcloud did not accept a setting: ' + (said.splitlines() or ['no reason was given'])[-1][:200])
    return result.stdout


def _json(*args):
    text = occ(*args, '--output=json')
    return json.loads(text[min((at for at in (text.find('{'), text.find('[')) if at >= 0), default=0):] or '[]')


def _own_group(name):
    """The groups of Nextcloud with a meaning of their own stay out of reach of a group with the same name."""
    return name + ' (group)' if name.casefold() in ('admin', EVERYBODY, OWNERS) else name


def shared_folders(root) -> list[tuple[str, str, str, str]]:
    """[(group in Nextcloud, its name there, folder, for whom)]"""
    import people
    taken = {folder.casefold() for _, _, folder, _ in SHARED}
    return [*SHARED, *((_own_group(name), name, name, 'only for this group') for name in people.load(root)['groups'] if name.casefold() not in taken)]


def people_changed(root) -> None:
    """A folder for every group. Folders and groups are only added; whoever is in them is set with the accounts."""
    if not c.read_env(root / ID / '.env').get(READY):
        return
    groups = set(_json('group:list', '--limit=5000'))
    folders = {item.get('mount_point') or item.get('mountPoint'): item for item in _json('groupfolders:list')}
    for group, label, folder, _ in shared_folders(root):
        if group not in groups:
            occ('group:add', '--display-name', label, group, allow='exists')
        if folder not in folders:
            number = re.search(r'\d+', occ('groupfolders:create', folder))[0]
            occ('groupfolders:group', number, group, *RIGHTS)


def after_start() -> None:
    """The first setup, once. What was interrupted goes on with the next start."""
    import cli.base as base
    folder = base.ROOT / ID
    env = c.read_env(folder / '.env')
    if env.get(READY):
        return
    with base.one_line('Preparing the shared folders of Nextcloud', 'The shared folders of Nextcloud are ready'):
        occ('background:cron')
        # Cloudflare lets through at most 100 MB at once, so the browser sends big files in parts of 50 MB.
        occ('config:app:set', 'files', 'max_chunk_size', '--value=52428800')
        occ('app:install', FOLDERS_APP, allow='already installed')
        occ('app:enable', FOLDERS_APP)
        base.env_update(ID, {READY: '1'})
        try:
            people_changed(base.ROOT)
            for group in (EVERYBODY, OWNERS):
                occ('group:adduser', group, env['NEXTCLOUD_ADMIN_USER'])
            occ('maintenance:repair', '--include-expensive')
            occ('db:add-missing-indices')
        except BaseException:
            base.env_update(ID, {READY: ''})
            raise


def installed_note(root) -> list[tuple[str, str]]:
    """What a person sees after `mlsk extra add`."""
    return [(folder, whom) for _, _, folder, whom in shared_folders(root)]


INSTALLED_TITLE = 'Shared folders:'
