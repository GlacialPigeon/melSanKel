"""5.10: the bot loop and the notifiers against fake Telegram and ntfy servers (real HTTP, no internet)."""
import itertools
import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _bot_fakes as fakes
from _bot_fakes import OWNER, message
from _fake_servers import FakeNtfy, FakeTelegram, TOKEN
import notifications
import notify_mute
import telegram_bot as bot


def callback(user, data, message_id=9, chat=42):
    return {'callback_query': {'id': 'cb' + data, 'from': {'id': user, 'is_bot': False}, 'data': data,
                               'message': {'message_id': message_id, 'chat': {'id': chat, 'type': 'private'}}}}


class Loop(unittest.TestCase):
    """The real `run` loop with the real Api and telegram_request, talking to a local server. It runs in a thread
    for the whole test, so a confirmation button still belongs to the Bot that asked."""

    def setUp(self):
        self.server = FakeTelegram().start()
        self.addCleanup(self.server.stop)
        patcher = patch.object(notifications, 'TELEGRAM_API', self.server.base_url)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.device = fakes.FakeDevice()
        self.log, self.pauses, self.stopped = [], [], threading.Event()
        self.settings = {'enabled': True, 'actions': False, 'danger': False}
        self.thread = None

    def start(self, **settings):
        self.settings.update(settings)
        api = bot.Api(TOKEN, notifications.telegram_request)

        def pause(seconds):
            self.pauses.append(seconds)
            time.sleep(0.01)

        self.thread = threading.Thread(target=bot.run, args=(api, self.device, OWNER, lambda: self.settings), daemon=True,
                                       kwargs={'log': self.log.append, 'sleep': pause, 'stop': self.stopped.is_set, 'spawn': lambda f: f()})
        self.thread.start()
        self.addCleanup(self.stop)

    def stop(self):
        self.stopped.set()
        self.thread.join(5)

    def wait(self, condition, seconds=5):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if condition():
                return True
            time.sleep(0.01)
        return False

    def settle(self):
        """Enough rounds that anything that was going to happen has happened."""
        before = self.server.calls.count('getUpdates')
        self.assertTrue(self.wait(lambda: self.server.calls.count('getUpdates') > before + 3))

    def test_owner_is_answered_stranger_is_not_and_the_menu_is_set(self):
        self.server.push(message(7, '/status'))
        self.server.push(message(42, '/status'))
        self.start()
        self.assertTrue(self.wait(lambda: self.server.texts()))
        self.settle()
        self.assertEqual(len(self.server.texts()), 1, 'only the owner got an answer')
        self.assertIn('Services', self.server.texts()[0])
        self.assertEqual({c['command'] for c in self.server.menu}, {c.name for c in bot.COMMANDS if c.kind == 'read'})

    def test_actions_on_adds_the_action_commands_to_the_menu(self):
        self.start(actions=True)
        self.assertTrue(self.wait(lambda: self.server.menu))
        names = {c['command'] for c in self.server.menu}
        self.assertIn('restart', names)
        self.assertNotIn('reboot', names, 'dangerous commands need their own switch')

    def test_a_restart_needs_the_button_and_runs_exactly_once(self):
        self.start(actions=True)
        self.server.push(message(42, '/restart vaultwarden'))
        self.assertTrue(self.wait(lambda: self.server.sent))
        self.settle()
        self.assertEqual(self.device.ran, [], 'nothing runs before the button')
        data = self.server.sent[-1]['reply_markup']['inline_keyboard'][0][0]['callback_data']
        self.server.push(callback(42, data))
        self.assertTrue(self.wait(lambda: self.device.ran))
        self.server.push(callback(42, data))   # the same button again
        self.settle()
        self.assertEqual(self.device.ran, ['restart vaultwarden'], 'a button works once')

    def test_a_stranger_cannot_press_the_button(self):
        self.start(actions=True)
        self.server.push(message(42, '/restart vaultwarden'))
        self.assertTrue(self.wait(lambda: self.server.sent))
        data = self.server.sent[-1]['reply_markup']['inline_keyboard'][0][0]['callback_data']
        self.server.push(callback(7, data))
        self.settle()
        self.assertEqual(self.device.ran, [])

    def test_a_long_log_goes_out_in_several_messages_within_the_limit(self):
        self.device.log_text = '\n'.join('line %04d ' % n + 'x' * 70 for n in range(300))
        self.server.push(message(42, '/logs vaultwarden'))
        self.start()
        self.assertTrue(self.wait(lambda: len(self.server.sent) >= 2))
        self.settle()
        self.assertGreater(len(self.server.sent), 1)
        self.assertTrue(all(len(text) <= 4096 for text in self.server.texts()))
        for text in self.server.texts():
            self.assertEqual(text.count('<pre>'), text.count('</pre>'), 'every piece closes its own block')

    def test_an_outage_is_logged_once_and_the_loop_recovers(self):
        self.server.fail_next = 3
        self.server.push(message(42, '/status'))
        self.start()
        self.assertTrue(self.wait(lambda: self.server.texts()))
        self.settle()
        self.assertEqual(self.log.count('Telegram is not reachable. Trying again.'), 1)
        self.assertIn('Telegram is reachable again.', self.log)
        self.assertEqual(len(self.server.texts()), 1)
        self.assertTrue(all(wait > 0 for wait in self.pauses))

    def test_the_token_never_reaches_the_log(self):
        self.server.fail_next = 2
        self.start()
        self.assertTrue(self.wait(lambda: self.server.calls.count('getUpdates') > 4))
        self.assertFalse([line for line in self.log if TOKEN in line or TOKEN.split(':')[1] in line])


class Notifiers(unittest.TestCase):
    """`notifications.notify` for every level and channel, with and without mute, through real HTTP."""

    def setUp(self):
        self.telegram, self.ntfy = FakeTelegram().start(), FakeNtfy().start()
        self.addCleanup(self.telegram.stop)
        self.addCleanup(self.ntfy.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / 'ntfy').mkdir()
        (self.root / '_lab').mkdir()
        (self.root / 'ntfy/.env').write_text('NTFY_PUBLISHER_USER=publisher\nNTFY_PUBLISHER_TOKEN=tk_test123\n')
        (self.root / '_lab/telegram.json').write_text(json.dumps({'token': TOKEN, 'chat_id': 42}))
        self.channel = 'both'
        for patcher in (patch.object(notifications, 'root', return_value=self.root),
                        patch.object(notifications, 'load', side_effect=lambda: {'domain': {'name': 'example.org'}, 'network': {'host_ip': '192.0.2.20'},
                                                                                   'notifications': {'channel': self.channel}}),
                        patch.object(notifications, 'ntfy_local_address', return_value=self.ntfy.address),
                        patch.object(notifications, 'TELEGRAM_API', self.telegram.base_url),
                        patch.object(notifications.time, 'sleep')):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_event_level_channel(self):
        priorities = {'critical': '5', 'warning': '4', 'recovery': '3', 'info': '2'}
        topics = {'critical': 'lab-alerts', 'warning': 'lab-alerts', 'recovery': 'lab-alerts', 'info': 'lab-info'}
        for level, channel in itertools.product(priorities, ('ntfy', 'telegram', 'both')):
            with self.subTest(level=level, channel=channel):
                self.channel = channel
                self.ntfy.posts.clear()
                self.telegram.sent.clear()
                result = notifications.notify(level, 'Disk almost full', 'Disk / is 97% full.', url='https://kuma.example.org', command='/disk')
                self.assertEqual(result, {name: 'SENT' for name in (('ntfy', 'telegram') if channel == 'both' else (channel,))})
                if channel in ('ntfy', 'both'):
                    (topic, headers, text), = self.ntfy.posts
                    self.assertEqual((topic, headers['priority'], headers['click']), (topics[level], priorities[level], 'https://kuma.example.org'))
                    self.assertIn('On Telegram: /disk', text, 'ntfy has no buttons, so the text names the command')
                else:
                    self.assertEqual(self.ntfy.posts, [])
                if channel in ('telegram', 'both'):
                    payload, = self.telegram.sent
                    self.assertEqual(payload['disable_notification'], level == 'info', 'info is silent, the rest rings')
                    self.assertNotIn('On Telegram', payload['text'], 'Telegram has the buttons itself')
                else:
                    self.assertEqual(self.telegram.sent, [])

    def test_without_a_link_a_tap_opens_uptime_kuma(self):
        self.channel = 'ntfy'
        notifications.notify('warning', 'Title', 'Body')
        self.assertEqual(self.ntfy.posts[0][1]['click'], 'https://kuma.example.org')

    def test_mute_drops_everything_but_critical_and_records_it(self):
        self.channel = 'both'
        notify_mute.start(self.root, 3600, False, now=notifications.time.time())
        quiet = notifications.notify('warning', 'Warm', 'Hot')
        self.assertEqual(quiet, {'ntfy': 'MUTED', 'telegram': 'MUTED'})
        self.assertEqual((self.ntfy.posts, self.telegram.sent), ([], []))
        loud = notifications.notify('critical', 'Dead', 'Gone')
        self.assertEqual(loud, {'ntfy': 'SENT', 'telegram': 'SENT'})
        notify_mute.start(self.root, 3600, True, now=notifications.time.time())
        self.assertEqual(notifications.notify('critical', 'Dead', 'Gone'), {'ntfy': 'MUTED', 'telegram': 'MUTED'})

    def test_a_refused_token_is_a_failure_for_that_channel_only(self):
        self.channel = 'both'
        (self.root / 'ntfy/.env').write_text('NTFY_PUBLISHER_USER=publisher\nNTFY_PUBLISHER_TOKEN=tk_wrong\n')
        with patch.object(notifications, 'pinned_https') as outside:
            outside.request.return_value = (401, b'')
            result = notifications.notify('warning', 'T', 'B', strict=False)
        self.assertEqual(result, {'ntfy': 'FAILED', 'telegram': 'SENT'})
        self.assertEqual(len(self.telegram.sent), 1)


if __name__ == '__main__':
    unittest.main()
