"""Offline Pi-hole DNS probe tests with a fake UDP socket."""
import ipaddress
import socket
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from app_integration_dns import pihole_dns_matches, pihole_dns_ready_for_saved


def manifest():
    return {"schema_version": 1,
            "app": {"name": "Website", "slug": "website"},
            "source": {"type": "compose", "file": "compose.yaml"},
            "web": {"enabled": True, "service": "app",
                    "port": 80, "subdomain": "website"}}


def reply_for(request, *, ip="192.168.1.9", flags=0x8180, count=1,
              wrong_id=False, question=None, name=b"\xc0\x0c", rtype=1):
    txid = struct.unpack_from("!H", request)[0] ^ (1 if wrong_id else 0)
    header = struct.pack("!HHHHHH", txid, flags, 1, count, 0, 0)
    question = request[12:] if question is None else question
    records = b""
    for _ in range(count):
        payload = ipaddress.IPv4Address(ip).packed
        records += name + struct.pack("!HHIH", rtype, 1, 60, len(payload)) + payload
    return header + question + records


class FakeDnsSocket:
    def __init__(self, response, *, short_send=False):
        self.response = response
        self.short_send = short_send
        self.sent = None
        self.destination = None
        self.timeout = None
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.closed = True

    def settimeout(self, value):
        self.timeout = value

    def connect(self, destination):
        self.destination = destination

    def send(self, request):
        self.sent = request
        return len(request) - int(self.short_send)

    def recv(self, maximum):
        assert maximum == 4096
        if isinstance(self.response, Exception):
            raise self.response
        return self.response(self.sent)


def probe(response, *, short_send=False, **kwargs):
    instance = FakeDnsSocket(response, short_send=short_send)
    def make_socket(family, kind):
        assert family == socket.AF_INET
        assert kind == socket.SOCK_DGRAM
        return instance
    result = pihole_dns_matches(manifest(), "example.org", "192.168.1.9",
                                "192.168.1.9", socket_factory=make_socket,
                                **kwargs)
    return result, instance


class TestDirectDns(unittest.TestCase):
    def test_matching_answer_from_configured_server(self):
        result, sock = probe(reply_for)
        self.assertTrue(result)
        self.assertEqual(sock.destination, ("192.168.1.9", 53))
        self.assertEqual(sock.timeout, 2)
        self.assertTrue(sock.closed)
        self.assertIn(b"\x07website\x07example\x03org\x00", sock.sent)

    def test_wrong_ip_fails(self):
        self.assertFalse(probe(lambda r: reply_for(r, ip="192.168.1.10"))[0])

    def test_wrong_transaction_id_fails(self):
        self.assertFalse(probe(lambda r: reply_for(r, wrong_id=True))[0])

    def test_dns_failure_codes_fail(self):
        self.assertFalse(probe(lambda r: reply_for(r, flags=0x8183))[0])

    def test_truncated_dns_flag_fails(self):
        self.assertFalse(probe(lambda r: reply_for(r, flags=0x8380))[0])

    def test_missing_answer_fails(self):
        self.assertFalse(probe(lambda r: reply_for(r, count=0))[0])

    def test_wrong_question_name_fails(self):
        different = b"\x05other\x07example\x03org\x00\x00\x01\x00\x01"
        self.assertFalse(probe(lambda r: reply_for(r, question=different))[0])

    def test_wrong_record_name_fails(self):
        wrong = b"\x05other\x07example\x03org\x00"
        self.assertFalse(probe(lambda r: reply_for(r, name=wrong))[0])

    def test_pointer_loop_fails(self):
        self.assertFalse(probe(lambda r: reply_for(r, name=b"\xc0\x2e"))[0])

    def test_unsupported_record_type_fails(self):
        self.assertFalse(probe(lambda r: reply_for(r, rtype=28))[0])

    def test_conflicting_multiple_a_records_fail(self):
        def mixed(request):
            one = reply_for(request)
            second = b"\xc0\x0c" + struct.pack("!HHIH", 1, 1, 60, 4) + ipaddress.IPv4Address("192.168.1.10").packed
            return one[:6] + struct.pack("!H", 2) + one[8:] + second
        self.assertFalse(probe(mixed)[0])

    def test_incomplete_reply_fails(self):
        self.assertFalse(probe(lambda r: b"\x00\x01")[0])

    def test_short_udp_send_fails(self):
        self.assertFalse(probe(reply_for, short_send=True)[0])

    def test_socket_timeout_fails(self):
        self.assertFalse(probe(socket.timeout("unreachable"))[0])

    def test_invalid_server_address_fails_without_network_call(self):
        calls = []
        def make_socket(*args):
            calls.append(args)
            self.fail("network must not be used")
        self.assertFalse(pihole_dns_matches(
            manifest(), "example.org", "127.0.0.1", "192.168.1.9",
            socket_factory=make_socket))
        self.assertFalse(pihole_dns_matches(
            manifest(), "example.org", "bad-ip", "192.168.1.9",
            socket_factory=make_socket))
        self.assertEqual(calls, [])

    def test_non_web_manifest_fails_without_network_call(self):
        doc = manifest()
        doc["web"] = {"enabled": False}
        self.assertFalse(pihole_dns_matches(
            doc, "example.org", "192.168.1.9", "192.168.1.9",
            socket_factory=lambda *args: self.fail("not called")))

    def test_bad_timeout_fails(self):
        self.assertFalse(probe(reply_for, timeout=-1)[0])

    def test_invalid_manifest_fails(self):
        self.assertFalse(pihole_dns_matches(
            {}, "example.org", "192.168.1.9", "192.168.1.9",
            socket_factory=lambda *args: self.fail("not called")))



class TestSavedAppDnsPreflight(unittest.TestCase):
    def run_preflight(self, core_reply, app_reply, expected):
        responses = [core_reply, app_reply]
        opened = []
        def factory(family, kind):
            self.assertEqual((family, kind), (socket.AF_INET, socket.SOCK_DGRAM))
            connection = FakeDnsSocket(responses[len(opened)])
            opened.append(connection)
            return connection

        result = pihole_dns_ready_for_saved(
            manifest(), "example.org", "192.168.1.9", "192.168.1.9",
            socket_factory=factory)
        self.assertIs(result, expected)
        self.assertTrue(all(item.closed for item in opened))
        self.assertTrue(all(item.destination == ("192.168.1.9", 53)
                            for item in opened))
        return opened

    def test_core_and_new_hostname_can_use_wildcard(self):
        opened = self.run_preflight(reply_for, reply_for, True)
        self.assertEqual(len(opened), 2)
        self.assertIn(b"\x05vault\x07example\x03org\x00", opened[0].sent)
        self.assertIn(b"\x07website\x07example\x03org\x00", opened[1].sent)

    def test_new_hostname_nxdomain_is_allowed_when_core_works(self):
        opened = self.run_preflight(
            reply_for, lambda req: reply_for(req, count=0, flags=0x8183), True)
        self.assertEqual(len(opened), 2)

    def test_new_hostname_noerror_nodata_is_allowed(self):
        self.run_preflight(reply_for, lambda req: reply_for(req, count=0), True)

    def test_new_hostname_conflicting_ip_is_blocked(self):
        self.run_preflight(
            reply_for, lambda req: reply_for(req, ip="192.168.1.55"), False)

    def test_core_unavailable_blocks_before_second_query(self):
        opened = self.run_preflight(
            lambda req: reply_for(req, count=0, flags=0x8183), reply_for, False)
        self.assertEqual(len(opened), 1)

    def test_core_wrong_ip_blocks_before_second_query(self):
        opened = self.run_preflight(
            lambda req: reply_for(req, ip="192.168.1.10"), reply_for, False)
        self.assertEqual(len(opened), 1)

    def test_negative_reply_with_wrong_transaction_is_blocked(self):
        self.run_preflight(
            reply_for,
            lambda req: reply_for(req, count=0, flags=0x8183, wrong_id=True),
            False)

    def test_truncated_negative_reply_is_blocked(self):
        self.run_preflight(
            reply_for, lambda req: reply_for(req, count=0, flags=0x8383),
            False)

    def test_failed_dns_request_is_blocked(self):
        self.run_preflight(reply_for, socket.timeout("offline"), False)

    def test_invalid_manifest_does_not_query_dns(self):
        self.assertFalse(pihole_dns_ready_for_saved(
            {}, "example.org", "192.168.1.9", "192.168.1.9",
            socket_factory=lambda *args: self.fail("no network expected")))

    def test_headless_app_does_not_query_dns(self):
        doc = manifest()
        doc["web"] = {"enabled": False}
        self.assertFalse(pihole_dns_ready_for_saved(
            doc, "example.org", "192.168.1.9", "192.168.1.9",
            socket_factory=lambda *args: self.fail("no network expected")))

    def test_existing_app_check_remains_strict_for_missing_record(self):
        self.assertFalse(pihole_dns_matches(
            manifest(), "example.org", "192.168.1.9", "192.168.1.9",
            socket_factory=lambda *args: FakeDnsSocket(
                lambda req: reply_for(req, count=0, flags=0x8183))))


if __name__ == "__main__":
    unittest.main()
