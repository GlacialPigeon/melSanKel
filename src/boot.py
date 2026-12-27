"""Start order after the device was off, and the notice that follows (7.5).

Docker starts every container with a restart policy at the same moment. After a power cut that is a bad order:
Uptime Kuma and the proxy come up before Pi-hole answers, so the first minutes show false alarms and the
router's DNS has nothing to ask. `melsankel-boot.service` therefore runs once per boot (after Docker), waits for
Pi-hole to answer first, starts what is still down in the order of `RESTART_ORDER`, then the applications you
wanted running, and sends one message. When the device is told to restart or to shut down, the unit's ExecStop
says so (while the network and the services are still up) and leaves a marker, so the message after the boot can say
whether the device was switched off properly or lost its power.
"""
import json
import os
import subprocess
import time
from pathlib import Path

import app_registry

MARKER = '_lab/clean-stop.json'
FIRST = 'pihole'
DNS_WAIT_SECONDS = 150
FRESH_BOOT_SECONDS = 600
SEND_ATTEMPTS = 6
SEND_WAIT_SECONDS = 20


def marker_path(root):
    return Path(root) / MARKER


def mark_clean_stop(root, now=None):
    """Written by the unit's ExecStop: the device is being shut down in the normal way."""
    path = marker_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(json.dumps({'stopped': int(now if now is not None else time.time())}) + '\n', encoding='utf-8')
    os.replace(temporary, path)


def consume_marker(root):
    """True when the last shutdown was clean. The marker is removed so the next boot cannot read an old one."""
    path = marker_path(root)
    try:
        json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        clean = False
    else:
        clean = True
    try:
        path.unlink()
    except OSError:
        pass
    return clean


SHUTDOWN_TARGETS = {'reboot.target': 'restart', 'kexec.target': 'restart', 'poweroff.target': 'shutdown', 'halt.target': 'shutdown'}


def shutdown_kind(jobs_text):
    """'restart', 'shutdown' or None, from the output of `systemctl list-jobs --no-legend`.

    While the device goes down systemd has a job for reboot.target or poweroff.target. When the unit is only stopped
    by hand (or by an uninstall) there is none, and then there is nothing to announce."""
    found = {SHUTDOWN_TARGETS[word] for line in jobs_text.splitlines() for word in line.split() if word in SHUTDOWN_TARGETS}
    if 'shutdown' in found:
        return 'shutdown'
    return 'restart' if found else None


def shutdown_message(kind):
    """(level, title, body, command) of the notice when the device is told to restart or to shut down."""
    if kind == 'restart':
        return ('info', 'The server is restarting',
                'All services are off for a few minutes, Pi-hole too. You get a message when they run again.', None)
    return ('info', 'The server is shutting down',
            'All services are off until it is switched on again, Pi-hole too.', None)


def start_order(core, user_apps, wanted, policies):
    """Slugs in the order they should start.

    core: [(RESTART_ORDER, slug)] of the core services; user_apps: slugs of deployed user applications;
    wanted: slugs the user left running; policies: {slug: RESTART_POLICY}. A core service whose policy is `no`
    is left alone (ntfy when Telegram is the only channel), and so is a user application you stopped yourself.
    """
    result = [slug for _, slug in sorted(core) if policies.get(slug, 'unless-stopped') != 'no']
    if FIRST in result:
        result.remove(FIRST)
        result.insert(0, FIRST)
    result.extend(slug for slug in sorted(user_apps) if slug in wanted)
    return result


class Host:
    """What the boot step touches. A fake replaces every method in tests."""

    def __init__(self, root):
        self.root = Path(root)

    def sleep(self, seconds):
        time.sleep(seconds)

    def clock(self):
        return time.time()

    def uptime(self):
        """Seconds since the device started."""
        try:
            return float(Path('/proc/uptime').read_text().split()[0])
        except (OSError, ValueError, IndexError):
            return 0.0

    def order(self):
        raise NotImplementedError

    def running(self, slug):
        raise NotImplementedError

    def start(self, slug):
        """Start the containers that exist; raise RuntimeError with a short reason when that fails."""
        raise NotImplementedError

    def dns_answers(self):
        raise NotImplementedError

    def notify(self, level, title, body, command=None):
        """{channel: SENT|FAILED|MUTED}"""
        raise NotImplementedError

    def jobs(self):
        """The output of `systemctl list-jobs --no-legend`."""
        raise NotImplementedError

    def clean_stop(self):
        return consume_marker(self.root)


def wait_for_dns(host, seconds=DNS_WAIT_SECONDS, step=5):
    """Pi-hole must answer before the others start; stop waiting after `seconds` and go on."""
    deadline = host.clock() + seconds
    while True:
        if host.dns_answers():
            return True
        if host.clock() >= deadline:
            return False
        host.sleep(step)


def start_all(host):
    """(started, already_running, failed{slug: reason}, dns_ok)"""
    started, already, failed = [], [], {}
    dns_ok = True
    for slug in host.order():
        try:
            here = host.running(slug)
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):  # Docker is still busy: the start decides
            here = False
        if here:
            already.append(slug)
        else:
            try:
                host.start(slug)
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
                failed[slug] = str(error) or 'did not start'
                continue
            started.append(slug)
        if slug == FIRST:
            dns_ok = wait_for_dns(host)
    return started, already, failed, dns_ok


def message(clean, started, already, failed, dns_ok, names=None):
    """(level, title, body, command) of the notice after the restart. `names` maps identifiers to names."""
    names = names or {}
    cause = 'It was shut down normally before.' if clean else 'It lost power or crashed before.'
    total = len(started) + len(already) + len(failed)
    lines = [cause]
    if not failed and dns_ok:
        lines.append(f'All {total} services run again.' if total else 'No services are set up yet.')
        return 'info', 'The server started again', '\n'.join(lines), None
    if failed:
        for slug in sorted(failed):
            lines.append(f'{names.get(slug, slug)} did not start: {failed[slug]}')
    if not dns_ok:
        lines.append('Pi-hole does not answer yet, so your network may find no websites for a while.')
    lines.append('Try again: ' + ', '.join('mlsk start ' + slug for slug in sorted(failed)) if failed else 'If it stays like this: mlsk repair dns')
    return 'warning', 'The server started again, but not everything runs', '\n'.join(lines), '/services'


def send_notice(host, level, title, body, command):
    """The network may need a minute after a power cut: try again while every channel fails."""
    for attempt in range(SEND_ATTEMPTS):
        results = host.notify(level, title, body, command)
        if not results or any(value in ('SENT', 'MUTED') for value in results.values()):
            return results
        if attempt + 1 < SEND_ATTEMPTS:
            host.sleep(SEND_WAIT_SECONDS)
    return results


def stop(host):
    """The unit's ExecStop: mark the shutdown as clean and, when the device is going down, say so once.

    One try, no waiting: the device must not be held back by a message. Returns the notice, or None."""
    mark_clean_stop(host.root, host.clock())
    kind = shutdown_kind(host.jobs())
    if kind is None:
        return None
    notice = shutdown_message(kind)
    try:
        host.notify(*notice)
    except Exception:  # a failed message never stops a shutdown
        pass
    return notice


def run(host):
    """The whole boot step. Returns the notice that was built, for the caller and the tests.

    A start by hand (the installation enabling the unit, `systemctl restart`) happens long after the boot: nothing
    restarted, so there is nothing to start in order and nothing to announce. It still makes the unit active, which is
    what lets ExecStop mark the next shutdown as a clean one."""
    if host.uptime() > FRESH_BOOT_SECONDS:
        return None
    clean = host.clean_stop()
    started, already, failed, dns_ok = start_all(host)
    notice = message(clean, started, already, failed, dns_ok, app_registry.names(host.root))
    send_notice(host, *notice)
    return notice


class SystemHost(Host):
    """The real device: Docker Compose for the services, the shared notification code for the message."""

    def _entries(self):
        return json.loads((self.root / '_lab/apps.json').read_text(encoding='utf-8'))

    def _argv(self, slug, entry):
        import app_registry
        import compose_files
        project = ['--project-name', app_registry.project_name(slug)] if app_registry.is_user_app(entry) else []
        return ['docker', 'compose', *project, *compose_files.arguments(self.root / slug, include_managed=True)]

    def order(self):
        import app_intent
        import app_registry
        from catalogue import read_env
        import plugins
        entries = app_registry.with_project(self._entries(), self.root)
        orders = {m.ID: getattr(m, 'RESTART_ORDER', 100) for m in plugins.load('services')}
        core = [(orders.get(e['slug'], 100), e['slug']) for e in entries if not app_registry.is_user_app(e)]
        users = [e['slug'] for e in entries if app_registry.is_user_app(e) and e.get('deployment') == 'deployed']
        wanted = {slug for slug in users if app_intent.wanted(self.root, slug)}
        policies = {}
        for _, slug in core:
            try:
                policies[slug] = read_env(self.root / slug / '.env').get('RESTART_POLICY', 'unless-stopped')
            except OSError:
                policies[slug] = 'unless-stopped'
        self._entry = {e['slug']: e for e in entries}
        return start_order(core, users, wanted, policies)

    def running(self, slug):
        result = subprocess.run([*self._argv(slug, self._entry[slug]), 'ps', '-q', '--status', 'running'],
                                capture_output=True, text=True, timeout=60)
        return bool(result.stdout.strip())

    def start(self, slug):
        try:
            result = subprocess.run([*self._argv(slug, self._entry[slug]), 'up', '-d', '--no-recreate', '--pull', 'never'],
                                    capture_output=True, text=True, timeout=300)
        except subprocess.TimeoutExpired:
            raise RuntimeError('took longer than five minutes')
        if result.returncode != 0:
            lines = [line for line in (result.stderr or result.stdout).splitlines() if line.strip()]
            raise RuntimeError(lines[-1][:160] if lines else 'docker compose failed')

    def dns_answers(self):
        import selftest
        import catalogue
        try:
            return bool(selftest.dns_query(catalogue.HOST, 'pi.hole'))
        except OSError:
            return False

    def notify(self, level, title, body, command=None):
        import notifications
        return notifications.notify(level, title, body, command=command, strict=False)

    def jobs(self):
        try:
            return subprocess.run(['systemctl', 'list-jobs', '--no-legend'], capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.TimeoutExpired):
            return 
