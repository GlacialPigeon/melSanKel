#!/usr/bin/env python3
"""Rules of the backup settings (v3): destinations, paths, schedule, retention and limits (10.2, 40.2, 43.1, 18.2)."""
import json, os, sys, tempfile
from pathlib import Path
sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'src')]
import backup_settings as rules


def refused(call, *needles):
    try:
        call()
    except (ValueError, RuntimeError) as exc:
        for needle in needles:
            assert needle in str(exc), (needle, str(exc))
        return
    raise AssertionError('accepted: ' + repr(call))


# --- any subset of destinations, also none --------------------------------------------------------------------------
none = rules.new_settings()
assert rules.selected(none) == [] and none['version'] == 3 and none['tested'] == []
local = rules.new_settings(local={'path': '/home/u/melSanKel_backups', 'mount': {}})
assert rules.selected(local) == ['local'] and local['retain'] == {'local': 7} and local['limits'] == {'local': 0}
every = rules.new_settings(local={'path': '/x', 'mount': {}}, remotes=['samba'])
assert rules.selected(every) == ['local', 'samba'] and every['remotes'] == ['samba']
assert every['retain'] == {'local': 7, 'samba': 30}
assert rules.untested(every) == ['local', 'samba']
every['tested'] = ['local']
assert rules.untested(every) == ['samba']
assert rules.new_settings(local={'path': '/x', 'mount': {}})['revision'] != rules.new_settings(local={'path': '/x', 'mount': {}})['revision']

# --- an old or damaged file is refused with the way out, never guessed (18.2) ---------------------------------------------
with tempfile.TemporaryDirectory() as temp:
    path = Path(temp) / 'backup-settings.json'
    path.write_text(rules.dump(every))
    assert rules.load(path) == every
    path.write_text(json.dumps({'version': 2, 'scope': 'full', 'local_path': '/x', 'remotes': []}))
    refused(lambda: rules.load(path), 'older version', 'bash install.sh uninstall', 'old version of melSanKel')
    path.write_text('not json')
    refused(lambda: rules.load(path), 'older version')
    damaged = json.loads(rules.dump(every))
    damaged['remotes'] = ['dropbox']
    path.write_text(json.dumps(damaged))
    refused(lambda: rules.load(path), 'does not have: dropbox', 'mlsk backup configure')
    damaged = json.loads(rules.dump(every))
    damaged['retain']['local'] = 0
    path.write_text(json.dumps(damaged))
    refused(lambda: rules.load(path), 'retention')

# --- the local folder (R14, 10.2, 43.1) ------------------------------------------------------------------------------
with tempfile.TemporaryDirectory() as temp:
    base = Path(temp).resolve()
    stacks, clone, home = base / 'stacks', base / 'melSanKel', base / 'home'
    for folder in (stacks, clone, home, base / 'other', stacks / 'vaultwarden'):
        folder.mkdir(parents=True, exist_ok=True)
    protected = [stacks / 'vaultwarden']
    check = lambda raw: rules.check_local_path(raw, stacks=stacks, protected=protected, clone_roots=[clone])
    assert rules.default_local_path(str(home)) == str(home / 'melSanKel_backups')
    assert check(str(base / 'other/backups')) == base / 'other/backups'
    assert check(str(stacks / '_backups')) == stacks / '_backups', 'a folder inside the data folder is allowed (10.2)'
    refused(lambda: check(''), 'enter the folder')
    refused(lambda: check('backups'), 'starting with /')
    refused(lambda: check('//nas/share'), 'network path', 'Samba share or NAS')
    refused(lambda: check('\\\\nas\\share'), 'network path')
    refused(lambda: check('/tmp/../etc'), '..')
    refused(lambda: check(str(stacks)), 'melSanKel data itself')
    refused(lambda: check(str(base)), 'melSanKel data itself')
    refused(lambda: check('/'), 'melSanKel data itself')
    refused(lambda: check(str(clone / 'backups')), 'download')
    refused(lambda: check(str(stacks / 'vaultwarden/data')), 'data of a service')
    (base / 'link').symlink_to(base / 'other')
    refused(lambda: check(str(base / 'link/backups')), 'symbolic')
    assert check('~/x').is_absolute() if os.path.expanduser('~') != '~' else True

# --- Samba share ---------------------------------------------------------------------------------------------------------
assert rules.check_samba_share('//192.168.1.10/backups') == ('192.168.1.10', 'backups', '')
assert rules.check_samba_share('//nas.local/share/folder/sub') == ('nas.local', 'share', 'folder/sub')
assert rules.check_samba_share('\\\\nas\\share') == ('nas', 'share', '')
refused(lambda: rules.check_samba_share('/local/path'), '//server/share')
refused(lambda: rules.check_samba_share('//nas/share/../x'), '//server/share')

# --- schedule: daily, weekly, advanced; never more often than once a day (40.2) ------------------------------------
assert rules.check_time('03:00') is None and rules.check_time('24:00') and rules.check_time('3:00') and rules.check_time('03:60')
assert rules.calendar_for({'every': 'day', 'time': '03:00'}) == '*-*-* 03:00:00'
assert rules.calendar_for({'every': 'week', 'day': 'sun', 'time': '04:30'}) == 'Sun *-*-* 04:30:00'
assert rules.calendar_for({'every': 'custom', 'calendar': 'Mon,Thu *-*-* 04:30:00'}) == 'Mon,Thu *-*-* 04:30:00'
refused(lambda: rules.calendar_for({'every': 'custom', 'calendar': 'x; rm -rf /'}), 'Invalid')
refused(lambda: rules.calendar_for({'every': 'week', 'day': 'someday', 'time': '04:30'}), 'Invalid')
assert rules.interval_seconds({'every': 'day', 'time': '03:00'}) == 86400
assert rules.monitor_seconds({'every': 'day', 'time': '03:00'}) == 36 * 3600, 'daily: 36 h'
assert rules.monitor_seconds({'every': 'week', 'day': 'mon', 'time': '03:00'}) == 252 * 3600, 'weekly: 252 h'
assert rules.monitor_seconds({'every': 'custom', 'calendar': 'x', 'interval_s': 2 * 86400}) == 3 * 86400
refused(lambda: rules.interval_seconds({'every': 'custom', 'calendar': 'hourly'}), 'Invalid')
# an own expression that means every day or one day a week is said in words, any other one as it was typed
own = {text: {'every': 'custom', 'calendar': text, 'interval_s': 86400} for text in ('*-*-* 03:00:00', '*-*-* 03:00', 'Sun *-*-* 04:30:00', 'Mon,Thu *-*-* 04:30:00', '*-*-* 03:00:30')}
assert [rules.short(item) for item in own.values()] == ['every day at 03:00', 'every day at 03:00', 'every Sunday at 04:30', 'Mon,Thu *-*-* 04:30:00', '*-*-* 03:00:30']
assert rules.sentence(own['*-*-* 03:00:00']) == 'Backups run every day at 03:00'
assert rules.sentence(own['Mon,Thu *-*-* 04:30:00']) == 'Backups run on the schedule Mon,Thu *-*-* 04:30:00'
daily = '''Normalized form: *-*-* 03:00:00
    Next elapse: Thu 2026-11-05 03:00:00 CET
       (in UTC): Thu 2026-11-05 02:00:00 UTC
       From now: 1h left
       Iter. #2: Fri 2026-11-06 03:00:00 CET
       (in UTC): Fri 2026-11-06 02:00:00 UTC
       Iter. #3: Sat 2026-11-07 03:00:00 CET
       (in UTC): Sat 2026-11-07 02:00:00 UTC
'''
assert rules.custom_interval(daily) == 86400
twice = '''    Next elapse: Mon 2026-11-09 04:30:00 UTC
       Iter. #2: Thu 2026-11-12 04:30:00 UTC
       Iter. #3: Mon 2026-11-16 04:30:00 UTC
'''
assert rules.custom_interval(twice) == 3 * 86400, 'the shortest gap counts, and a device on UTC prints no UTC lines'
hourly = '''    Next elapse: Mon 2026-11-09 04:00:00 UTC
       Iter. #2: Mon 2026-11-09 05:00:00 UTC
'''
refused(lambda: rules.custom_interval(hourly), 'once a day at most')
refused(lambda: rules.custom_interval('    Next elapse: Mon 2026-11-09 04:00:00 UTC\n'), 'only once')

# --- retention and limits (T19) -------------------------------------------------------------------------------------
assert rules.check_copies('1') is None and rules.check_copies('0') and rules.check_copies('x')
assert rules.check_limit('50') is None and rules.check_limit('0') is None and rules.check_limit('-1') and rules.check_limit('x')
assert rules.limit_text(0) == 'no size limit' and rules.limit_text(50 * rules.GIB) == 'at most 50 GiB'
# no internal names in the labels the owner reads
assert set(rules.LABELS.values()) == {'Local folder', 'Samba share', 'SFTP server'}
print('BACKUP SETTINGS OK: subsets, v3 format guard, local folder rules, Samba share, schedule, intervals, retention and limits')
