"""Read-only live NPM integration adapter tests using an in-memory fake."""
import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from app_integration_npm import read_npm_inventory, check_npm_and_tls


def manifest():
    return {
        "schema_version": 1,
        "app": {"name": "Website", "slug": "website"},
        "source": {"type": "compose", "file": "compose.yaml"},
        "web": {"enabled": True, "service": "app", "port": 8080,
                "subdomain": "website"},
    }


class FakeNpm:
    def __init__(self, *, collision=False, expired=False, missing=False):
        self.login = {"identity": "operator@example.org", "secret": "top-secret"}
        self.token = ""
        self.calls = []
        self.collision = collision
        self.expired = expired
        self.missing = missing

    def request(self, path, data=None, *, timeout=40):
        self.calls.append((path, data, timeout, bool(self.token)))
        if path == "/tokens":
            if self.missing:
                return {"unexpected": "no token"}
            return {"token": "temporary-token"}
        if not self.token:
            raise AssertionError("authenticated GET required")
        if path == "/nginx/proxy-hosts":
            return [{"domain_names": ["website.example.org"]}] if self.collision else []
        if path == "/nginx/certificates":
            return [{
                "id": 7, "provider": "letsencrypt",
                "domain_names": ["*.example.org"],
                "expires_on": ("2020-01-01T00:00:00Z" if self.expired
                               else "2027-01-01T00:00:00Z"),
            }]
        raise AssertionError("unexpected NPM endpoint " + path)


NOW = dt.datetime(2026, 11, 6, tzinfo=dt.timezone.utc)


class TestNpmAdapter(unittest.TestCase):
    def test_reads_only_login_and_two_inventory_endpoints(self):
        fake = FakeNpm()
        result = read_npm_inventory(lambda: fake)
        self.assertIsInstance(result, tuple)
        self.assertEqual(len(result), 2)
        self.assertEqual([row[0] for row in fake.calls],
                         ["/tokens", "/nginx/proxy-hosts", "/nginx/certificates"])
        self.assertEqual(fake.calls[0][1], fake.login)
        self.assertTrue(all(row[1] is None for row in fake.calls[1:]))
        self.assertTrue(all(row[2] == 8 for row in fake.calls))
        self.assertEqual(fake.token, "")
        self.assertNotIn("temporary-token", str(result))
        self.assertNotIn("top-secret", str(result))

    def test_valid_npm_and_cert(self):
        fake = FakeNpm()
        self.assertEqual(check_npm_and_tls(manifest(), "example.org",
                         client_factory=lambda: fake, now=NOW),
                         {"npm": True, "https": True})
        self.assertEqual(fake.token, "")

    def test_hostname_conflict_blocks_only_npm_check(self):
        fake = FakeNpm(collision=True)
        self.assertEqual(check_npm_and_tls(manifest(), "example.org",
                         client_factory=lambda: fake, now=NOW),
                         {"npm": False, "https": True})

    def test_expired_certificate_blocks_https(self):
        fake = FakeNpm(expired=True)
        self.assertEqual(check_npm_and_tls(manifest(), "example.org",
                         client_factory=lambda: fake, now=NOW),
                         {"npm": True, "https": False})

    def test_missing_token_blocks_without_inventory_requests(self):
        fake = FakeNpm(missing=True)
        self.assertIsNone(read_npm_inventory(lambda: fake))
        self.assertEqual([row[0] for row in fake.calls], ["/tokens"])
        self.assertEqual(fake.token, "")

    def test_missing_credentials_block_before_authentication(self):
        fake = FakeNpm()
        fake.login = {"identity": "operator@example.org", "secret": ""}
        self.assertIsNone(read_npm_inventory(lambda: fake))
        self.assertEqual(fake.calls, [])

    def test_failure_never_leaks_credentials(self):
        fake = FakeNpm()
        def error(*args, **kwargs):
            raise RuntimeError("secret-token-and-password")
        fake.request = error
        result = check_npm_and_tls(manifest(), "example.org",
                                   client_factory=lambda: fake, now=NOW)
        self.assertEqual(result, {"npm": False, "https": False})
        self.assertNotIn("secret-token-and-password", str(result))
        self.assertEqual(fake.token, "")

    def test_malformed_inventory_fails_closed(self):
        fake = FakeNpm()
        old = fake.request
        def broken(path, data=None, *, timeout=40):
            if path == "/nginx/certificates":
                return {"not": "a list"}
            return old(path, data, timeout=timeout)
        fake.request = broken
        self.assertEqual(check_npm_and_tls(manifest(), "example.org",
                         client_factory=lambda: fake, now=NOW),
                         {"npm": False, "https": False})

    def test_invalid_manifest_fails_closed(self):
        fake = FakeNpm()
        self.assertEqual(check_npm_and_tls({}, "example.org",
                         client_factory=lambda: fake, now=NOW),
                         {"npm": False, "https": False})
        self.assertEqual(fake.token, "")

    def test_never_calls_interactive_authenticate(self):
        fake = FakeNpm()
        fake.authenticate = lambda: self.fail("interactive authentication is forbidden")
        self.assertIsNotNone(read_npm_inventory(lambda: fake))

    def test_missing_client_fails_closed(self):
        def crashed():
            raise OSError("NPM unavailable")
        self.assertEqual(check_npm_and_tls(manifest(), "example.org",
                         client_factory=crashed, now=NOW),
                         {"npm": False, "https": False})


if __name__ == "__main__":
    unittest.main()
