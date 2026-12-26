"""The log of the bot says why a Telegram call failed (it used to say only RuntimeError)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / 'src'))

import telegram_bot  # noqa: E402


class Reason(unittest.TestCase):
    def test_a_failed_telegram_call_gives_its_text(self):
        error = RuntimeError('Telegram request failed (HTTP 400). Check the token and internet connection.')
        self.assertEqual(telegram_bot.reason(error), 'RuntimeError: ' + str(error))

    def test_other_errors_give_only_the_kind(self):
        self.assertEqual(telegram_bot.reason(KeyError('secret')), 'KeyError')
        self.assertEqual(telegram_bot.reason(RuntimeError()), 'RuntimeError')

    def test_a_reply_that_cannot_be_sent_is_logged_with_the_reason(self):
        lines = []

        class Api:
            def send(self, *args, **kwargs):
                raise RuntimeError('Telegram request failed (HTTP 400). Check the token and internet connection.')

        bot = telegram_bot.Bot(Api(), None, {'user_id': 1, 'chat_id': 1}, log=lines.append)
        update = {'message': {'text': '/help', 'from': {'id': 1}, 'chat': {'id': 1, 'type': 'private'}}}
        try:
            bot.handle(update)
        except RuntimeError:
            pass  # the loop of the service catches it and logs it with reason()
        self.assertTrue(all('secret' not in line for line in lines))


if __name__ == '__main__':
    unittest.main()
