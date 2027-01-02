"""The questions about backups: the step 9 setup and `mlsk backup configure` (40.2, 43).

Step 9 asks only what has no good default: where the backups go, then the recovery key, then the details of each
destination, which is tested right after they are entered. The schedule and the number of copies start with the
defaults and are changed with `mlsk backup configure` (owner, 25. 12. 2026). The key is typed once per run (I13) and
kept in memory for the tests. Rules and texts that need no terminal are in `backup_settings`.
"""
import json
import os
import pwd
import shutil
import subprocess
import sys
from pathlib import Path

import answers
import backup_inventory
import backup_manager as manager
import backup_settings as rules
import extras
import history
import history_settings
import host_storage
import rclone_config
from interaction import Paused, ask, ask_back, choice, choices, reject
from terminal_format import Progress, blank_line, color, columns, command_block, heading, literal, private_screen, status
from terminal_format import output as print

OTHER = 'other'
BACKUP_FILESYSTEMS = ('ext4', 'xfs', 'btrfs')
NO_BACKUP_WARNING = 'Without a backup your data cannot be restored if this server fails.'


def _menu(options, yes_no=False):
    for number, label in options:
        print(f'  [{number}] {label}')
    print()
    return choice([number for number, _ in options], yes_no=yes_no)


def _yes(question):
    print('  ' + question)
    return _menu([('1', 'Yes'), ('2', 'No')], yes_no=True) == '1'


def home():
    return pwd.getpwnam(manager.configured()['system']['username']).pw_dir


def timezone():
    return manager.configured()['system'].get('timezone', '')


def protected_paths():
    root = manager.root()
    found = []
    apps = root / '_lab/apps.json'
    if apps.exists():
        found += [root / item['slug'] for item in json.loads(apps.read_text())]
    mounts = root / '_lab/data-mounts.json'
    if mounts.exists():
        found += [Path(path) for path in json.loads(mounts.read_text())]
    return found


def clone_roots():
    here = Path(__file__).resolve().parents[1]
    found = [Path(home()) / 'melSanKel']
    if (here / '.git').exists():
        found.append(here)
    return found


# --- One destination ----------------------------------------------------------------------------

def _make_folder(path, identity):
    """The folder of this server, private. A new disk belongs to root: there it is made with sudo and given to the user, the disk stays as it is."""
    try:
        for folder in (path.parent, path):
            if not folder.exists():
                folder.mkdir(mode=0o700, parents=True)
                folder.chmod(0o700)
    except PermissionError:
        if identity['target'] == '/':  # not a disk of its own, so not a place to change with sudo
            raise ValueError('you may not write there. Choose another folder.') from None
        user = manager.configured()['system']
        done = subprocess.run(['sudo', 'install', '-d', '-m', '700', '-o', str(user['uid']), '-g', str(user['gid']), str(path)], check=False)
        if done.returncode:
            raise ValueError('the folder could not be made on this disk.') from None


SAME_DISK = 'If this disk fails, you lose your data and the backups.'


def _on_the_disk_of_the_data(path):
    try:
        return backup_inventory.same_disk(backup_inventory.mount_identity(path), backup_inventory.mount_identity(manager.root()))
    except (OSError, RuntimeError, subprocess.CalledProcessError):
        return False  # only for advice


def _choose_folder(current):
    """(folder, whether the list said already that it is on the disk of the data). A disk of the list, or a folder that is typed."""
    if answers.has('backup_local_folder'):
        return ask('folder', key='backup_local_folder'), False
    standard = rules.default_local_path(home())
    data = host_storage.data_disk()
    print('  Where on this server should its backups go?')
    print('  Best on a disk that does not hold your data.')
    blank_line()

    def options(ready):
        kept = {}
        for folder, text in extras.disk_notes(manager.configured()):
            kept.setdefault(folder or data, []).append(text)
        for path in (standard, *(item['path'] for item in ready)):
            if _on_the_disk_of_the_data(path):
                kept.setdefault('' if path == standard else path, []).append(SAME_DISK)
        found = [*host_storage.rows(ready, kept),
                 (standard, host_storage.here(shutil.disk_usage(home()).free), [standard, *kept.get('', [])]), (OTHER, 'Another folder', ())]
        return [*found, (current, 'Keep it: ' + current, ())] if current else found
    place = host_storage.pick(options, BACKUP_FILESYSTEMS)
    if place != OTHER:
        return place, place != current
    blank_line()
    return ask('folder', key='backup_local_folder'), False


def ask_local(current=None):
    """The folder of the local destination (R14, 10.2, 43.1): returns {'path', 'mount'}."""
    own = rules.own_folder(manager.root())
    while True:
        raw, said = _choose_folder(current)
        try:
            path = rules.check_local_path(raw, stacks=manager.root(), protected=protected_paths(), clone_roots=clone_roots())
            if path.name != own:
                path = path / own  # another installation can have its copies in the same folder; they are never counted or deleted
            identity = backup_inventory.mount_identity(path)
            backup_inventory.check_expected_mount(path, identity)
            _make_folder(path, identity)
            if not os.access(path, os.W_OK):
                raise ValueError('this folder is not writable for you.')
        except (OSError, ValueError, RuntimeError) as exc:
            reject('folder', str(exc))
            blank_line()
            continue
        blank_line()
        if not said and _on_the_disk_of_the_data(path):
            status('', SAME_DISK, 'warning')
        return {'path': str(path), 'mount': identity}


def _problem(name, error):
    """One sentence about a destination that does not work."""
    text = str(error).strip().rstrip('.') if isinstance(error, (ValueError, RuntimeError)) else 'the encrypted test failed'
    if 'password was refused' in text:
        return f'The {rules.spoken(name)} did not accept the username or password.'
    return f'The {rules.spoken(name)} does not work: {text}.'


def _retry(name, installing):
    """The connection or its test failed: try again, or stop (a pause during installation)."""
    print()
    if _menu([('1', 'Enter the connection again'), ('2', 'Pause installation' if installing else 'Cancel')]) == '1':
        return True
    if installing:
        raise Paused()
    raise RuntimeError(f'{rules.LABELS[name]} was not changed.')


def connect(name, key, *, installing=False, reconnect=False):
    """Connect a remote destination and prove with an encrypted round trip that it works."""
    secret = key()  # typed before the first question about the destination, never in the middle of a test
    while True:
        try:
            if reconnect or not rclone_config.exists(name, manager.root()):
                rclone_config.configure(name, manager.root())
            blank_line()
            with Progress(f'Testing the {rules.spoken(name)}') as progress:
                manager.test_remote(name, secret)
                progress.clear()
            status('', f'The {rules.spoken(name)} works', 'success')
            note = getattr(manager.target(name), 'works_note', lambda _root: '')(manager.root())
            if note:
                blank_line()
                print('  ' + note)
            return
        except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
            status('', _problem(name, error), 'error')
            reconnect = _retry(name, installing)


def test_destination(name, key, *, installing=False):
    if name != 'local':
        return connect(name, key, installing=installing)
    try:
        manager.test_local(key())
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        status('', _problem(name, exc), 'error')
        if installing:
            raise Paused() from None
        raise RuntimeError('The local folder did not pass the test.') from None
    status('', 'The local folder works', 'success')


# --- The recovery key ---------------------------------------------------------------------------

class Key:
    """The recovery key of this run. Created and confirmed once, or typed once; never saved."""

    def __init__(self):
        self.value = None

    def __call__(self):
        if self.value is None:
            self.value = self.obtain()
        return self.value

    @staticmethod
    def obtain():
        target = manager.public_path()
        if not target.exists():
            return create()[0]
        if not manager.verified_marker().exists():
            key = Key.saved()
            manager.atomic_text(manager.verified_marker(), 'verified\n', 0o644)
            return key
        return Key.saved()

    @staticmethod
    def saved():
        heading('RECOVERY KEY')
        print('  This server has a recovery key already. Enter the one you saved.')
        blank_line()
        return manager.enter_key('recovery key')


def create(*, rotating=False):
    """Make a key, show it once and ask for it back once (R2, R17, I13). Returns (key, public); a rotation saves it later."""
    title = 'NEW RECOVERY KEY' if rotating else 'RECOVERY KEY'
    key, public = manager.generate_key()
    while True:
        # Only this part is erased, so it asks exactly one question; what is said about the answer stays on the screen.
        with private_screen() as erased:
            heading(title)
            print('  You need this key to restore your backups. Without it they cannot be opened.')
            print('  Save it outside this server, for example on paper or on a USB stick.')
            print('  Vaultwarden alone is not enough, because it runs on this server.')
            blank_line()
            literal(key, indent='    ')
            sys.stdout.flush()
            blank_line()
            print('  The key is shown only once.' + (' It disappears when you confirm it.' if erased else ''))
            blank_line()
            confirmed = ask_back('Enter the key to confirm') == key
        if erased:
            heading(title)
        else:
            blank_line()
        if confirmed:
            break
        status('', 'This is not the same key', 'error')
        blank_line()
        if _menu([('1', 'Show the key again'), ('2', 'Stop' if rotating else 'Pause installation')]) == '2':
            raise Paused()
    status('', 'Recovery key confirmed', 'success')
    if not rotating:
        manager.atomic_text(manager.public_path(), public + '\n', 0o644)
        manager.atomic_text(manager.verified_marker(), 'verified\n', 0o644)
    return key, public


# --- Schedule, retention, limits ----------------------------------------------------------------

def ask_time(default=rules.DEFAULT_TIME):
    zone = timezone()
    return ask(f'backup time (HH:MM{", " + zone if zone else ""})', default=default, check=rules.check_time, key='backup_time')


def ask_schedule(current=None):
    current = current or {}
    print('  How often should a full backup run? A backup stops every service for a few minutes, Pi-hole included, so it runs once a day at most.')
    kind = _menu([('1', 'Every day'), ('2', 'Every week'), ('3', 'Advanced (a systemd calendar expression)')]
                 + ([('4', 'Keep it: ' + rules.short(current))] if current else []))
    if kind == '4':
        return current
    if kind == '1':
        return {'every': 'day', 'time': ask_time(current.get('time', rules.DEFAULT_TIME))}
    if kind == '2':
        print('  On which day?')
        day = _menu([(str(i), rules.WEEKDAY_NAMES[name]) for i, name in enumerate(rules.WEEKDAYS, 1)])
        return {'every': 'week', 'day': rules.WEEKDAYS[int(day) - 1], 'time': ask_time(current.get('time', rules.DEFAULT_TIME))}
    return ask_calendar(current.get('calendar', ''))


def analyze_calendar(expression):
    """(seconds between two runs) of a calendar expression, or ValueError saying what is wrong."""
    result = subprocess.run(['systemd-analyze', 'calendar', '--iterations=6', expression], capture_output=True, text=True)
    if result.returncode:
        raise ValueError('systemd does not understand this schedule. Example: *-*-* 03:00:00 or Mon,Thu *-*-* 04:30:00.')
    return rules.custom_interval(result.stdout)


def ask_calendar(default=''):
    print('  Example: *-*-* 03:00:00 (every day at 03:00) or Mon,Thu *-*-* 04:30:00 (twice a week).')
    while True:
        expression = ask('schedule (systemd calendar expression)', default=default or None, key='backup_schedule')
        try:
            if not rules.CALENDAR_RE.fullmatch(expression):
                raise ValueError('use only letters, digits and the characters * , . : / ~ - in the schedule.')
            return {'every': 'custom', 'calendar': expression, 'interval_s': analyze_calendar(expression)}
        except ValueError as exc:
            reject('schedule', str(exc))
            default = expression


def ask_copies(name, data):
    return int(ask('copies to keep', default=data['retain'].get(name, rules.DEFAULT_RETAIN[name]),
                   check=rules.check_copies, key=f'backup_retain_{name}'))


def ask_limit(name, data):
    current = data['limits'].get(name, 0) // rules.GIB
    # With a limit Enter keeps it, so 0 is the way to take it away.
    raw = ask('maximum space in GiB (0 = no limit)' if current else 'maximum space in GiB (Enter = no limit)', default=current or None,
              optional=True, check=rules.check_limit, key=f'backup_limit_{name}')
    return int(raw) * rules.GIB if raw else 0


def ask_retention(data, names=None):
    for name in names or rules.selected(data):
        blank_line()
        print('  ' + rules.LABELS[name])
        data['retain'][name] = ask_copies(name, data)
        data['limits'][name] = ask_limit(name, data)


# --- Saving and what follows from it ------------------------------------------------------------

def save(data):
    try:
        before = manager.settings() if manager.settings_path().exists() else None
    except RuntimeError:  # settings of another version
        before = None
    manager.atomic_text(manager.settings_path(), rules.dump(data), 0o644)
    history_settings.backups(manager.root(), before, data)
    from backup_timer import write_monitor
    write_monitor(data)


def mark_tested(data, name):
    if name not in data['tested']:
        data['tested'].append(name)
    save(data)


def add_remote(data, name):
    if name not in data['remotes']:
        data['remotes'].append(name)
        data['remotes'] = [item for item in rules.REMOTES if item in data['remotes']]
    data['retain'].setdefault(name, rules.DEFAULT_RETAIN[name])
    data['limits'].setdefault(name, 0)
    if name in data['tested']:
        data['tested'].remove(name)


def apply_timer():
    """The systemd timer follows the settings (R1). It needs administrator rights, so sudo asks once, and only when something is new."""
    import backup_timer
    if os.geteuid() == 0:
        backup_timer.apply()
        return
    if backup_timer.current(manager.settings()):
        return
    print('  Applying the schedule needs administrator rights. sudo may ask for your password.')
    if subprocess.run(['sudo', 'mlsk', 'backup', 'timer']).returncode:
        status('  !', 'The schedule was saved but not applied. Apply it with:', 'warning')
        command_block('sudo mlsk backup timer')


def describe_state(data):
    if not rules.selected(data):
        status('', 'Backups: not configured. ' + NO_BACKUP_WARNING, 'warning')
        blank_line()
    rows = []
    for name in rules.selected(data):
        copies = data['retain'][name]
        rows += [(rules.LABELS[name], color(manager.location(name) if name != 'local' else data['local']['path'], 'cyan')),
                 (' ', f"keeps {copies} backup{'' if copies == 1 else 's'}, {rules.limit_text(data['limits'][name])}"), ('', '')]
    columns([*rows, ('Schedule', rules.short(data['schedule']))])


# --- Step 9 -------------------------------------------------------------------------------------

def ask_where():
    """Where the backups go, in one question. Returns the names of the chosen destinations."""
    labels = [*(rules.CHOICES[name] for name in rules.TARGETS), 'No backups']
    none = str(len(labels))
    print('  A backup is an encrypted copy of all data of your services.')
    while True:
        print('  Where should it go? You can enter more numbers, for example 1 2.\n')
        for number, label in enumerate(labels, 1):
            print(f'  [{number}] {label}')
        print()
        picked = choices([str(number) for number in range(1, len(labels) + 1)], alone=(none,))
        if picked != [none]:
            return [rules.TARGETS[int(number) - 1] for number in picked]
        blank_line()
        status('', NO_BACKUP_WARNING, 'warning')
        blank_line()
        if _menu([('1', 'Continue without backups'), ('2', 'Choose where the backups go')]) == '1':
            return []
        blank_line()


def prepared_details(data):
    """The schedule, the copies and the limits of an answers file (--answers). Nobody is asked about them here."""
    if answers.has('backup_schedule'):
        data['schedule'] = ask_calendar()
    elif answers.has('backup_time'):
        data['schedule'] = {'every': 'day', 'time': ask_time()}
    for name in rules.selected(data):
        if answers.has(f'backup_retain_{name}') or answers.has(f'backup_limit_{name}'):
            print('  ' + rules.LABELS[name])
        if answers.has(f'backup_retain_{name}'):
            data['retain'][name] = ask_copies(name, data)
        if answers.has(f'backup_limit_{name}'):
            data['limits'][name] = ask_limit(name, data)


def saved_settings():
    """The settings of an earlier run of this step, or None. Settings this version cannot use (a destination that was removed
    from melSanKel, say) do not end the installation: there is no backup yet, so the destinations are asked again."""
    if not manager.settings_path().exists():
        return None
    try:
        return manager.settings()
    except RuntimeError as error:
        status('', 'The saved backup settings cannot be used. ' + str(error).split(' Run:')[0], 'warning')
        blank_line()
        return None


def setup():
    """Step 9: where, the recovery key, then the details and the test of each destination. True when ready."""
    if os.geteuid() == 0:
        raise RuntimeError('Run backup setup as the installing user, without sudo.')
    if not manager.public_path().parent.is_dir():
        raise RuntimeError('The core services are not prepared yet. Run: bash install.sh continue')
    before = saved_settings()
    if before is not None and not rules.untested(before):
        return True
    # A step that was interrupted starts again: nothing was backed up yet, and a destination that does not work can be left out.
    chosen = ask_where()
    if not chosen:
        save(rules.new_settings())
        blank_line()
        status('', 'Backups are not set up. Set them up later with: mlsk backup configure', 'warning')
        return True
    key = Key()
    key()
    local = None
    if 'local' in chosen:
        heading('LOCAL FOLDER')
        local = ask_local(((before or {}).get('local') or {}).get('path'))
    data = rules.new_settings(local=local, remotes=[name for name in chosen if name != 'local'])
    prepared_details(data)
    save(data)
    for name in chosen:
        if name == 'local':
            test_destination(name, key, installing=True)
        else:
            # A connection that worked in an earlier run is only tested; one that did not is entered again.
            worked = name in (before or {}).get('tested', []) and rclone_config.exists(name, manager.root())
            if worked:
                heading(rules.LABELS[name])
            connect(name, key, installing=True, reconnect=not worked)
        mark_tested(data, name)
    return True


# --- mlsk backup configure ----------------------------------------------------------------------

def configure():
    if os.geteuid() == 0:
        raise RuntimeError('Run this as the installing user, without sudo.')
    if not manager.settings_path().exists():
        raise RuntimeError('Backups are not set up yet. Run: bash install.sh continue')
    data = manager.settings()
    key = Key()
    changed = {'timer': False, 'new': []}
    while True:
        heading('BACKUP SETTINGS')
        describe_state(data)
        print()
        selected = _menu([('1', 'Destinations'), ('2', 'Schedule'), ('3', 'Retention and limits'), ('4', 'Done')])
        if selected == '1':
            destinations_menu(data, key, changed)
        elif selected == '2':
            data['schedule'] = ask_schedule(data['schedule'])
            save(data)
            changed['timer'] = True
        elif selected == '3':
            if not rules.selected(data):
                print('  There is no destination yet. Add one first.')
                continue
            ask_retention(data)
            save(data)
        else:
            break
    if changed['timer']:
        apply_timer()
    return finish(data, changed['new'])


def targets():
    """mlsk backup targets: the destinations only."""
    if os.geteuid() == 0:
        raise RuntimeError('Run this as the installing user, without sudo.')
    data = manager.settings()
    changed = {'timer': False, 'new': []}
    destinations_menu(data, Key(), changed, leave='Done')
    if changed['timer']:
        apply_timer()
    return finish(data, changed['new'])


def finish(data, new):
    """A destination without a copy yet gets one soon: now, or at the next scheduled run (40.2 point 7)."""
    if not new:
        return None
    print('  ' + ' and '.join(rules.LABELS[name] for name in new) + (' has' if len(new) == 1 else ' have') + ' no backup yet.')
    if _menu([('1', 'Run a backup now'), ('2', 'Wait for the next scheduled backup')]) == '1':
        print('  The backup needs administrator rights. sudo may ask for your password.', flush=True)
        if subprocess.run(['sudo', 'mlsk', 'backup', 'now']).returncode:
            status('  ✗', 'The backup did not finish. The settings are saved. Try the backup again with:', 'error', file=sys.stderr)
            command_block('sudo mlsk backup now', file=sys.stderr)
            raise SystemExit(1)
        return 'now'
    return 'wait'


def destinations_menu(data, key, changed, leave='Back'):
    width = max(len(rules.LABELS[name]) for name in rules.TARGETS)
    while True:
        heading('BACKUP DESTINATIONS')
        options = []
        for index, name in enumerate(rules.TARGETS, 1):
            options.append((str(index), rules.LABELS[name].ljust(width) + "  " + (manager.location(name) if name in rules.selected(data) and name != 'local'
                            else data['local']['path'] if name == 'local' and data.get('local') else 'not set up')))
        options.append((str(len(rules.TARGETS) + 1), leave))
        picked = _menu(options)
        if picked == str(len(rules.TARGETS) + 1):
            return
        name = rules.TARGETS[int(picked) - 1]
        try:
            if name not in rules.selected(data):
                add_destination(data, name, key, changed)
            else:
                edit_destination(data, name, key, changed)
        except RuntimeError as exc:
            reject(rules.LABELS[name], str(exc))


def add_destination(data, name, key, changed):
    if name == 'local':
        data['local'] = ask_local()
        data['retain']['local'] = rules.DEFAULT_RETAIN['local']
        data['limits']['local'] = 0
        data['revision'] = os.urandom(16).hex()
        if 'local' in data['tested']:
            data['tested'].remove('local')
    else:
        add_remote(data, name)
        data['revision'] = os.urandom(16).hex()
    ask_retention(data, [name])
    save(data)
    test_destination(name, key)
    mark_tested(data, name)
    changed['timer'] = True
    changed['new'].append(name)


def edit_destination(data, name, key, changed):
    label = rules.LABELS[name]
    print(f'  {label}')
    options = [('1', 'Test it again'), ('2', 'Change the folder' if name == 'local' else 'Set up the connection again'), ('3', 'Remove'), ('4', 'Back')]
    picked = _menu(options)
    if picked == '1':
        test_destination(name, key)
    elif picked == '2':
        if name == 'local':
            data['local'] = ask_local(data['local']['path'])
            data['revision'] = os.urandom(16).hex()
            save(data)
            test_destination('local', key)
        else:
            connect(name, key, reconnect=True)
            data['revision'] = os.urandom(16).hex()
            save(data)
            history.add('backup.destination_changed', root=manager.root(), id=name, destination=label)
        mark_tested(data, name)
        changed['new'].append(name)
    elif picked == '3':
        remove_destination(data, name, changed)


def remove_destination(data, name, changed):
    """43.2: the existing copies stay unless the owner asks for them to go, and then only on a reachable destination."""
    label = rules.LABELS[name]
    delete = False
    print(f'  What happens to the backups already on {label}?')
    reachable = manager.reachable(name)
    options = [('1', 'Keep existing backups there')]
    if reachable:
        options.append(('2', f'Delete them from {label}'))
    else:
        print(f'  {label} is not reachable now, so the copies there cannot be deleted.')
    if _menu(options) == '2':
        typed = ask(f'type {label} to confirm that every backup there is deleted')
        if typed.strip().lower() != label.lower():
            raise RuntimeError('The name did not match; nothing was removed.')
        delete = True
    last = len(rules.selected(data)) == 1
    if last:
        print('  ' + NO_BACKUP_WARNING)
        print('  The backup schedule and the checks are turned off. The recovery key stays so that old copies can be restored.')
        if _menu([('1', 'Remove the last destination'), ('2', 'Cancel')]) == '2':
            raise RuntimeError('Nothing was removed.')
    if delete:
        (manager.delete_local_copies if name == 'local' else lambda: manager.delete_remote_copies(name))()
        manager.delete_changes(name)
    if name == 'local':
        data['local'] = None
    else:
        data['remotes'].remove(name)
        manager.forget_remote(name)
    data['retain'].pop(name, None)
    data['limits'].pop(name, None)
    if name in data['tested']:
        data['tested'].remove(name)
    pending = manager.pending()
    if name in pending:
        pending.pop(name)
        manager.save_pending(pending)
    save(data)
    changed['timer'] = True
    if name in changed['new']:
        changed['new'].remove(name)
    status('  ✓', f'{label} was removed from the backups.', 'success')
    for line in manager.target(name).removal_notes() if name != 'local' else ():
        print('  ' + line)
    if not delete:
        print(f'  The backups that were already on {label} were left there.')
