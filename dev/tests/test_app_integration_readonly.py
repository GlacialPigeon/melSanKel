"""NPM inventory and wildcard certificate checks: offline and side-effect free."""
import copy
import datetime as dt
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from app_integration_readonly import (
    npm_hostname_available,
    wildcard_certificate_available,
)


def web_manifest():
    return {
        "schema_version": 1,
        "app": {"name": "Website", "slug": "website"},
        "source": {"type": "compose", "file": "compose.yaml"},
        "web": {"enabled": True, "service": "app", "port": 8080,
                "subdomain": "website"},
    }


def certificate(**changes):
    result = {
        "id": 7, "provider": "letsencrypt",
        "domain_names": ["*.example.org"],
        "expires_on": "2027-01-01T00:00:00Z",
    }
    result.update(changes)
    return result


NOW = dt.datetime(2026, 11, 6, tzinfo=dt.timezone.utc)


class TestNpmInventory(unittest.TestCase):
    def test_empty_inventory_has_no_hostname_collision(self):
        self.assertTrue(npm_hostname_available(web_manifest(), "example.org", []))

    def test_other_hostname_is_not_a_collision(self):
        hosts = [{"domain_names": ["other.example.org"]}]
        self.assertTrue(npm_hostname_available(web_manifest(), "example.org", hosts))

    def test_existing_hostname_is_blocked_case_insensitively(self):
        hosts = [{"domain_names": ["WEBSITE.Example.Org."]}]
        self.assertFalse(npm_hostname_available(web_manifest(), "example.org", hosts))

    def test_wildcard_proxy_host_is_blocked(self):
        hosts = [{"domain_names": ["*.example.org"]}]
        self.assertFalse(npm_hostname_available(web_manifest(), "example.org", hosts))

    def test_missing_or_malformed_inventory_is_blocked(self):
        for hosts in (None, {}, [None], [{}],
                      [{"domain_names": "website.example.org"}],
                      [{"domain_names": [None]}]):
            with self.subTest(hosts=hosts):
                self.assertFalse(npm_hostname_available(web_manifest(), "example.org", hosts))

    def test_non_web_manifest_cannot_claim_npm_is_ready(self):
        manifest = web_manifest()
        manifest["web"] = {"enabled": False}
        self.assertFalse(npm_hostname_available(manifest, "example.org", []))

    def test_input_is_not_modified(self):
        manifest = web_manifest()
        proxies = [{"domain_names": ["other.example.org"]}]
        expected = copy.deepcopy((manifest, proxies))
        npm_hostname_available(manifest, "example.org", proxies)
        self.assertEqual((manifest, proxies), expected)


class TestWildcardCertificate(unittest.TestCase):
    def test_matching_unexpired_certificate(self):
        self.assertTrue(wildcard_certificate_available(
            web_manifest(), "example.org", [certificate()], now=NOW))

    def test_matching_certificate_can_be_later_in_inventory(self):
        self.assertTrue(wildcard_certificate_available(
            web_manifest(), "example.org",
            [certificate(id=4, domain_names=["*.other.org"]), certificate()], now=NOW))

    def test_wrong_domain_or_provider(self):
        for cert in (certificate(domain_names=["*.other.org"]),
                     certificate(provider="custom"),
                     certificate(domain_names=["website.example.org"])):
            with self.subTest(cert=cert):
                self.assertFalse(wildcard_certificate_available(
                    web_manifest(), "example.org", [cert], now=NOW))

    def test_expired_certificate_is_blocked(self):
        self.assertFalse(wildcard_certificate_available(
            web_manifest(), "example.org",
            [certificate(expires_on="2026-10-01T00:00:00Z")], now=NOW))

    def test_malformed_matching_certificates_are_blocked(self):
        for cert in (certificate(id=None), certificate(id=True),
                     certificate(expires_on="invalid"),
                     certificate(expires_on=None),
                     certificate(domain_names=[None])):
            with self.subTest(cert=cert):
                self.assertFalse(wildcard_certificate_available(
                    web_manifest(), "example.org", [cert], now=NOW))

    def test_absent_or_malformed_inventory_is_blocked(self):
        for certs in (None, {}, [None], [{}]):
            with self.subTest(certs=certs):
                self.assertFalse(wildcard_certificate_available(
                    web_manifest(), "example.org", certs, now=NOW))

    def test_naive_clock_is_not_accepted(self):
        self.assertFalse(wildcard_certificate_available(
            web_manifest(), "example.org",
            [certificate()], now=dt.datetime(2026, 11, 6)))

    def test_non_web_manifest_is_not_applicable(self):
        manifest = web_manifest()
        manifest["web"] = {"enabled": False}
        self.assertFalse(wildcard_certificate_available(
            manifest, "example.org", [certificate()], now=NOW))

    def test_inputs_remain_unchanged(self):
        manifest = web_manifest()
        certs = [certificate()]
        before = copy.deepcopy((manifest, certs))
        wildcard_certificate_available(manifest, "example.org", certs, now=NOW)
        self.assertEqual((manifest, certs), before)


if __name__ == "__main__":
    unittest.main()
