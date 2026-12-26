#!/usr/bin/env python3
"""A failed destination says why: in the terminal, in the message and in the weekly check."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
import rclone_config


class Reason(unittest.TestCase):
    def test_the_usual_causes_in_words(self):
        for error, host, words in (
                ("couldn't connect SMB: dial tcp 192.168.1.5:445: connect: connection refused", '192.168.1.5', ('192.168.1.5', 'file sharing')),
                ("couldn't connect SMB: dial tcp 100.83.0.1:445: i/o timeout", '100.83.0.1', ('does not answer', 'Tailscale must run on that computer')),
                ("couldn't connect SMB: dial tcp 192.168.1.5:445: i/o timeout", '192.168.1.5', ('Check that it is on',)),
                ('dial tcp: lookup OFFICEPC: no such host', 'OFFICEPC', ('IP address',)),
                ('response error: The attempted logon is invalid. This is either due to a bad username or authentication information.', 'nas', ('password',)),
                ('response error: {Network Name Not Found} The specified share name cannot be found on the remote server.', 'nas', ('share does not exist',)),
                ('response error: {Access Denied} A process has requested access to an object', 'nas', ('may not write',))):
            text = rclone_config.reason('2026/12/24 18:30:00 ERROR : x: ' + error, host)
            for word in words:
                self.assertIn(word, text, error)
            self.assertNotRegex(text, r'[.?!]$|[?!]', 'the sentence around it ends it: "allow it?." was shown')
        self.assertNotIn('Tailscale', rclone_config.reason('i/o timeout', '192.168.1.5'))

    def test_an_unknown_cause_is_shown_as_it_is(self):
        self.assertEqual(rclone_config.reason('first\n2026/12/24 18:30:00 ERROR : something new', 'nas'), 'something new')
        self.assertEqual(rclone_config.reason('', 'nas'), 'no reason was given')


if __name__ == '__main__':
    unittest.main()
