#!/usr/bin/env python3
"""Somebody who never used the provider of the domain gets the way there first; who is ready goes on with one choice."""
import contextlib
import io
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import plugins
import setup_config

provider = next(item for item in plugins.load("providers") if item.ID == "cloudflare")


def shown(choices, module=provider, prepared=None):
    given = iter(choices)
    out = io.StringIO()
    with patch.object(setup_config, "choose_number", side_effect=lambda *a, **k: next(given)), \
         patch.object(setup_config.answers, "lookup", return_value=prepared), contextlib.redirect_stdout(out):
        setup_config._domain_is_ready(module)
    assert next(given, None) is None, "every choice was asked"
    return " ".join(out.getvalue().split())


text = shown(["1"])
assert "shown there as Active?" in text and "Onboard a domain" not in text, text
text = shown(["2", "1"])
for words in ("https://dash.cloudflare.com", "Onboard a domain", "two nameservers", "DNSSEC", "bash install.sh continue", "[1] It is Active, go on"):
    assert words in text, words
assert shown([], prepared="example.com") == "", "prepared answers are not stopped"
assert shown([], module=SimpleNamespace()) == "", "a provider without steps asks nothing"
for item in plugins.load("providers"):
    if hasattr(item, "domain_steps"):
        assert item.DOMAIN_READY.endswith("?") and item.DOMAIN_DONE and all(len(line) <= 80 for line in item.domain_steps()), item.ID
print("DOMAIN READY OK: steps for beginners, one choice for the others, nothing with prepared answers")
