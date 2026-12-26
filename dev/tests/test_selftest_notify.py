"""6.3: `mlsk selftest --notify` sends one message of every level to every selected channel."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'src'), str(Path(__file__).parent)]
import notify_mute
import notifications
import selftest
from _fake_servers import FakeNtfy, FakeTelegram, TOKEN
from _sample_config import sample_config


def context(channel, send, stacks):
    config = sample_config()
    config['notifications'] = {'channel': channel}
    ctx = selftest.Context(config, stacks, notify=send, sleep=lambda seconds: None)
    ctx.notify_enabled = True
    return ctx


class Fake(unittest.TestCase):
    def test_both_channels_get_all_four_levels(self):
        sent = []
        ctx = context('both', lambda level, title, body, only: sent.append((only, level)) or {only: 'SENT'}, Path('.'))
        results = selftest.notification_check(ctx)
        self.assertEqual(len(results), 8)
        self.assertEqual({r.status for r in results}, {selftest.PASS})
        self.assertEqual(sent, [(c, l) for c in ('ntfy', 'telegram') for l in ('info', 'recovery', 'warning', 'critical')])

    def test_a_channel_that_is_not_selected_gets_nothing(self):
        sent = []
        selftest.notification_check(context('ntfy', lambda level, title, body, only: sent.append(only) or {only: 'SENT'}, Path('.')))
        self.assertEqual(set(sent), {'ntfy'})

    def test_muted_messages_are_skipped_not_failed_and_not_repeated(self):
        calls = []
        ctx = context('telegram', lambda level, title, body, only: calls.append(level) or {only: 'MUTED'}, Path('.'))
        results = selftest.notification_check(ctx)
        self.assertEqual({r.status for r in results}, {selftest.SKIPPED})
        self.assertEqual(calls, ['info', 'recovery', 'warning', 'critical'], 'a muted message is not sent a second time')
        self.assertIn('/mute_off', results[0].detail)

    def test_a_dead_channel_fails_once_and_the_other_channel_is_still_tested(self):
        def send(level, title, body, only):
            return {only: 'FAILED' if only == 'ntfy' else 'SENT'}

        results = selftest.notification_check(context('both', send, Path('.')))
        self.assertEqual([(r.name, r.status) for r in results if r.name.startswith('ntfy')], [('ntfy info', selftest.FAIL)])
        self.assertEqual([r.status for r in results if r.name.startswith('telegram')], [selftest.PASS] * 4)

    def test_without_the_flag_nothing_is_sent(self):
        sent = []
        ctx = context('both', lambda *a: sent.append(a) or {}, Path('.'))
        ctx.notify_enabled = False
        self.assertEqual(selftest.notification_check(ctx).status, selftest.SKIPPED)
        self.assertEqual(sent, [])


class Servers(unittest.TestCase):
    """The real senders against the fake servers: what the phone would get."""

    def setUp(self):
        self.telegram, self.ntfy = FakeTelegram().start(), FakeNtfy().start()
        self.addCleanup(self.telegram.stop)
        self.addCleanup(self.ntfy.stop)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / 'ntfy').mkdir()
        (self.root / '_lab').mkdir()
        (self.root / 'ntfy/.env').write_text('NTFY_PUBLISHER_USER=publisher\nNTFY_PUBLISHER_TOKEN=tk_test123\n')
        (self.root / '_lab/telegram.json').write_text(json.dumps({'token': TOKEN, 'chat_id': 42}))
        for patcher in (patch.object(notifications, 'root', return_value=self.root),
                        patch.object(notifications, 'load', return_value={'domain': {'name': 'example.org'}, 'network': {'host_ip': '192.0.2.20'},
                                                                          'notifications': {'channel': 'both'}}),
                        patch.object(notifications, 'ntfy_local_address', return_value=self.ntfy.address),
                        patch.object(notifications, 'TELEGRAM_API', self.telegram.base_url),
                        patch.object(notifications.time, 'sleep')):
            patcher.start()
            self.addCleanup(patcher.stop)

    def send(self, level, title, body, only):
        return notifications.notify(level, title, body, strict=False, only=only)

    def test_every_level_arrives_with_its_own_look(self):
        results = selftest.notification_check(context('both', self.send, self.root))
        self.assertEqual({r.status for r in results}, {selftest.PASS}, [r.detail for r in results])
        self.assertEqual([post[1]['priority'] for post in self.ntfy.posts], ['2', '3', '4', '5'])
        self.assertEqual([post[0] for post in self.ntfy.posts], ['lab-info', 'lab-alerts', 'lab-alerts', 'lab-alerts'])
        self.assertEqual([p['disable_notification'] for p in self.telegram.sent], [True, False, False, False])

    def test_a_mute_shows_as_skipped_rows_except_critical(self):
        notify_mute.start(self.root, 3600, False, now=notifications.time.time())
        results = selftest.notification_check(context('ntfy', self.send, self.root))
        self.assertEqual([r.status for r in results], [selftest.SKIPPED] * 3 + [selftest.PASS])
        self.assertEqual([post[1]['priority'] for post in self.ntfy.posts], ['5'])


if __name__ == '__main__':
    unittest.main()
