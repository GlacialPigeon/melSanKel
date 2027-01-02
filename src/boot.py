"""Start order after the device was off, and the notice that follows (7.5).

Docker starts every container with a restart policy at the same moment. After a power cut that is a bad order:
Uptime Kuma and the proxy come up before Pi-hole answers, so the first minutes show false alarms and the
router's DNS has nothing to ask. `melsankel-boot.service` therefore runs once per boot (after Docker), waits for
Pi-hole to answer first, starts what is still down in the order of `RESTART_ORDER`, then the applications you
wanted running, and sends one message. When the device is told to restart or to shut down, the unit's ExecStop
says so (while the network and the services are still up) and leaves a marker, so the message after the boot can say
whether the device was switched off properly or lost its power.

A router often needs longer to start than the server. Services that listen on the address of the server cannot start before the
router has given it that address, and Docker does not try again (138). So the boot step waits for the address, and what still did not
start gets another try every five minutes from the checks of the server (`again`).
"""
import contextlib
import json
import os
import re
import subprocess
import time
from pathlib import Path

import app_registry

MARKER = '_lab/clean-stop.json'
FIRST = 'pihole'
DNS_WAIT_SECONDS = 150
FRESH_BOOT_SECONDS = 600
ADDRESS_WAIT_SECONDS = 600  # the checks of the server, which go on trying, begin ten minutes after a start (watch-timer.sh)
ADDRESS_STEP_SECONDS = 3
NO_ADDRESS = 'the server does not have its address yet'
SEND_ATTEMPTS = 11
SEND_WAIT_SECONDS = 30
STATE = '_lab/after-start.json'  # what did not start: {"network": because the address was not there, "services": [slug]}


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


def remember(root, services, network):
    """What the checks of the server start later. Nothing left: no file. The start goes on when it cannot be written."""
    path = Path(root) / STATE
    with contextlib.suppress(OSError):
        if not services:
            path.unlink(missing_ok=True)
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + '.tmp')
        temporary.write_text(json.dumps({'network': bool(network), 'services': sorted(services)}) + '\n', encoding='utf-8')
        os.replace(temporary, path)


def remembered(root):
    """(services, network)"""
    try:
        data = json.loads((Path(root) / STATE).read_text(encoding='utf-8'))
        return [str(slug) for slug in data['services']], bool(data['network'])
    except (OSError, ValueError, KeyError, TypeError):
        return [], False


def forget(root, slug):
    """A person stopped this service, so it is not started again."""
    services, network = remembered(root)
    if slug in services:
        remember(root, [one for one in services if one != slug], network)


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
        """Only for how long something takes: without the internet a Raspberry Pi has the wrong time, and then the time of day jumps."""
        return time.monotonic()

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

    def notify(self, level, title, body, command=None, only=None):
        """{channel: SENT|FAILED|MUTED}. `only`: this channel alone."""
        raise NotImplementedError

    def has_address(self):
        """Whether the server has the address that the services listen on."""
        raise NotImplementedError

    def reporters(self):
        """The services that send a message for each of the others that stands still."""
        raise NotImplementedError

    def stop(self, slug):
        raise NotImplementedError

    def starting(self):
        """Whether the boot step is still at work."""
        raise NotImplementedError

    def log(self, text):
        """One line for whoever looks for the reason later."""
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


def wait_for_address(host, seconds=ADDRESS_WAIT_SECONDS, step=ADDRESS_STEP_SECONDS):
    """How many seconds it took, or None when the address did not come."""
    begin = host.clock()
    while not host.has_address():
        if host.clock() - begin >= seconds:
            return None
        host.sleep(step)
    return host.clock() - begin


def reason(text):
    """What Docker says, for a person. The whole text goes into the log."""
    if 'cannot assign requested address' in text:
        return NO_ADDRESS
    taken = re.search(r':(\d+)(?:/(?:tcp|udp))?\b[^:]*:.*(?:address already in use|port is already allocated)', text)
    if taken:
        return f'port {taken[1]} is already in use'
    for known in (r'^Error response from daemon: ', r'^failed to set up container networking: ', r'^driver failed programming external connectivity on endpoint \S+(?: \(\w+\))?: '):
        text = re.sub(known, '', text)
    return text[:160]


def start_all(host, order=None):
    """(started, already_running, failed{slug: reason}, dns_ok)"""
    started, already, failed = [], [], {}
    dns_ok = True
    for slug in host.order() if order is None else order:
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
                host.log(f'{slug} did not start after the boot: {error}')
                failed[slug] = reason(str(error)) or 'it gave no reason'
                continue
            started.append(slug)
        if slug == FIRST:
            dns_ok = wait_for_dns(host)
    return started, already, failed, dns_ok


def message(clean, started, already, failed, dns_ok, names=None, waited=0):
    """(level, title, body, command) of the notice after the restart. `names` maps identifiers to names. `waited`: seconds without the
    address of the server, None when it is still not there."""
    names = names or {}
    cause = 'It was shut down normally before.' if clean else 'It lost power or crashed before.'
    total = len(started) + len(already) + len(failed)
    lines = [cause]
    if waited is None:
        lines.append('Your services start by themselves when the router is ready.')
        return 'warning', 'The server started again, but the network is not ready', '\n'.join(lines), None
    minutes = round(waited / 60)
    patience = f'It waited {minutes} minute{"" if minutes == 1 else "s"} for the router. ' if minutes else ''
    if not failed and dns_ok:
        lines.append(patience + (f'All {total} services run again.' if total else 'No services are set up yet.'))
        return 'info', 'The server started again', '\n'.join(lines), None
    if patience:
        lines.append(patience.strip())
    for slug in sorted(failed):
        lines.append(f'{names.get(slug, slug)} did not start: {failed[slug].rstrip(".")}.')
    if not dns_ok:
        lines.append('Pi-hole does not answer yet, so your network may find no websites for a while.')
    lines.append('melSanKel tries again every 5 minutes.' if failed else 'If it stays like this: mlsk repair dns')
    return 'warning', 'The server started again, but not everything runs', '\n'.join(lines), '/services'


def send_notice(host, level, title, body, command):
    """The internet may come some minutes after the network: each channel that failed gets another try, also when another one worked."""
    results = host.notify(level, title, body, command)
    for _ in range(SEND_ATTEMPTS - 1):
        failed = [channel for channel, result in results.items() if result == 'FAILED']
        if not failed:
            break
        host.sleep(SEND_WAIT_SECONDS)
        for channel in failed:
            results.update(host.notify(level, title, body, command, only=channel))
    return results


def stop(host):
    """The unit's ExecStop: mark the shutdown as clean and, when the device is going down, say so once.

    One try, no waiting: the device must not be held back by a message. Returns the notice, or None."""
    mark_clean_stop(host.root)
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
    waited, last = 0, []
    remember(host.root, [], False)
    if not host.has_address():
        # Without the network each of the others stands still for them: one message for each, twice. So they start when all of it runs.
        last = [slug for slug in host.reporters() if slug in host.order()]
        remember(host.root, last, True)
        for slug in last:
            with contextlib.suppress(OSError, RuntimeError, ValueError, subprocess.SubprocessError):
                host.stop(slug)
        waited = wait_for_address(host)
        host.log('The address of the server was not there after the boot' + (f' for {waited:.0f} seconds' if waited is not None else ', and it did not come'))
    order = [slug for slug in host.order() if slug not in last]
    started, already, failed, dns_ok = start_all(host, order if waited is None else order + last)
    remember(host.root, [*failed, *(last if waited is None else [])], waited is None or NO_ADDRESS in failed.values())
    notice = message(clean, started, already, failed, dns_ok, app_registry.names(host.root), waited)
    send_notice(host, *notice)
    return notice


def again(host):
    """From the checks of the server, every five minutes: what did not start after the boot. One message when all of it runs, or None."""
    services, network = remembered(host.root)
    if not services or host.starting() or not host.has_address():
        return None
    everything = host.order()
    last = host.reporters() if network else []
    order = [slug for slug in everything if slug in services and slug not in last] + [slug for slug in last if slug in services]
    _, _, failed, _ = start_all(host, order)
    remember(host.root, failed, network)
    if failed:
        return None
    names = app_registry.names(host.root)
    notice = ('recovery', f'All {len(everything)} services run again',
              'The network is back.' if network else ', '.join(names.get(slug, slug) for slug in order) + (' has' if len(order) == 1 else ' have') + ' started.', None)
    host.notify(*notice)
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
            raise RuntimeError(lines[-1].strip() if lines else 'docker compose failed')

    def stop(self, slug):
        subprocess.run([*self._argv(slug, self._entry[slug]), 'stop'], capture_output=True, text=True, timeout=120)

    def has_address(self):
        import catalogue
        try:
            found = subprocess.run(['ip', '-4', '-o', 'addr', 'show'], capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            return True  # not known: then the start decides
        return found.returncode != 0 or any(part.startswith(catalogue.HOST + '/') for part in found.stdout.split())

    def reporters(self):
        import plugins
        return [module.ID for module in plugins.load('services') if getattr(module, 'REPORTS_OTHERS', False)]

    def starting(self):
        try:
            return subprocess.run(['systemctl', 'is-active', 'melsankel-boot.service'], capture_output=True, text=True, timeout=10).stdout.strip() == 'activating'
        except (OSError, subprocess.SubprocessError):
            return False

    def log(self, text):
        import cli.base as base
        base._operations_log(text)

    def dns_answers(self):
        import selftest
        import catalogue
        try:
            return bool(selftest.dns_query(catalogue.HOST, 'pi.hole'))
        except OSError:
            return False

    def notify(self, level, title, body, command=None, only=None):
        import notifications
        return notifications.notify(level, title, body, command=command, strict=False, only=only)

    def jobs(self):
        try:
            return subprocess.run(['systemctl', 'list-jobs', '--no-legend'], capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.TimeoutExpired):
            return 
