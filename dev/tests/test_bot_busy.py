#!/usr/bin/env python3
"""When the bot refuses an action it says what it waits for: its own unfinished action, or an operation on the device."""
import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'src'), str(Path(__file__).parent)]
from _bot_fakes import Chat


class Busy(unittest.TestCase):
    def setUp(self):
        self.chat = Chat(actions=True)
        self.waiting = []
        self.chat.robot.spawn = self.waiting.append  # an action that has started and is not done yet

    def start(self, text):
        self.chat.say(text)
        self.chat.press(self.chat.confirm_button())

    def test_its_own_action_is_named_before_and_after_the_confirmation(self):
        self.chat.say('/update mailpit')
        early = self.chat.confirm_button()
        self.start('/restart vaultwarden')
        self.chat.press(early)
        refused = self.chat.api.edited[-1][2]
        self.assertIn('/restart', refused)
        self.assertRegex(refused, r'since \d\d:\d\d')
        self.assertIn('Nothing was started', refused)
        self.assertTrue(any('update: refused, still doing restart' in line for line in self.chat.log), self.chat.log)
        self.assertIn('/restart', self.chat.say('/update mailpit'))
        self.waiting[0]()
        self.start('/update mailpit')
        self.assertEqual(len(self.waiting), 2)

    def test_an_operation_on_the_device(self):
        self.chat.say('/update mailpit')
        self.chat.device.is_busy = True
        self.chat.press(self.chat.confirm_button())
        self.assertIn('A backup or other work is running on the server', self.chat.api.edited[-1][2])
        self.assertTrue(any('update: refused, an operation on the server' in line for line in self.chat.log), self.chat.log)
        self.assertEqual(self.waiting, [])


class LostConnection(unittest.TestCase):
    """Telegram resets a connection now and then (seen on a Raspberry Pi). A confirmed action still runs, and the bot is free after it."""

    def setUp(self):
        self.chat = Chat(actions=True)
        self.chat.robot.pause = lambda _: None
        self.failing = 0
        for name in ('edit', 'answer'):
            setattr(self.chat.api, name, self.flaky(getattr(self.chat.api, name)))

    def flaky(self, call):
        def wrapped(*args, **options):
            if self.failing:
                self.failing -= 1
                raise RuntimeError('Telegram request failed ([Errno 104] Connection reset by peer).')
            return call(*args, **options)
        return wrapped

    def confirm(self, failing):
        self.chat.say('/update mailpit')
        button = self.chat.confirm_button()
        self.failing = failing
        self.chat.press(button)

    def test_the_action_runs_and_the_result_arrives(self):
        for failing in (1, 2, 3, 4):  # the answer to the button, "Working on it", and the result once or twice
            with self.subTest(failing=failing):
                self.setUp()
                self.confirm(failing)
                self.assertEqual(self.chat.device.ran, ['update mlsk-mailpit'])
                self.assertIs(self.chat.robot.working, False)
                self.assertRegex(self.chat.api.edited[-1][2], r'^✅ Mailpit updated \(\d\d:\d\d\)$')

    def test_a_long_outage_does_not_block_the_next_action(self):
        self.confirm(1000)
        self.assertEqual(self.chat.device.ran, ['update mlsk-mailpit'])
        self.failing = 0
        self.confirm(0)
        self.assertEqual(self.chat.device.ran, ['update mlsk-mailpit'] * 2)

    def test_an_action_that_cannot_start_does_not_block_the_next_one(self):
        def broken(_):
            raise RuntimeError("can't start new thread")
        spawn, self.chat.robot.spawn = self.chat.robot.spawn, broken
        with self.assertRaises(RuntimeError):
            self.confirm(0)
        self.chat.robot.spawn = spawn
        self.confirm(0)
        self.assertEqual(self.chat.device.ran, ['update mlsk-mailpit'])


if __name__ == '__main__':
    unittest.main()
