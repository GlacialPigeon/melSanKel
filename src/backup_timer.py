"""The systemd timer of the backup and its push monitor in Uptime Kuma (40.2, 20.1).

`write_monitor` runs as the installing user (it only writes a file AutoKuma reads); `apply` needs root and
follows the settings, so a changed schedule or destination changes the timer (R1).
"""
import json
import os
import secrets
import string
import subprocess
from pathlib import Path

import backup_manager as manager
import backup_settings as rules
import kuma_api
from system_command import quiet

SERVICE = Path('/etc/systemd/system/melsankel-backup.service')
TIMER = Path('/etc/systemd/system/melsankel-backup.timer')
TOKEN_ALPHABET = string.ascii_letters + string.digits


def monitor_path():
    return manager.root() / 'autokuma/monitors' / kuma_api.PUSH_FILE


def token():
    """The push token of the monitor: kept as long as the file exists so the address never changes."""
    try:
        value = json.loads(monitor_path().read_text()).get('push_token', '')
        if len(value) == 32 and value.isalnum():
            return value
    except (OSError, ValueError):
        pass
    return ''.join(secrets.choice(TOKEN_ALPHABET) for _ in range(32))


def write_monitor(data):
    """A push monitor that turns down when no backup reported within 1.5 intervals. Paused without destinations."""
    path = monitor_path()
    if not path.parent.is_dir():
        return
    seconds = rules.monitor_seconds(data['schedule']) if rules.selected(data) else 36 * 3600
    monitor = kuma_api.push_monitor(token(), seconds)
    monitor['active'] = bool(rules.selected(data))
    manager.atomic_text(path, json.dumps(monitor, indent=2) + '\n', 0o644)


def unit_texts(data):
    # A backup that was missed runs right after the next start. It waits until the services run (boot.py), because it stops and starts them too.
    service = ('[Unit]\nDescription=melSanKel encrypted full backup\nAfter=docker.service melsankel-boot.service\nRequires=docker.service\n'
               '[Service]\nType=oneshot\nExecStart=/usr/local/bin/mlsk backup now\n')
    timer = ('[Unit]\nDescription=melSanKel scheduled encrypted backup\n'
             f"[Timer]\nOnCalendar={rules.calendar_for(data['schedule'])}\nPersistent=true\n"
             '[Install]\nWantedBy=timers.target\n')
    return service, timer


def current(data):
    """Whether the timer on this device already does what the settings say. Everybody may read that."""
    enabled = subprocess.run(['systemctl', 'is-enabled', '--quiet', TIMER.name], capture_output=True).returncode == 0
    if not rules.selected(data):
        return not enabled
    try:
        return enabled and (SERVICE.read_text(), TIMER.read_text()) == unit_texts(data)
    except OSError:
        return False


def _journal(action, path):
    import change_journal
    getattr(change_journal, action)(str(path))


def apply():
    """Write the units and enable the timer; without a destination, switch it off."""
    if os.geteuid() != 0:
        raise PermissionError('Applying the backup schedule needs sudo. Run: sudo mlsk backup timer')
    data = manager.settings()
    if not rules.selected(data):
        if TIMER.exists():
            quiet(['systemctl', 'disable', '--now', 'melsankel-backup.timer'], check=False)
        return False
    service, timer = unit_texts(data)
    for path, text in ((SERVICE, service), (TIMER, timer)):
        _journal('before_file', path)
        if not path.exists() or path.read_text() != text:
            path.write_text(text)
            path.chmod(0o644)
        _journal('after_file', path)
    quiet(['systemctl', 'daemon-reload'])
    quiet(['systemctl', 'enable', 'melsankel-backup.timer'])
    # restart so that a changed schedule applies at once; Persistent=true catches up a missed run
    quiet(['systemctl', 'restart', 'melsankel-backup.timer'])
    return True


if __name__ == '__main__':
    import sys
    from terminal_format import error
    try:
        if sys.argv[1:] == ['apply']:
            apply()
            sys.exit(0)
        if sys.argv[1:] == ['sentence']:
            print(rules.sentence(manager.settings()['schedule']))
            sys.exit(0)
        raise ValueError('Use apply or sentence.')
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError, PermissionError) as exc:
        error('Backup schedule: ' + str(exc))
        sys.exit(1)
