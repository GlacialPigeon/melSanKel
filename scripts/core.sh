#!/usr/bin/env bash
set -Eeuo pipefail
source "${1:?}/scripts/common.sh"
need_root
requires domain-cert
check_host
export COMPOSE_PARALLEL_LIMIT=1
mlsk internal bootstrap-core
complete core
