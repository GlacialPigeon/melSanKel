# Making a release

A release is a git tag `vMAJOR.MINOR.PATCH` on a commit that passed every test, with a section in `CHANGELOG.md` and the version in `src/release.py`.

## Numbers

- **Before 1.0.0**: `0.MINOR.PATCH` are test releases. Nothing is promised to work with an earlier one. `mlsk self-update` refuses an update that changes a stored format, unless the owner adds `--allow-incompatible` (and then a clean install may be needed).
- **From 1.0.0**: semantic versions. MAJOR when something stops working for an existing installation, MINOR for a new function, PATCH for a fix. Every stored format has a number (`src/formats.py`). A change of a number comes with a migration in the same commit (`src/migrations.py`); `dev/tests/test_versions.py` fails otherwise, and `mlsk self-update` refuses a release that would change a format without one.

## Steps

1. Everything for the release is merged and tested: `bash install.sh test` passes, and the device tests of the plan (phase 8) are done.
2. The image pins are the ones that were tested (`bash install.sh pin-images`, then `--write`, per distribution).
3. One commit "Release X.Y.Z" that changes only:
   - `VERSION` in `src/release.py`;
   - `CHANGELOG.md`: the section `## [X.Y.Z] - YYYY-MM-DD` (what changed for the person who owns a lab; the plan phases go in as they are);
   - `dev/tests/released_formats.json`: the format numbers of the release (`python3 -c "import json, formats, release; ..."` or by hand from `mlsk version`).
4. `bash install.sh release-check` says READY (the changelog section has a date and text, the format numbers match, nothing is uncommitted, the tag is free).
5. Tag and push: `git tag -a vX.Y.Z -m "melSanKel X.Y.Z"` and `git push origin vX.Y.Z`. The workflow `release.yml` runs the tests and creates the GitHub release with the changelog section as its notes (`bash install.sh release-notes X.Y.Z` prints the same text). A 0.x release is marked as a pre-release.
6. Installations see the new release within a day (`mlsk watch` tells once) and update with `mlsk self-update`.

## Rules

- A tag is never moved. A mistake is a new patch release.
- `main` is the only lasting branch. Test releases are tagged on it too.
- Notes are written for the owner of a lab, in plain English, without private details.
