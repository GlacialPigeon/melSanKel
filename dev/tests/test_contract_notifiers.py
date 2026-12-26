"""Contract for every notification channel in src/notifiers/: a new file is checked by the same rules."""
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import channels
import notifications
import plugins
import setup_config

NOTIFIERS = plugins.load("notifiers")


class NotifierContract(unittest.TestCase):
    def test_there_is_at_least_one_channel(self):
        self.assertTrue(NOTIFIERS)

    def test_ids_are_unique_and_not_reserved(self):
        ids = [m.ID for m in NOTIFIERS]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertNotIn("both", ids)

    def test_setup_menu_follows_the_plugins(self):
        n = len(NOTIFIERS)
        self.assertEqual(len(setup_config.NOTIFICATION_LABELS), n + 1)
        self.assertEqual(setup_config.NOTIFICATION_VALUES[:n], tuple(m.ID for m in NOTIFIERS))
        self.assertEqual(setup_config.NOTIFICATION_VALUES[-1], "both")
        self.assertEqual(len(setup_config.NOTIFICATION_NOTES), n + 1)

    def test_selected(self):
        for m in NOTIFIERS:
            self.assertTrue(channels.uses(m.ID, m.ID))
            self.assertTrue(channels.uses("both", m.ID))
            self.assertFalse(channels.uses("nothing", m.ID))
            self.assertEqual([c.ID for c in channels.chosen(m.ID)], [m.ID])
            self.assertEqual(channels.with_added(m.ID, m.ID), m.ID)
        self.assertEqual(channels.chosen(channels.ALL), NOTIFIERS)
        self.assertEqual(channels.with_added(NOTIFIERS[0].ID, NOTIFIERS[1].ID), channels.ALL)

    def test_the_notices_of_wud_are_complete(self):
        for m in NOTIFIERS:
            events = [event for spec in m.WUD_TRIGGERS.values() for event in spec['EVENTS'].split(',')]
            self.assertEqual(sorted(events), ['available', 'failure', 'rollback', 'success'], m.ID)
            self.assertFalse(set(m.WUD_TRIGGERS) & set(m.WUD_OBSOLETE), m.ID)

    def test_notify_sends_only_to_the_chosen_channel(self):
        for chosen in NOTIFIERS:
            with self.subTest(channel=chosen.ID):
                sent = []
                fakes = []
                for m in NOTIFIERS:
                    fake = mock.Mock(ID=m.ID, send=lambda *a, _id=m.ID: sent.append(_id))
                    fakes.append(fake)
                with mock.patch.object(plugins, "load", return_value=fakes), \
                        mock.patch.object(notifications, "root", side_effect=OSError), \
                        mock.patch.object(notifications, "channel", return_value=chosen.ID):
                    result = notifications.notify("info", "t", "b")
                self.assertEqual(sent, [chosen.ID])
                self.assertEqual(result, {chosen.ID: "SENT"})

    def test_a_failing_channel_does_not_stop_the_other(self):
        def boom(*a):
            raise OSError("down")
        first = mock.Mock(ID="a", send=boom)
        second = mock.Mock(ID="b", send=lambda *a: None)
        with mock.patch.object(plugins, "load", return_value=[first, second]), \
                mock.patch.object(notifications, "root", side_effect=OSError), \
                mock.patch.object(notifications, "channel", return_value="both"), \
                mock.patch.object(notifications, "_log_failure"):
            result = notifications.notify("info", "t", "b", strict=False)
        self.assertEqual(result, {"a": "FAILED", "b": "SENT"})


if __name__ == "__main__":
    unittest.main()
