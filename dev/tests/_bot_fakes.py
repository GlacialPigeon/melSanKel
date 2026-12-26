"""Shared fakes for the tests of the Telegram bot: a fake Api, a fake device, and helpers that talk to a Bot."""
from __future__ import annotations

import random
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'src')]
import telegram_bot as bot

OWNER = {'user_id': 42, 'chat_id': 42}


class FakeApi:
    def __init__(self):
        self.sent, self.edited, self.answered, self.menu, self.order = [], [], [], None, []

    def send(self, chat_id, text, buttons=None):
        self.sent.append((chat_id, text, buttons))
        self.order.append(buttons)
        return len(self.sent)

    def edit(self, chat_id, message_id, text, buttons=None):
        self.edited.append((chat_id, message_id, text, buttons))
        self.order.append(buttons)

    def answer(self, callback_id, text=''):
        self.answered.append((callback_id, text))

    def set_commands(self, commands):
        self.menu = commands

    def texts(self):
        return [item[1] for item in self.sent]


class FakeDevice(bot.System):
    """Every question of the bot has an answer; a test changes what it needs."""

    def __init__(self):
        self.is_busy, self.ran, self.alerts = False, [], []
        self.rows = [{'app': 'Mailpit', 'container': 'mlsk-mailpit', 'id': 'c1', 'current': '1.32.0', 'new': '1.33.0', 'kind': 'minor', 'link': '', 'self': False},
                     {'app': 'Pi-hole', 'container': 'mlsk-pihole', 'id': 'c2', 'current': '2026.10.1', 'new': '2027.1.0', 'kind': 'major', 'link': 'https://example.org/notes', 'self': False},
                     {'app': 'wud', 'container': 'mlsk-wud', 'id': 'c3', 'current': '9.7.0', 'new': '9.8.0', 'kind': 'patch', 'link': '', 'self': True}]
        self.muted = None
        self.log_text = 'line one\nline two'
        self.app_rows = [{'slug': 'vaultwarden', 'name': 'Vaultwarden', 'kind': 'core', 'state': 'RUNNING', 'url': 'https://vault.example.org', 'deployment': '', 'backup': ''},
                         {'slug': 'pihole', 'name': 'Pi-hole', 'kind': 'core', 'state': 'STOPPED', 'url': '', 'deployment': '', 'backup': ''},
                         {'slug': 'blog', 'name': 'Blog', 'kind': 'user', 'state': 'RUNNING', 'url': 'https://blog.example.org', 'deployment': 'deployed', 'backup': 'all but some folders'}]
        self.history_rows = [{'time': 1000, 'level': 'warning', 'channel': 'ntfy', 'result': 'SENT', 'title': 'Disk is filling up'},
                             {'time': 900, 'level': 'info', 'channel': 'telegram', 'result': 'MUTED', 'title': 'Weekly summary'}]
        self.signups_open = []
        self.dns_error = None

    def core_services(self):
        return [(row['slug'], row['name']) for row in self.app_rows if row['kind'] == 'core'] + [('wud', 'WUD')]

    def services(self):
        return [('Vaultwarden', 'RUNNING'), ('Pi-hole', 'STOPPED')]

    def status(self):
        return {'services_running': 1, 'services_total': 2, 'disk_pct': 61.0, 'disk_free': '12.0 GiB', 'memory_pct': 75.0, 'temperature': 52.0,
                'certificate_days': 58, 'alerts': self.alerts, 'last_run': 1000 - 120, 'last_sent': 1000 - 7200, 'backup_age': 3 * 3600, 'backup_running': self.is_busy}

    def backup_info(self):
        return {'age': 3 * 3600, 'targets': 'Local folder', 'pause': 'about 4 min', 'running': self.is_busy}

    def updates(self):
        return [dict(r) for r in self.rows]

    def check_updates(self):
        self.ran.append('check_updates')
        return self.updates()

    def watch_report(self):
        return [('Disk /', 'ok', 'Disk / is 61% full'), ('Backup', 'critical', 'No backup for 9 days'), ('Time', 'warning', 'Clock is off')]

    def logs(self, slug):
        self.ran.append('logs ' + slug)
        return self.log_text, False

    def apps(self):
        return [dict(r) for r in self.app_rows]

    def net(self):
        return {'ip': '192.0.2.20', 'domain': 'lab.example.org', 'tailscale': 'Running', 'tailscale_ips': ['100.64.0.7']}

    def backup_sizes(self):
        return [('the core', 300 * 1024 ** 2, 70), ('blog', 3 * 1024 ** 3, 400)]

    def history(self):
        return list(self.history_rows)

    def dns(self):
        if self.dns_error:
            raise RuntimeError(self.dns_error)
        return {'total': 1234, 'blocked': 321, 'percent': 26.0, 'clients': 5, 'blocklist': 99999}

    block = {'on': True, 'left': None}
    blocked, allowed = ['ads.example.com', 'track.example.org'], ['known.example.com']

    def blocking(self):
        if self.dns_error:
            raise RuntimeError(self.dns_error)
        return self.block

    def set_blocking(self, on, seconds=None):
        self.ran.append(f'blocking {"on" if on else "off"} {seconds or ""}'.strip())

    def recent_blocked(self):
        if self.dns_error:
            raise RuntimeError(self.dns_error)
        return self.blocked

    def allow_domain(self, domain):
        self.ran.append('allow ' + domain)
        return domain not in self.allowed

    until = None  # of the registration

    def signups_until(self):
        return self.until

    def mute_state(self):
        return self.muted

    def set_mute(self, seconds, everything):
        self.ran.append(f'mute {seconds} {"all" if everything else ""}'.strip())
        self.muted = {'until': 1000 + seconds, 'all': everything}

    def clear_mute(self):
        self.ran.append('unmute')
        self.muted = None

    def run_start(self, slug):
        self.ran.append('start ' + slug)
        return True, slug + ' started.'

    def run_stop(self, slug):
        self.ran.append('stop ' + slug)
        return True, slug + ' stopped.'

    def run_selftest(self):
        self.ran.append('selftest')
        return True, 'Result: 12 passed'

    def run_reboot(self):
        self.ran.append('reboot')
        return True, 'The device restarts in one minute.'

    waiting = True

    def cancel_reboot(self):
        self.ran.append('cancel_reboot')
        return (True, 'The restart is cancelled.') if self.waiting else (False, 'No restart or shutdown is waiting.')

    def open_signups(self, minutes):
        self.ran.append(f'signups open {minutes}')
        return True, 'Sign-ups are open.'

    def close_signups(self):
        self.ran.append('signups close')
        return True, 'Sign-ups are closed.'

    def busy(self):
        return self.is_busy

    def run_backup(self):
        self.ran.append('backup')
        return True, 'Backup finished.'

    def run_restart(self, slug):
        self.ran.append('restart ' + slug)
        return True, slug + ' restarted.'

    def run_update(self, row):
        self.ran.append('update ' + row['container'])
        return True, row['app'] + ' updated.'


def message(user, text, chat_type='private', chat=None):
    return {'message': {'from': {'id': user, 'is_bot': False}, 'chat': {'id': chat or user, 'type': chat_type}, 'text': text}}


class Chat:
    """A Bot with fakes and a clock; `say` and `press` are what the person does."""

    def __init__(self, actions=False, danger=False, device=None):
        self.api, self.device, self.now, self.log = FakeApi(), device or FakeDevice(), [1000.0], []
        self.robot = bot.Bot(self.api, self.device, OWNER, actions=actions, danger=danger, clock=lambda: self.now[0], log=self.log.append,
                             spawn=lambda f: f(), rng=random.Random(1))

    def say(self, text, user=42, step=7):
        self.now[0] += step
        self.robot.handle(message(user, text))
        return self.api.sent[-1][1] if self.api.sent else None

    def press(self, data, user=42, message_id=9, step=7):
        self.now[0] += step
        self.robot.handle({'callback_query': {'id': 'cb' + data, 'from': {'id': user, 'is_bot': False}, 'data': data,
                                              'message': {'message_id': message_id, 'chat': {'id': 42, 'type': 'private'}}}})

    def confirm_button(self):
        """The callback data of the first button of the newest message or edit (Confirm)."""
        return self.api.order[-1][0][0]['callback_data']
