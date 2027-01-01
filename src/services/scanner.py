"""Extra service: a shared folder for scanners (`mlsk scanner on`). What they save there goes to Paperless. One file, one Compose project."""
import json
import os

import catalogue as c

ID = 'scanner'
LABEL = 'Scanner'
ORDER = 130
CHANGELOG = 'https://github.com/crazy-max/docker-samba/releases'
EXTRA_OF = 'paperless'
CHANGED_LOGINS = (LABEL,)  # nobody can change it but melSanKel: `mlsk scanner on` makes a new one
CREDENTIALS = ('SCANNER_USER', 'SCANNER_PASSWORD', None)
RESTART_ORDER = 21
SHARE = 'scanner'
PORT = 445
PORTS = 'scans from your printer or scanner'


def place(host):
    """The address of the folder, as Windows writes it."""
    return f'\\\\{host}\\{SHARE}'


def build(shared):
    """Creates the App of this service. `shared` carries values that a later service needs."""
    password = c.typed_password()
    a = c.App(ID, LABEL, 'Files & documents', 'crazymax/samba', env={'SCANNER_USER': SHARE, 'SCANNER_PASSWORD': password},
              mounts=['./samba.json:/data/config.yml:ro', './password:/run/scanner-password:ro', f'../{EXTRA_OF}/consume:/scanner'],
              login='Only for a scanner or a printer in your network. The folder, the user name and the password: mlsk scanner',
              source='https://github.com/crazy-max/docker-samba')
    a.quick_start()
    app = a.compose['services']['app']
    app['ports'] = [f'{c.HOST}:{PORT}:{PORT}']
    a.dirs.pop('password', None)
    # JSON is YAML too, and nothing in it needs quoting rules. Only private addresses may connect.
    a.file('samba.json', json.dumps({
        'auth': [{'user': SHARE, 'group': SHARE, 'uid': c.USER_UID, 'gid': c.USER_GID, 'password_file': '/run/scanner-password'}],
        'global': ['server min protocol = SMB2', 'disable netbios = yes'],
        'share': [{'name': SHARE, 'path': '/scanner', 'browsable': 'yes', 'readonly': 'no', 'guestok': 'no', 'validusers': SHARE, 'writelist': SHARE}]}, indent=2) + '\n', 0o644)
    a.file('password', password, 0o600)


def people_changed(root):
    group_folders(root)


def group_folders(root):
    """A folder for every group of `mlsk people`, so that the documents of a department get its name as a tag. Folders are only added."""
    import people
    place = root / EXTRA_OF / 'consume'
    if not (root / ID).is_dir() or not place.is_dir():
        return []
    groups = people.load(root)['groups']
    names = list(groups)
    for name in names:
        folder = place / name
        old = next((place / one for one in reversed(groups[name].get(people.WAS, [])) if one not in groups and (place / one).is_dir()), None)
        if old and not folder.exists():
            old.rename(folder)  # what waits in it goes along
        if not folder.exists():
            folder.mkdir(mode=0o755)
            if os.geteuid() == 0:
                os.chown(folder, c.USER_UID, c.USER_GID)
    return names


def before_start():
    import cli.base as base
    group_folders(base.ROOT)
