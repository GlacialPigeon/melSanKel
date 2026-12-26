#!/usr/bin/env bash
# Step 5 (manual part): Split DNS in the Tailscale admin console. It is explained in src/split_dns.py and nowhere else (I11, 25.3).
set -Eeuo pipefail
source "${1:?}/scripts/common.sh"
need_user
requires dns-core
check_host
python3 "$ROOT/src/split_dns.py" "$(cfg domain.name)" "$(cfg network.host_ip)"
mark_step split-dns
