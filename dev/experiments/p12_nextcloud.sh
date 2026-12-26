#!/usr/bin/env bash
# P12: the real files of melSanKel for Nextcloud: start, shared folders, the rights of the groups, mail, one major version up, and the way back.
set -Eeuo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
PYTHONPATH="$root/src" python3 -c "
import json, pin_images
for tag in ('34','35'): print('PIN  ', json.dumps(pin_images.resolve('nextcloud/app','nextcloud',tag)))"
