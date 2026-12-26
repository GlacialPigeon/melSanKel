"""The question to the DHCP server: the packets, what counts as an answer, and when nothing has to be asked."""
from __future__ import annotations

import json
import socket
import struct
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
import dhcp_probe as d  # noqa: E402
import static_ip  # noqa: E402

CARD, DEVICE, NUMBER = b'\x02\x00\x00\x00\x00\x01', b'\x02\x00\x00\x00\x00\x02', b'abcd'


def answer(address='192.0.2.50', number=NUMBER, kind=2, port=68, options=b''):
    body = struct.pack('!BBBB4sHH', 2, 1, 6, 0, number, 0, 0x8000) + bytes(4) + socket.inet_aton(address) + bytes(8 + 16 + 192) + d.COOKIE
    body += options + bytes((53, 1, kind, 255))
    udp = struct.pack('!HHHH', 67, port, 8 + len(body), 0) + body
    return bytes(14) + struct.pack('!BBHHHBBH4s4s', 0x45, 0, 20 + len(udp), 1, 0, 64, 17, 0, bytes(4), bytes(4)) + udp


class Packets(unittest.TestCase):
    def test_the_dns_servers_of_the_network(self):
        two = bytes((6, 8)) + socket.inet_aton('192.0.2.20') + socket.inet_aton('192.0.2.1')
        for options, found in ((two, '192.0.2.20 192.0.2.1'), (b'', 'none'), (bytes((6, 200, 1)), '')):
            self.assertEqual(d.offered_dns(answer(options=options), NUMBER), found)
        self.assertEqual(d.offered_dns(answer(number=b'xxxx'), NUMBER), '')
        for said, servers in (('192.0.2.20 192.0.2.1', ['192.0.2.20', '192.0.2.1']), ('none', []), ('', None), (None, None)):
            with patch.object(d, '_as_root', return_value=said) as asked:
                self.assertEqual(d.dns_servers('eth0'), servers)
            asked.assert_called_once_with('eth0', '--dns')

    def test_what_is_sent(self):
        frame = d.discover(CARD, DEVICE, NUMBER, '192.0.2.50')
        self.assertEqual((frame[:6], frame[6:12]), (b'\xff' * 6, CARD), 'the real card sends it, a virtual switch drops others')
        self.assertEqual(d._checksum(frame[14:34]), 0)
        body = frame[42:]
        self.assertEqual((body[4:8], body[28:34], body[236:240]), (NUMBER, DEVICE, d.COOKIE))
        self.assertEqual(body[240:243], bytes((53, 1, 1)), 'DISCOVER only, nothing is leased')
        self.assertEqual(body[243:249], bytes((50, 4)) + socket.inet_aton('192.0.2.50'))
        self.assertNotIn(bytes((50, 4)), d.discover(CARD, DEVICE, NUMBER)[42 + 240:])

    def test_what_counts_as_an_answer(self):
        self.assertEqual(d.offered(answer(), NUMBER), '192.0.2.50')
        self.assertEqual(d.offered(answer(options=b'\x00' + bytes((54, 4, 1, 1, 1, 1))), NUMBER), '192.0.2.50')
        for other in (answer(number=b'else'), answer(kind=6), answer(port=67), b'', bytes(60), answer()[:200], answer(options=bytes((54, 200)))):
            self.assertEqual(d.offered(other, NUMBER), '')


class Network(unittest.TestCase):
    def setUp(self):
        d._PRESENT.clear()
        self.addCleanup(d._PRESENT.clear)

    def test_an_address_from_dhcp_proves_the_server(self):
        for item, asked in (({'dynamic': True}, 0), ({}, 1)):
            d._PRESENT.clear()
            data = SimpleNamespace(stdout=json.dumps([{'addr_info': [{'local': '192.0.2.20', **item}]}]))
            with patch.object(static_ip, 'run', lambda _c: data), patch.object(d, '_as_root', return_value='192.0.2.30') as root:
                self.assertEqual((d.present('eth0'), d.present('eth0')), (True, True))
            self.assertEqual(root.call_count, asked)

    def test_what_the_answers_mean(self):
        for found, present in (('192.0.2.30', True), ('', False), (None, None)):
            d._PRESENT.clear()
            with patch.object(d, '_leased', lambda _i: False), patch.object(d, '_as_root', lambda *_: found):
                self.assertIs(d.present('eth0'), present)
        d._PRESENT['eth0'] = True
        for found, gives in (('192.0.2.50', True), ('192.0.2.30', False), ('', None), (None, None)):
            with patch.object(d, '_as_root', lambda *_: found):
                self.assertIs(d.gives('eth0', '192.0.2.50'), gives)
        d._PRESENT['eth0'] = False
        with patch.object(d, '_as_root', side_effect=AssertionError('nobody to ask')):
            self.assertIs(d.gives('eth0', '192.0.2.50'), False)

    def test_without_sudo_and_without_a_terminal_nothing_is_known(self):
        with patch('os.geteuid', lambda: 1000), patch.object(d.subprocess, 'run', return_value=SimpleNamespace(returncode=1)), \
             patch.object(sys, 'stdin', SimpleNamespace(isatty=lambda: False)):
            self.assertIsNone(d._as_root('eth0', ''))


if __name__ == '__main__':
    unittest.main()
