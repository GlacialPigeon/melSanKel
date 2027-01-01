"""Extra service: Nextcloud, files, calendars, contacts and task boards for everybody. One file describes the Compose project of this service."""
import contextlib
import json
import os
import re
import subprocess
import time

import catalogue as c
import core_images

ID = 'nextcloud'
LABEL = 'Nextcloud'
ORDER = 140
CHANGELOG = 'https://nextcloud.com/changelog/'
EXTRA = 'Files, calendars, contacts and task boards for everybody, on computers and phones.\nIt needs about 500 MB of memory, 3 GB of disk space and room for the files.'
EXTRA_ORDER = 1  # the first in the question of the extras
HOMEPAGE = ('Files & documents', 'nextcloud', 'Files and calendars', 19)
CREDENTIALS = ('NEXTCLOUD_ADMIN_USER', 'NEXTCLOUD_ADMIN_PASSWORD', None)
MAIL_SENDER = 'MAIL_SENDER'
FROM_OUTSIDE = 'your picture, Personal settings, Security'
RESTART_ORDER = 19
START_SECONDS = 900  # the first start and a new version prepare the database; a small device needs minutes
MEMORY_GB = 1  # with some people at work
SPACE_GIB = 6
CHANGES_ONLY = True  # its files go into the backup as changes only (backup_changes.py)
KEEPS = 'files'
WEB = 33  # www-data inside the image
FOLDERS_APP = 'groupfolders'
APPS = (('calendar', 'Calendar'), ('contacts', 'Contacts'), ('deck', 'Deck'))  # useful, but the server works without them
EVERYBODY, OWNERS = 'everybody', 'owners'
SHARED = ((EVERYBODY, 'Everybody', 'Company', 'for everybody'), (OWNERS, 'Owners', 'Management', 'only for owners'))
RIGHTS = ('write', 'share', 'delete')
COMPANY_RIGHTS = {EVERYBODY: ('write', 'share'), OWNERS: RIGHTS}  # what everybody shares, only an owner deletes (B48)
# A link for somebody outside needs a password and ends after a while; the person can choose another day (B44).
# What somebody shared stays with the others until the files are given to another person (B47). The links of that person for outside go at once.
SHARING = {('core', 'shareapi_enforce_links_password'): 'yes', ('core', 'shareapi_default_expire_date'): 'yes', ('core', 'shareapi_expire_after_n_days'): '30',
           ('files_sharing', 'hide_disabled_user_shares'): 'no'}
HSTS = True
READY = 'MLSK_SET_UP'  # in the .env file: the first setup is finished

# Our settings in one file. Nextcloud reads every *.config.php beside its own config.php, and these come first.
SETTINGS_FILE = r"""<?php
$sender = explode('@', getenv('MAIL_SENDER') ?: 'noreply@localhost', 2);
$zone = timezone_open(getenv('TZ') ?: 'UTC');
$country = $zone ? ($zone->getLocation()['country_code'] ?? '') : '';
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
  'serverid' => 1,
  'skeletondirectory' => '',
  'updatechecker' => false,
  'upgrade.disable-web' => true,
);
if (preg_match('/^[A-Z]{2}$/', $country)) {  // telephone numbers without a country code
  $CONFIG['default_phone_region'] = $country;
}
"""


def build(shared):
    """Creates the App of this service. `shared` carries values that a later service needs."""
    database = c.password(24)
    # Both containers share the program, the settings and the files.
    env = {'POSTGRES_HOST': 'db', 'POSTGRES_DB': 'nextcloud', 'POSTGRES_USER': 'nextcloud', 'POSTGRES_PASSWORD': database, 'REDIS_HOST': 'redis',
           'NEXTCLOUD_DOMAIN': 'nextcloud.__MLSK_DOMAIN__', 'PROXY_NETWORK': '__MLSK_PROXY_CIDR__', 'MAIL_SENDER': c.EMAIL,
           'PHP_MEMORY_LIMIT': '512M', 'PHP_UPLOAD_LIMIT': '16G'}
    a = c.App(ID, LABEL, 'Files & documents', 'nextcloud', 80, ['./html:/var/www/html'],
              {**env, 'NEXTCLOUD_ADMIN_USER': c.ADMIN, 'NEXTCLOUD_ADMIN_PASSWORD': c.password()}, uid=WEB,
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
    # The image is stopped with a signal for its web server, which cron does not know: every backup waited a minute for it (P16).
    cron.update(init=True, stop_signal='SIGTERM')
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


def _with_password(password, *args) -> str:
    """The password goes through the environment, never into a list of processes."""
    return occ(*args, secret=password)


def occ(*args, allow='', secret='') -> str:
    """The command line of Nextcloud. `allow`: words of a refusal that is no problem."""
    result = subprocess.run(['docker', 'exec', *(['-e', 'OC_PASS'] if secret else []), '-u', str(WEB), 'mlsk-' + ID, 'php', 'occ', '--no-interaction', '--no-ansi', *args],
                            capture_output=True, text=True, env={**os.environ, 'OC_PASS': secret} if secret else None)
    said = (result.stdout + result.stderr).strip()
    if result.returncode and not (allow and allow in said.lower()):
        raise RuntimeError('Nextcloud did not accept a setting: ' + (said.splitlines() or ['no reason was given'])[-1][:200])
    return result.stdout


def _install(app) -> None:
    """The app store does not always answer. Nextcloud remembers that for five minutes and does not ask again, so that is taken back."""
    for wait in (10, 30, 0):
        try:
            occ('app:install', app, allow='already installed')
            return
        except RuntimeError as error:
            if not wait or 'appstore' not in str(error).lower():
                raise
        time.sleep(wait)
        with contextlib.suppress(RuntimeError):
            occ('config:app:delete', 'settings', 'appstore-fetcher-lastFailure')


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
    groups = people.load(root)['groups']
    return [*SHARED, *((_own_group(people.group_key(groups, name)), name, name, 'only for this group') for name in groups if name.casefold() not in taken)]


RIGHTS_OF = {'none': None, 'view': (), 'edit': ('write', 'delete'), 'manage': RIGHTS}


def _bits(level) -> int:
    """The same rights as the number that Nextcloud shows."""
    return 1 + sum({'write': 6, 'share': 16, 'delete': 8}[right] for right in RIGHTS_OF[level])


def group_stays(data, name) -> str:
    import accounts
    return f'The folder {name} stays in Nextcloud.' if accounts.level(data, name, 'files') != 'none' else ''


def people_changed(root) -> None:
    """A folder for every group, with the rights of the group. Folders and groups are only added; whoever is in them is set with the accounts."""
    import accounts
    import people
    if not c.read_env(root / ID / '.env').get(READY):
        return
    groups = set(_json('group:list', '--limit=5000'))
    folders = {item.get('mount_point') or item.get('mountPoint'): item for item in _json('groupfolders:list')}
    for group, label, _, _ in shared_folders(root):
        if group not in groups:
            occ('group:add', '--display-name', label, group, allow='exists')
    data = people.load(root)
    for name, rights in data['groups'].items():
        before = [one for one in rights.get(people.WAS, []) if one not in data['groups']]
        if not before:
            continue
        _show_as(_own_group(people.group_key(data['groups'], name)), name)
        old = next((one for one in reversed(before) if one in folders), None)
        if old and name not in folders:
            occ('groupfolders:rename', str(folders[old]['id']), name)
            folders[name] = folders.pop(old)
    for group, _, folder, _ in shared_folders(root):
        if folder not in folders:
            number = re.search(r'\d+', occ('groupfolders:create', folder))[0]
            folders[folder] = {'id': number, 'groups': {}}
            if (group, folder) in {(item[0], item[2]) for item in SHARED}:
                for who, rights in (COMPANY_RIGHTS if group == EVERYBODY else {group: RIGHTS}).items():
                    occ('groupfolders:group', number, who, *rights)
    for name in data['groups']:
        entry, group, level = folders.get(name), _own_group(people.group_key(data['groups'], name)), accounts.level(data, name, 'files')
        if not entry or (group, name) in {(item[0], item[2]) for item in SHARED}:
            continue
        if OWNERS not in (entry.get('groups') or {}):  # they look into every folder; to change something there, they join the group (B40)
            occ('groupfolders:group', str(entry['id']), OWNERS)
        now = (entry.get('groups') or {}).get(group)
        now = now.get('permissions') if isinstance(now, dict) else now
        if level == 'none' and now is not None:
            occ('groupfolders:group', str(entry['id']), group, '--delete')
        elif level != 'none' and now != _bits(level):
            occ('groupfolders:group', str(entry['id']), group, *RIGHTS_OF[level])


# The links, mails and shares to other servers that a person made: with them somebody who left could still come in. There is no command for it.
LINKS_OF = r"""require '/var/www/html/lib/base.php';
$manager = \OCP\Server::get(\OCP\Share\IManager::class);
$count = 0;
foreach ([\OCP\Share\IShare::TYPE_LINK, \OCP\Share\IShare::TYPE_EMAIL, \OCP\Share\IShare::TYPE_REMOTE, \OCP\Share\IShare::TYPE_REMOTE_GROUP] as $type) {
    foreach ($manager->getSharesBy(getenv('LEAVER'), $type, null, false, -1, 0) as $share) {
        $manager->deleteShare($share);
        $count++;
    }
}
echo 'deleted=' . $count;
"""


# The links that somebody else made to what belongs to this person. They go on until the files get another owner (115).
LINKS_TO = r"""require '/var/www/html/lib/base.php';
$manager = \OCP\Server::get(\OCP\Share\IManager::class);
$people = \OCP\Server::get(\OCP\IUserManager::class);
$found = [];
foreach ([\OCP\Share\IShare::TYPE_LINK, \OCP\Share\IShare::TYPE_EMAIL] as $type) {
    foreach ($manager->getSharesBy(getenv('LEAVER'), $type, null, true, -1, 0) as $share) {
        $by = $share->getSharedBy();
        if ($by !== getenv('LEAVER') && $share->getShareOwner() === getenv('LEAVER')) {
            $user = $people->get($by);
            $found[] = [$user ? $user->getDisplayName() : $by, $share->getNodeType(), ltrim($share->getTarget(), '/')];
        }
    }
}
echo 'LINKS ' . json_encode($found);
"""


SHOW_AS = r"""require '/var/www/html/lib/base.php';
$group = \OCP\Server::get(\OCP\IGroupManager::class)->get(getenv('GROUP_ID'));
echo !$group || $group->getDisplayName() === getenv('GROUP_NAME') || $group->setDisplayName(getenv('GROUP_NAME')) ? 'named=1' : 'named=0';
"""


def _php(text, problem, **values) -> int:
    """What the command line of Nextcloud has no command for. The answer is `word=number`."""
    given = [part for name, value in values.items() for part in ('-e', f'{name}={value}')]
    done = subprocess.run(['docker', 'exec', *given, '-u', str(WEB), 'mlsk-' + ID, 'php', '-r', text], capture_output=True, text=True)
    found = re.search(r'\w+=(\d+)\s*$', done.stdout)
    if done.returncode or not found:
        raise RuntimeError(problem)
    return int(found[1])


def _delete_links(user) -> int:
    return _php(LINKS_OF, 'The links for people outside could not be deleted', LEAVER=user)


def _links_to(user) -> list[str]:
    """What the others have to know about, with `{name}` for the person who leaves. It is only said, so a problem here stops nothing."""
    done = subprocess.run(['docker', 'exec', '-e', f'LEAVER={user}', '-u', str(WEB), 'mlsk-' + ID, 'php', '-r', LINKS_TO], capture_output=True, text=True)
    try:
        found = json.loads(done.stdout.rsplit('LINKS ', 1)[1])
    except (IndexError, ValueError):
        return []
    safe = lambda text: str(text).replace('{', '{{').replace('}', '}}')
    return [f"{safe(who)} has a link for people outside to {{name}}'s {'folder' if kind == 'folder' else 'file'} {safe(what)}. It works until the files of {{name}} are given to somebody else."
            for who, kind, what in found]


def _show_as(group, name) -> None:
    if not _php(SHOW_AS, 'The group could not get its new name', GROUP_ID=group, GROUP_NAME=name):
        raise RuntimeError('The group could not get its new name')


class Accounts:
    """The people of the list (accounts.py)."""

    def existing(self):
        import cli.base as base
        admin = c.read_env(base.ROOT / ID / '.env')['NEXTCLOUD_ADMIN_USER']
        return {name: {'active': item.get('enabled', True), 'email': item.get('email') or '', 'system': name == admin}
                for name, item in (_json('user:list', '--info', '--limit=5000') or {}).items()}

    def prepare(self):
        import cli.base as base
        people_changed(base.ROOT)
        # Nextcloud would send a message of its own with `Set your password`, and then the password in Vaultwarden is not right any more (111).
        occ('config:app:set', 'core', 'newUser.sendEmail', '--value=no')

    def create(self, user, spec, password):
        _with_password(password, 'user:add', '--password-from-env', '--display-name', spec['name'], '--email', spec['email'], user)

    def open(self, user, password):
        occ('user:enable', user)
        _with_password(password, 'user:resetpassword', '--password-from-env', user)

    def change(self, user, spec, before=()):
        import cli.base as base
        import people
        occ('user:setting', user, 'settings', 'email', spec['email'])
        occ('user:profile', user, 'displayname', spec['name'], allow='already')
        groups = people.load(base.ROOT)['groups']
        ours = {EVERYBODY, OWNERS, 'admin', *map(_own_group, [*(people.group_key(groups, name) for name in groups), *before])}
        # Nobody on the list is an administrator: one could set the password of somebody else and act in that name (B38).
        wanted = {EVERYBODY, *([OWNERS] if 'owner' in spec['roles'] else []), *(_own_group(name) for name in spec['groups'])}
        now = set(_json('user:info', user).get('groups') or [])
        for group in sorted(wanted - now):
            occ('group:adduser', group, user)
        for group in sorted((now & ours) - wanted):
            occ('group:removeuser', group, user)

    def close(self, user):
        """Everything that is open stops with the next step the person makes. Returns what the others have to know."""
        occ('user:disable', user)
        count = _delete_links(user)
        what = "{name}'s link for people outside is" if count == 1 else f"{{name}}'s {count} links for people outside are"
        return ([what + ' deleted. Whoever still needs one makes a new one.'] if count else []) + _links_to(user)

    def delete(self, user, to=None):
        """With `to`, that person gets the files in a folder of their own."""
        if to:
            occ('files:transfer-ownership', user, to)
        occ('user:delete', user)


def after_start() -> None:
    """The first setup, once. What was interrupted goes on with the next start."""
    import cli.base as base
    folder = base.ROOT / ID
    env = c.read_env(folder / '.env')
    if env.get(READY):
        return
    missing = []
    with base.one_line('Preparing the shared folders of Nextcloud', 'The shared folders of Nextcloud are ready'):
        occ('background:cron')
        # Cloudflare lets through at most 100 MB at once, so the browser sends big files in parts of 50 MB.
        occ('config:app:set', 'files', 'max_chunk_size', '--value=52428800')
        for (app, name), value in SHARING.items():
            occ('config:app:set', app, name, f'--value={value}')
        _install(FOLDERS_APP)
        occ('app:enable', FOLDERS_APP)
        for app, label in APPS:
            try:
                _install(app)
            except RuntimeError:  # for example not ready yet for a new version of Nextcloud
                missing.append(label)
        with contextlib.suppress(RuntimeError):  # it runs apps in containers of their own, which this server does not use
            occ('app:disable', 'app_api')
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
    if missing:
        from terminal_format import status
        status('', f"Nextcloud could not add {', '.join(missing)}. Add it later in Nextcloud, under Apps", 'warning')


def installed_note(root) -> list[tuple[str, str]]:
    """What a person sees after `mlsk extra add`."""
    return [(folder, whom) for _, _, folder, whom in shared_folders(root)]


INSTALLED_TITLE = 'Shared folders:'
