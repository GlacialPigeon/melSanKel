"""Tests for generic Docker host port checks."""
import socket
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from app_ports import check_ports, docker_bindings
from unittest.mock import patch
from types import SimpleNamespace


def fake_probe(host, port, proto):
    return "available_now"


class TestPorts(unittest.TestCase):
    @patch("app_ports.subprocess.run")
    def test_docker_inventory(self, run):
        run.side_effect = [
            SimpleNamespace(stdout="abc123\n"),
            SimpleNamespace(stdout='{"80/tcp":[{"HostIp":"0.0.0.0","HostPort":"8080"}]}\n'),
        ]
        self.assertEqual(docker_bindings(), [
            {"host": "0.0.0.0", "port": 8080, "protocol": "tcp"},
        ])

    @patch("app_ports.subprocess.run")
    def test_docker_inventory_unavailable_blocks(self, run):
        run.side_effect = OSError("no docker")
        with self.assertRaises(RuntimeError):
            docker_bindings()

    def test_internal_expose_does_not_use_host_ports(self):
        report = check_ports({"services": {"app": {"expose": ["8080"]}}}, probe=fake_probe)
        self.assertTrue(report["available_now"])
        self.assertEqual(report["ports"], [])

    def test_duplicate_published_port_is_rejected(self):
        report = check_ports({"services": {
            "first": {"ports": ["127.0.0.1:8080:80"]},
            "second": {"ports": ["8080:80"]},
        }}, probe=fake_probe)
        self.assertFalse(report["available_now"])
        self.assertTrue(any(x["kind"] == "within_compose" for x in report["conflicts"]))

    def test_tcp_and_udp_are_distinct(self):
        report = check_ports({"services": {
            "a": {"ports": ["8080:80/tcp"]},
            "b": {"ports": ["8080:80/udp"]},
        }}, probe=fake_probe)
        self.assertTrue(report["available_now"])

    def test_existing_docker_port_collision(self):
        report = check_ports({"services": {"app": {"ports": ["8080:80"]}}},
                             probe=fake_probe,
                             docker_ps=[{"host": "127.0.0.1", "port": 8080, "protocol": "tcp"}])
        self.assertFalse(report["available_now"])
        self.assertTrue(any(x["kind"] == "docker" for x in report["conflicts"]))

    def test_socket_in_use(self):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listening:
            listening.bind(("127.0.0.1", 0))
            listening.listen(1)
            port = listening.getsockname()[1]
            report = check_ports({"services": {"app": {
                "ports": [f"127.0.0.1:{port}:80"]}}})
            self.assertFalse(report["available_now"])
            self.assertTrue(any(x["kind"] == "host_socket" for x in report["conflicts"]))

    def test_dynamic_port_requires_review(self):
        report = check_ports({"services": {"app": {"ports": ["80"]}}}, probe=fake_probe)
        self.assertFalse(report["available_now"])
        self.assertTrue(report["warnings"])

    def test_host_network_mode_requires_review(self):
        report = check_ports({"services": {"app": {
            "image": "nginx", "network_mode": "host"}}}, probe=fake_probe)
        self.assertFalse(report["available_now"])
        self.assertTrue(any("host networking" in x for x in report["warnings"]))

    def test_long_syntax(self):
        report = check_ports({"services": {"app": {"ports": [
            {"target": 80, "published": 8080, "host_ip": "127.0.0.1", "protocol": "tcp"}
        ]}}}, probe=fake_probe)
        self.assertTrue(report["available_now"])
        self.assertEqual(report["ports"][0]["port"], 8080)


if __name__ == "__main__":
    unittest.main()
