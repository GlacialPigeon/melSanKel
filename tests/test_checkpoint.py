#!/usr/bin/env python3
"""Confirm no old private-CA instructions or old proxy domain remain in runnable sources."""
from pathlib import Path
r=Path(__file__).resolve().parents[1]
for file in [r/'install.sh',*(r/'scripts').glob('*.sh'),*(r/'src').glob('*.py')]:
    s=file.read_text()
    assert 'https://vault.home.arpa' not in s,file
    assert 'https://ntfy.home.arpa' not in s,file
    assert 'ca-serve' not in s,file
    assert 'rootCA.crt' not in s,file
    assert 'home.arpa.crt' not in s,file
for item in ('dns-core','domain-cert','core'):
    assert f'has_completed {item}' in (r/'scripts/continue.sh').read_text() or f'phase {item} ' in (r/'scripts/continue.sh').read_text()
    assert (r/f'scripts/{item}.sh').exists()
from _sources import catalogue_text
assert 'FTLCONF_misc_dnsmasq_lines' in catalogue_text()
assert 'catalogue.DOMAIN' in (r/'src/vault_sync.py').read_text()
print('CHECKPOINT TEST OK: domains, stages, no private CA, clean-install workflow')
