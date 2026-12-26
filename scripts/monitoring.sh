#!/usr/bin/env bash
source "${1:?}/scripts/common.sh"
need_user
requires core
for slug in uptime-kuma;do
  mlsk start "$slug"
done
