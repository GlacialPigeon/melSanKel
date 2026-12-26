#!/usr/bin/env bash
source "${1:?}/scripts/common.sh"
need_user
requires dns-core
check_host
# Containers resolve public names through Pi-hole (certbot installs the plugin of the domain provider from pypi.org).
python3 "$ROOT/src/dns_upstream.py" check "$ROOT" quiet || exit 1
# The explanation, the token prompt and the waiting message live in one place:
# `mlsk internal domain-cert` (src/cli/proxy.py).
if [[ ! -t 0 ]];then
  warn 'The token of your domain provider can only be entered in an interactive terminal. Open an SSH session and run:'
  command_block_err 'bash install.sh continue'
  exit 3
fi
mlsk internal domain-cert

mark_step domain-cert
