#!/usr/bin/env bash
# Access from outside with Cloudflare (src/access_ways/cloudflare.py): the container of the tunnel, then the questions and the tunnel.
source "${1:?}/scripts/common.sh"
need_user
# A restored server has the token of its tunnel already, and Cloudflare still knows the names.
[[ "${2:-}" != restore ]] || exit 0
if ! grep -q '"slug": "cloudflared"' "$LAB_DIR/_lab/apps.json"; then  # chosen later with `mlsk access`
  ensure_sudo
  sudo bash "$ROOT/scripts/generate.sh" "$ROOT"
fi
mlsk internal access-way cloudflare
