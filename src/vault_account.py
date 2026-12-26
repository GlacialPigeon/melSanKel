#!/usr/bin/env python3
"""Step 8: the owner creates the Vaultwarden account, and it is checked before registration is closed.

Without this check a person who confirms too early closes registration for themselves and is stuck at the sign-in.
Only the number of accounts is read, never their data. An invited person has a row without a password: not an account.

    sudo python3 vault_account.py STACKS_DIR DOMAIN     # exit 0: the account exists, 3: paused
"""
from __future__ import annotations

import contextlib
import sqlite3
import sys
from pathlib import Path

import interaction
from terminal_format import blank_line, output, status, web_address


def count(stacks) -> int | None:
    """The number of accounts with a password, or None when the database cannot be read.

    Opened read only, but not as `immutable`: a new account can still be only in the write-ahead log of the running service.
    """
    database = Path(stacks).resolve() / 'vaultwarden/data/db.sqlite3'
    try:
        with contextlib.closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True, timeout=10)) as connection:
            return int(connection.execute('SELECT COUNT(*) FROM users WHERE length(password_hash) > 0').fetchone()[0])
    except (OSError, sqlite3.Error):
        return None


def _choose(first: str) -> None:
    """Return for the first choice, pause for the second."""
    blank_line()
    output(f'  [1] {first}\n  [2] Pause installation\n')
    try:
        value = interaction.choice(('1', '2'))
    except EOFError:
        raise interaction.Paused() from None
    if value == '2':
        raise interaction.Paused()
    blank_line()


def step(stacks, domain: str) -> None:
    found = count(stacks)
    if not found:  # an interrupted installation may have an account already
        output('  Vaultwarden will keep your passwords. Open it and create your account:')
        web_address('https://vault.' + domain)
        output('  Write the master password down. Nobody can recover it.')
        _choose('Done, check it')
        while not (found := count(stacks)):
            if found is None:
                status('', f'The account could not be checked. Can you sign in at https://vault.{domain}?', 'warning')
                _choose('Yes, continue')
                break
            status('', 'There is no Vaultwarden account yet', 'error')
            _choose('Check again')
    status('', 'Your Vaultwarden account is ready', 'success')


if __name__ == '__main__':
    try:
        step(sys.argv[1], sys.argv[2])
    except (interaction.Paused, KeyboardInterrupt):
        interaction.paused()
        sys.exit(3)
