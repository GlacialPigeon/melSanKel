#!/usr/bin/env python3
"""The systemd units and the push monitor follow the settings (R1, 40.2, 20.1)."""
import json, sys, tempfile
from pathlib import Path
from unittest.mock import patch
sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'src')]
import backup_manager as manager
import backup_settings as rules
import backup_timer

with tempfile.TemporaryDirectory() as temp:
    base = Path(temp)
    root = base / 'stacks'
    (root / '_lab').mkdir(parents=True)
    (root / 'autokuma/monitors').mkdir(parents=True)
    with patch.object(manager, 'root', return_value=root):
        # --- the units ---------------------------------------------------------------------------------------------------
        data = rules.new_settings(local={'path': '/x', 'mount': {}})
        service, timer = backup_timer.unit_texts(data)
        assert 'ExecStart=/usr/local/bin/mlsk backup now' in service and 'backup-all' not in service
        assert 'OnCalendar=*-*-* 03:00:00' in timer and 'Persistent=true' in timer, timer
        data['schedule'] = {'every': 'week', 'day': 'sun', 'time': '04:30'}
        assert 'OnCalendar=Sun *-*-* 04:30:00' in backup_timer.unit_texts(data)[1]
        data['schedule'] = {'every': 'custom', 'calendar': 'Mon,Thu *-*-* 04:30:00', 'interval_s': 3 * 86400}
        assert 'OnCalendar=Mon,Thu *-*-* 04:30:00' in backup_timer.unit_texts(data)[1]

        # --- the push monitor: 1.5 intervals, a stable token, paused without a destination ------------------------------------
        data = rules.new_settings(local={'path': '/x', 'mount': {}})
        backup_timer.write_monitor(data)
        file = root / 'autokuma/monitors/backup.json'
        first = json.loads(file.read_text())
        assert first['type'] == 'push' and first['interval'] == 36 * 3600 and first['active'] is True
        assert len(first['push_token']) == 32 and first['push_token'].isalnum() and backup_timer.token() == first['push_token']
        data['schedule'] = {'every': 'week', 'day': 'mon', 'time': '03:00'}
        backup_timer.write_monitor(data)
        second = json.loads(file.read_text())
        assert second['interval'] == 252 * 3600 and second['push_token'] == first['push_token'], 'the address never changes'
        backup_timer.write_monitor(rules.new_settings())
        assert json.loads(file.read_text())['active'] is False, 'no destination: the monitor is paused, not deleted (AutoKuma keeps it)'
        assert json.loads(file.read_text())['push_token'] == first['push_token']

        # --- applying: root only, units in the journal, no timer without a destination ---------------------------------------
        service_file, timer_file = base / 'melsankel-backup.service', base / 'melsankel-backup.timer'
        manager.atomic_text(manager.settings_path(), rules.dump(data))
        try:
            with patch.object(backup_timer.os, 'geteuid', return_value=1000):
                backup_timer.apply()
        except PermissionError as exc:
            assert 'sudo mlsk backup timer' in str(exc)
        else:
            raise AssertionError('applying the schedule needs root')
        calls, journal = [], []
        def run(argv, **kw):
            calls.append(argv)
            return backup_timer.subprocess.CompletedProcess(argv, 0, '', '')
        with patch.object(backup_timer.os, 'geteuid', return_value=0), patch.object(backup_timer, 'SERVICE', service_file), patch.object(backup_timer, 'TIMER', timer_file), \
             patch.object(backup_timer.subprocess, 'run', side_effect=run), patch.object(backup_timer, '_journal', side_effect=lambda a, p: journal.append((a, Path(p).name))):
            assert backup_timer.apply() is True
            assert 'OnCalendar=Mon *-*-* 03:00:00' in timer_file.read_text()
            assert [a for a, _ in journal] == ['before_file', 'after_file'] * 2
            assert ['systemctl', 'enable', 'melsankel-backup.timer'] in calls and ['systemctl', 'restart', 'melsankel-backup.timer'] in calls
            # the schedule changes: the same units are rewritten, nothing else is needed (R1)
            assert backup_timer.current(data), 'just applied: nothing is left to do with sudo'
            data['schedule'] = {'every': 'day', 'time': '05:00'}
            assert not backup_timer.current(data)
            data['schedule'] = {'every': 'custom', 'calendar': 'Mon *-*-* 03:00:00', 'interval_s': 7 * 86400}
            assert backup_timer.current(data), 'the same times in other words need no new timer'
            with patch.object(backup_timer.subprocess, 'run', side_effect=lambda argv, **kw: backup_timer.subprocess.CompletedProcess(argv, 1, '', '')):
                assert not backup_timer.current(data), 'the right file, but switched off'
                assert backup_timer.current(rules.new_settings()), 'no destination and no timer'
            assert not backup_timer.current(rules.new_settings()), 'no destination, but the timer still runs'
            data['schedule'] = {'every': 'day', 'time': '05:00'}
            manager.atomic_text(manager.settings_path(), rules.dump(data))
            backup_timer.apply()
            assert 'OnCalendar=*-*-* 05:00:00' in timer_file.read_text()
            # the last destination goes: the timer is switched off
            manager.atomic_text(manager.settings_path(), rules.dump(rules.new_settings()))
            calls.clear()
            assert backup_timer.apply() is False
            assert ['systemctl', 'disable', '--now', 'melsankel-backup.timer'] in calls
print('BACKUP TIMER OK: units per schedule, push monitor 1.5 x interval with a stable token, paused without destination, journal and root')

# --- step 9 as written in the installer: destinations, then the key, and the backup steps skip without destinations (10.2) ---
ROOT = Path(__file__).resolve().parents[1]
text = (ROOT / 'scripts/continue.sh').read_text()
assert 'backup_phase() {' in text and 'backup_manager.py" count' in text
order = [text.index(marker) for marker in ('phase backup-ready', 'phase first-backup backup_phase sudo mlsk backup now', 'phase backup-timer backup_phase')]
assert order == sorted(order), 'setup first, then the first backup, then the timers'
assert 'backup-all' not in text and 'backup-all' not in (ROOT / 'scripts/backup-timer.sh').read_text()
assert 'python3 "$ROOT/src/backup_timer.py" apply' in (ROOT / 'scripts/backup-timer.sh').read_text()
setup_source = (ROOT / 'src/backup_configure.py').read_text()
setup_source = setup_source[setup_source.index('def setup():'):]
assert setup_source.index('ask_where()') < setup_source.index('    key()\n') < setup_source.index('ask_local(') < setup_source.index('test_destination('), 'where, then the key, then the details and the tests'
print('BACKUP STEP 9 OK: destinations, then key, then first backup; skipped on purpose without destinations')
