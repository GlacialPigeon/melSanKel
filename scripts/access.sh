#!/usr/bin/env bash
# Step 8, `mlsk access` and a restore: sets up every chosen way to reach the services from outside (src/access_ways/).
source "${1:?}/scripts/common.sh"
need_user
check_host
ways="$(cfg access.outside)"
[[ "$ways" != none ]] || exit 0
for way in ${ways//,/ }; do
  bash "$ROOT/scripts/access-$way.sh" "$ROOT" ${2+"$2"}
done
