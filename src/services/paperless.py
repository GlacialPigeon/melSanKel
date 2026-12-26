"""Extra service: Paperless-ngx keeps documents and finds text in them. One file describes the Compose project of this service."""
import subprocess

import catalogue as c
import core_images
import ocr_languages

ID = 'paperless'
LABEL = 'Paperless'
ORDER = 120
CHANGELOG = 'https://github.com/paperless-ngx/paperless-ngx/releases'
EXTRA = 'Keeps your documents and finds text in them, also in scans.\nIt needs about 1 GB of memory and 6 GB of disk space.'
OPTION = {'key': 'paperless_languages', 'question': 'In which languages are your documents?',
          'link_text': 'All languages are listed here:', 'link': ocr_languages.PAGE,
          'ask': 'Languages, for example Slovenian, English', 'called': 'Languages', 'read': ocr_languages.read}
HOMEPAGE = ('Files & documents', 'paperless-ngx', 'Documents', 20)
CREDENTIALS = ('PAPERLESS_ADMIN_USER', 'PAPERLESS_ADMIN_PASSWORD', None)
MAIL_SENDER = 'PAPERLESS_EMAIL_FROM'
FROM_OUTSIDE = ('Everybody on the internet can open the login page of Paperless.\n'
                'Turn on two-factor authentication in it first: your name, then My Profile.')
RESTART_ORDER = 20
START_SECONDS = 600  # the first start prepares the database; a small device needs minutes
SPACE_GIB = 8  # its programs take almost 6
CHANGES_ONLY = True  # its documents go into the backup as changes only (backup_changes.py)
KEEPS = 'documents'  # what a person loses with it
INCLUDED = ('eng', 'deu', 'fra', 'ita', 'spa')  # the image has these; the others are fetched once and stay on the server
TESSDATA = '/usr/share/tesseract-ocr/5/tessdata/'


def _own_languages(chosen):
    return [name for name in chosen if name not in INCLUDED]


def build(shared):
    """Creates the App of this service. `shared` carries values that a later service needs."""
    languages = c.EXTRAS.get(OPTION['key'], 'eng').split(',')
    database = c.password(24)
    a = c.App(ID, LABEL, 'Files & documents', 'ghcr.io/paperless-ngx/paperless-ngx', 8000,
              ['./data:/usr/src/paperless/data', './media:/usr/src/paperless/media', './consume:/usr/src/paperless/consume',
               *(f'./languages/{name}.traineddata:{TESSDATA}{name}.traineddata:ro' for name in _own_languages(languages))],
              {'PAPERLESS_URL': 'https://paperless.__MLSK_DOMAIN__', 'PAPERLESS_SECRET_KEY': c.secret(), 'PAPERLESS_REDIS': 'redis://redis:6379',
               'PAPERLESS_DBENGINE': 'postgresql', 'PAPERLESS_DBHOST': 'db', 'PAPERLESS_DBPASS': database,
               'PAPERLESS_ADMIN_USER': c.USER, 'PAPERLESS_ADMIN_PASSWORD': c.password(), 'PAPERLESS_ADMIN_MAIL': '__MLSK_LE_EMAIL__',
               'PAPERLESS_TIME_ZONE': c.TZ, 'PAPERLESS_OCR_LANGUAGE': '+'.join(languages),
               'PAPERLESS_TIKA_ENABLED': '1', 'PAPERLESS_TIKA_ENDPOINT': 'http://tika:9998', 'PAPERLESS_TIKA_GOTENBERG_ENDPOINT': 'http://gotenberg:3000',
               # What a scanner saves in the folder of a group gets the name of the group as a tag.
               'PAPERLESS_CONSUMER_RECURSIVE': 'true', 'PAPERLESS_CONSUMER_SUBDIRS_AS_TAGS': 'true',
               'PAPERLESS_TASK_WORKERS': '1', 'USERMAP_UID': str(c.USER_UID), 'USERMAP_GID': str(c.USER_GID)},
              login='Sign in with PAPERLESS_ADMIN_USER and PAPERLESS_ADMIN_PASSWORD from .env (they are also in Vaultwarden).',
              source='https://docs.paperless-ngx.com')
    app = a.compose['services']['app']
    app['healthcheck'] = {'start_period': f'{START_SECONDS}s'}
    app['depends_on'] = {'db': {'condition': 'service_healthy'}, 'redis': {'condition': 'service_healthy'}}
    a.dirs['languages'] = c.USER_UID
    a.smtp({'PAPERLESS_EMAIL_HOST': 'mailpit', 'PAPERLESS_EMAIL_PORT': '1025', 'PAPERLESS_EMAIL_FROM': c.EMAIL})
    # The helpers are reached only by Paperless. What's Up Docker stays on the versions that belong together: a newer PostgreSQL
    # cannot read the old data, and Paperless does not work with Tika 4 (dev/experiments/p10_paperless.sh).
    db = a.add('db', 'postgres', {'POSTGRES_DB': 'paperless', 'POSTGRES_USER': 'paperless', 'POSTGRES_PASSWORD': database},
               ['./postgres:/var/lib/postgresql'], uid=0, net=False)
    db['healthcheck'] = {'test': ['CMD-SHELL', 'pg_isready -U paperless -d paperless'], 'interval': '30s', 'timeout': '5s', 'retries': 5, 'start_period': '120s'}
    db['labels']['wud.tag.include'] = '^18$$'
    redis = a.add('redis', 'redis', net=False)
    redis['command'] = ['redis-server', '--save', '', '--appendonly', 'no']
    redis['healthcheck'] = {'test': ['CMD', 'redis-cli', 'ping'], 'interval': '30s', 'timeout': '5s', 'retries': 5, 'start_period': '60s'}
    exact = core_images.MODE == 'verified'  # with the latest versions the tag is only the series
    redis['labels']['wud.tag.include'] = r'^8\.\d+\.\d+$$' if exact else '^8$$'
    gotenberg = a.add('gotenberg', 'gotenberg/gotenberg', net=False)
    gotenberg['command'] = ['gotenberg', '--chromium-disable-javascript=true', '--chromium-allow-list=^file:///tmp/.*']
    gotenberg['labels']['wud.tag.include'] = r'^8\.\d+$$' if exact else '^8$$'
    a.add('tika', 'apache/tika', net=False)['labels']['wud.tag.include'] = r'^3\.\d+\.\d+\.\d+$$'


SCAN_WAITS = 3600


def watch(root, now, Reading):
    """A scan leaves its folder a few seconds after it arrived. One that stays was not taken."""
    waiting = []
    for path in (root / ID / 'consume').rglob('*'):
        try:
            if path.is_file() and not path.name.startswith('.') and now - path.stat().st_ctime > SCAN_WAITS:
                waiting.append(path.name)
        except OSError:
            continue  # taken at this moment
    if not waiting:
        return [Reading('scans', 'scans', 'Scans', 'ok', 'no scan is waiting')]
    waiting.sort()
    more = f' and {len(waiting) - 1} more' if len(waiting) > 1 else ''
    return [Reading('scans', 'scans', 'Scans', 'warning', f'Paperless has not taken {waiting[0]}{more} for an hour.', advice='Look at: mlsk logs paperless')]


def before_start():
    """The files for the text recognition of the chosen languages, once. Paperless itself would fetch them again for every new container,
    and then it does not start without the internet."""
    import cli.base as base
    import yaml
    folder = base.ROOT / ID
    app = yaml.safe_load((folder / 'compose.yaml').read_text())['services']['app']
    wanted = [mount.split(':')[0].rsplit('/', 1)[1].partition('.')[0] for mount in app.get('volumes', []) if mount.startswith('./languages/')]
    missing = [name for name in wanted if not (folder / 'languages' / f'{name}.traineddata').is_file()]
    if not missing:
        return
    packages = ' '.join('tesseract-ocr-' + name.replace('_', '-') for name in missing)
    files = ' '.join(f'{TESSDATA}{name}.traineddata' for name in missing)
    with base.one_line('Downloading the languages of your documents', 'Downloaded the languages of your documents'):
        done = subprocess.run(['docker', 'run', '--rm', '--entrypoint', 'sh', '-v', f'{folder}/languages:/out', app['image'], '-c',
                               f'apt-get -qq update && apt-get -qq install -y {packages} && install -o {c.USER_UID} -g {c.USER_GID} -m 0644 {files} /out/'],
                              capture_output=True, text=True)
        if done.returncode:
            raise RuntimeError('The languages of the documents could not be downloaded. Check the internet connection, then try again.')
