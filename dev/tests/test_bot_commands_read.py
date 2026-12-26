"""The reading commands added in phase 5 (5.1): what they answer, and that they never act."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'src'), str(Path(__file__).parent)]
from _bot_fakes import Chat


class Reading(unittest.TestCase):
    def test_check_updates_lists_what_wud_found(self):
        chat = Chat()
        text = chat.say('/check_updates')
        self.assertIn('<b>Updates</b>', text)
        self.assertIn('Mailpit: 1.32.0 → 1.33.0 (minor)', text)
        self.assertEqual(chat.device.ran, ['check_updates'])

    def test_check_updates_says_when_wud_is_down(self):
        chat = Chat()
        chat.device.check_updates = lambda: (_ for _ in ()).throw(RuntimeError("What's Up Docker is not running."))
        self.assertEqual(chat.say('/check_updates'), "What's Up Docker is not running.")

    def test_watch_shows_the_worst_first(self):
        text = Chat().say('/watch')
        lines = text.split('\n')
        self.assertEqual(lines[0], '<b>Checks</b>')
        self.assertTrue(lines[1].startswith('🚨 Backup'))
        self.assertTrue(lines[2].startswith('⚠️ Time'))
        self.assertTrue(lines[3].startswith('✅ The other check is fine'), lines)
        self.assertEqual(lines[4:], ['Every answer: /watch_all'])
        everything = Chat().say('/watch_all').split('\n')
        self.assertEqual(everything[:3], lines[:3])
        self.assertTrue(everything[3].startswith('✅ Disk /: '))

    def test_logs_without_a_name_gives_buttons_and_a_press_shows_the_log(self):
        chat = Chat()
        chat.say('/logs')
        buttons = chat.api.sent[-1][2]
        self.assertIn({'text': 'Vaultwarden', 'callback_data': 'pick:logs:vaultwarden'}, [b[0] for b in buttons])
        chat.press('pick:logs:vaultwarden')
        self.assertEqual(chat.api.sent[-1][1], '<b>Vaultwarden</b>, the last 2 lines\n<pre>line one\nline two</pre>\nAll of it, on the server: <code>mlsk logs vaultwarden</code>')
        self.assertEqual(chat.device.ran, ['logs vaultwarden'])

    def test_logs_works_with_actions_off_and_escapes_html(self):
        chat = Chat()
        chat.device.log_text = '<script>x</script> & more'
        self.assertIn('&lt;script&gt;x&lt;/script&gt; &amp; more', chat.say('/logs vaultwarden'))

    def test_a_long_log_is_sent_in_several_messages_each_closed(self):
        chat = Chat()
        chat.device.log_text = '\n'.join(f'line {n} ' + 'x' * 90 for n in range(300))
        chat.say('/logs vaultwarden')
        texts = chat.api.texts()
        self.assertGreater(len(texts), 1)
        self.assertTrue(all(len(text) <= 4096 and text.count('<pre>') == text.count('</pre>') for text in texts))

    def test_logs_of_a_mistyped_name_asks_did_you_mean(self):
        chat = Chat()
        text = chat.say('/logs vaultwarde')
        self.assertIn('Did you mean <b>Vaultwarden</b>?', text)
        self.assertEqual(chat.device.ran, [])

    def test_apps_groups_your_apps_and_the_core(self):
        text = Chat().say('/apps')
        self.assertLess(text.index('Your applications'), text.index('<b>melSanKel</b>'))
        self.assertIn('✅ Blog\n', text)
        self.assertIn('<b>melSanKel</b>\n⚠️ Pi-hole: stopped\n', text)

    def test_app_details(self):
        text = Chat().say('/app blog')
        self.assertIn('<b>Blog</b>\nState: running', text)
        self.assertIn('In the backup: all but some folders', text)
        self.assertIn('Address: https://blog.example.org', text)
        self.assertIn('Logs: /logs_blog', text)

    def test_app_unknown_name(self):
        self.assertIn('There is no such application.', Chat().say('/app nothing-like-it'))

    def test_net(self):
        text = Chat().say('/net')
        for part in ('192.0.2.20', 'lab.example.org', 'Tailscale: running (100.64.0.7)'):
            self.assertIn(part, text)

    def test_backups_by_part(self):
        text = Chat().say('/backups')
        self.assertIn('<b>Last backup</b>\nThe core services: 300 MiB, stopped for 1 min', text)
        self.assertIn('blog: 3.00 GiB, stopped for 7 min', text)
        self.assertIn('Together: 3.29 GiB', text)

    def test_backups_without_applications_is_one_line(self):
        chat = Chat()
        chat.device.app_rows = [row for row in chat.device.app_rows if row['kind'] == 'core']
        chat.device.backup_sizes = lambda: [('the core', 19 * 1024 ** 2, 170)]
        self.assertEqual(chat.say('/backups'), '<b>Last backup</b>\nAll services: 19 MiB, stopped for 3 min')

    def test_backups_before_any_record(self):
        chat = Chat()
        chat.device.backup_sizes = lambda: []
        self.assertIn('after the next backup', chat.say('/backups'))

    def test_history(self):
        text = Chat().say('/history')
        self.assertRegex(text, r'^<b>Messages</b>, newest first\n\n<b>\d{4}-\d\d-\d\d</b>\n⚠️ \d\d:\d\d Disk is filling up \(only ntfy\)\nℹ️ \d\d:\d\d Weekly summary \(muted\)$')

    def test_history_says_only_what_was_unusual(self):
        import datetime
        at = lambda day, hour, minute: datetime.datetime(2026, 12, day, hour, minute).timestamp()
        chat = Chat()
        chat.device.history = lambda: [{'time': time, 'level': level, 'channel': channel, 'result': result, 'title': title} for time, level, title, results in (
            (at(25, 21, 7), 'recovery', 'Admin page is off', {'telegram': 'SENT', 'ntfy': 'SENT'}), (at(25, 21, 2), 'warning', 'Admin page is on', {'ntfy': 'SENT'}),
            (at(25, 3, 0), 'critical', 'Backup failed', {'telegram': 'FAILED', 'ntfy': 'SENT'}), (at(24, 20, 0), 'info', 'Backup starting', {'telegram': 'MUTED', 'ntfy': 'MUTED'}),
            (at(24, 19, 0), 'info', 'Test', {'telegram': 'FAILED', 'ntfy': 'FAILED'})) for channel, result in results.items()]
        self.assertEqual(chat.say('/history'), """<b>Messages</b>, newest first

<b>2026-12-25</b>
✅ 21:07 Admin page is off
⚠️ 21:02 Admin page is on (only ntfy)
🚨 03:00 Backup failed (Telegram failed)

<b>2026-12-24</b>
ℹ️ 20:00 Backup starting (muted)
ℹ️ 19:00 Test (not sent)""")
        # an installation with one channel: nothing is missing
        chat.device.history = lambda: [{'time': at(25, 21, 7), 'level': 'info', 'channel': 'ntfy', 'result': 'SENT', 'title': 'Test'}]
        self.assertTrue(chat.say('/history').endswith('ℹ️ 21:07 Test'))

    def test_backup_says_how_long_the_services_were_away(self):
        chat = Chat()
        info = chat.device.backup_info()
        chat.device.backup_info = lambda: {**info, 'downtime': [('The core services', '3 min')]}
        self.assertIn('\nThe core services were stopped for 3 min', chat.say('/backup'))
        chat.device.app_rows = [row for row in chat.device.app_rows if row['kind'] == 'core']
        self.assertIn('\nAll services were stopped for 3 min', chat.say('/backup'))
        chat.device.backup_info = lambda: {**info, 'downtime': [('The core services', '3 min'), ('Blog', '1 min')]}
        self.assertIn('\n\nStopped while they were copied:\nThe core services: 3 min\nBlog: 1 min', chat.say('/backup'))

    def test_the_short_values_of_a_check_that_is_fine(self):
        import watch
        from cli.watching import answers
        found = answers([watch.Reading('certificate', 'certificate', 'Certificate', 'ok', 'The certificate expires in 89 days.', figure='89 days left'),
                         watch.Reading('inodes-system', 'inodes', 'Inodes /', 'ok', 'The system disk uses 1% of its file entries, although it has space left.', lines=('1% of the file entries used',)),
                         watch.Reading('smart-sda', 'smart', 'Disk health /dev/sda', 'skipped', 'no answer'),
                         watch.Reading('disk-system', 'disk', 'Disk /', 'warning', 'The system disk is 85% full, 3 GiB free.', advice='See what can be deleted: mlsk clean --dry-run')])
        self.assertEqual(found, [('Disk /', 'warning', 'The system disk is 85% full, 3 GiB free.\nSee what can be deleted: mlsk clean --dry-run'),
                                 ('Inodes', 'ok', '1% of the file entries used'), ('Certificate', 'ok', '89 days left')])

    def test_the_number_of_checks_that_are_fine(self):
        chat = Chat()
        chat.device.watch_report = lambda: [(f'Check {number}', 'ok', 'fine') for number in range(23)]
        self.assertEqual(chat.say('/watch'), '<b>Checks</b>\n✅ All 23 checks are fine\nEvery answer: /watch_all')

    def test_dns(self):
        text = Chat().say('/dns')
        self.assertIn('Asked: 1234 times', text)
        self.assertIn('Blocked: 321 (26.0%)', text)

    def test_dns_error_is_said_plainly(self):
        chat = Chat()
        chat.device.dns_error = 'Pi-hole is not running.'
        self.assertEqual(chat.say('/dns'), 'Pi-hole is not running.')

    def test_none_of_them_acts_or_needs_the_switches(self):
        chat = Chat()
        for command in ('/check_updates', '/watch', '/apps', '/app blog', '/net', '/backups', '/history', '/dns'):
            chat.say(command)
        self.assertEqual(chat.device.ran, ['check_updates'])  # asking WUD to look is the only thing; nothing is changed
        self.assertFalse(chat.device.is_busy)


if __name__ == '__main__':
    unittest.main()
