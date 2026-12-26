# Contributing

Thank you for looking at melSanKel. It is a small project, so a short conversation in an issue before a
large change saves everyone time.

## Before you start

- Read `dev/plugins.md`: a new service, provider, notifier or check is one new `.py` file, not edits in
  several places.
- Do not commit secrets: no `.env` files, tokens, passwords, backups, real domains or addresses.
- melSanKel supports only a clean Debian or Ubuntu system, on AMD64 and ARM64.

## Tests

```bash
python3 -m unittest discover -s dev/tests   # the fast tests, no network
bash install.sh test                    # syntax checks, script tests and the unit tests
ruff check --select F src tests         # unused imports and undefined names
```

Every module has its own test file, and every plugin must pass the contract tests in `dev/tests/`. A fix comes
with a test that failed before it. Some tests need `age` and `rclone` and are listed as skipped without them.

## Code and texts

- One change per commit, with a message that says what changed and why.
- Texts the user sees are English, short, and say what to do next. A command to run is shown in a block.
- A stored file has a format number (`src/formats.py`). Changing one needs a migration in `src/migrations.py`
  from 1.0.0 on; before that, say so in `CHANGELOG.md`.
- Files that belong to the user (Compose files, their data) are never changed by melSanKel.

## Pull requests

- Start from `main`, and describe what you tested and on which device.
- Add a line to the section of the next release in `CHANGELOG.md`.
- The checks of the repository must pass: lint, the offline tests on AMD64 and ARM64.

## Releases

Only the maintainer tags releases. The steps are in `dev/release.md`.
