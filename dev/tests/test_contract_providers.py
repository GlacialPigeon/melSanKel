"""Contract for every domain provider in src/providers/: a new provider file is checked by the same rules."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import plugins

PROVIDERS = plugins.load("providers")
TOKEN = "SECRET-TOKEN-VALUE-123"


class ProviderContract(unittest.TestCase):
    def test_at_least_one_provider_exists(self):
        self.assertTrue(PROVIDERS)

    def test_each_provider(self):
        for p in PROVIDERS:
            with self.subTest(provider=p.ID):
                self.assertRegex(p.ID, r"^[a-z0-9]+$")
                self.assertTrue(p.domain_ok(p.DOMAIN_EXAMPLE), "the example must be a valid domain")
                for bad in ("", "no-dots", "UPPER..", "a b.example", "x.invalid-provider.test"):
                    self.assertFalse(p.domain_ok(bad), bad)
                self.assertTrue(all(isinstance(x, str) for x in p.domain_help()))
                self.assertTrue(p.domain_prompt().strip() and p.domain_error().strip())

    def test_token_help_is_one_line_above_the_address(self):
        for p in PROVIDERS:
            with self.subTest(provider=p.ID):
                self.assertRegex(p.token_help(), r"^[A-Z].{10,74}:$")
                self.assertRegex(p.SITE, r"^https://")
                self.assertNotIn(p.SITE, p.token_help())

    def test_a_failure_of_somebody_else_is_not_blamed_on_the_provider(self):
        for p in PROVIDERS:
            with self.subTest(provider=p.ID):
                explain = getattr(p, "failure_reason", None)
                if explain:
                    for text in ("", "too many certificates already issued", "Some challenges have failed."):
                        self.assertEqual(explain(text, p.DOMAIN_EXAMPLE), "")

    def test_token_only_in_credentials_and_redacted_everywhere_else(self):
        for p in PROVIDERS:
            with self.subTest(provider=p.ID):
                meta = p.npm_certificate_meta(TOKEN)
                self.assertIsInstance(meta, dict)
                holders = [k for k, v in meta.items() if TOKEN in str(v)]
                self.assertEqual(holders, ["dns_provider_credentials"], "the token belongs in one place only")
                shown = p.redact(str(meta["dns_provider_credentials"]))
                self.assertNotIn(TOKEN, shown)
                self.assertEqual(p.redact("nothing secret here"), "nothing secret here")


if __name__ == "__main__":
    unittest.main()
