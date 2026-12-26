#!/usr/bin/env bash
# Step 2: download the pinned images of the core services, so the later steps need no downloads (8, 20.2).
set -Eeuo pipefail
source "${1:?}/scripts/common.sh"
need_root
requires system
check_host
case "$(cfg system.architecture)" in
  aarch64|arm64) platform=linux/arm64 ;;
  x86_64|amd64) platform=linux/amd64 ;;
  *) die 'This architecture is not supported.' ;;
esac
# The list comes from a plain assignment, so a failing Python stops the script here (R7).
images="$(python3 "$ROOT/src/core_images.py" list --platform "$platform" --mode "$(cfg images.mode)")"
[[ -n "$images" ]] || die 'The list of pinned images could not be read, so nothing was downloaded.'
# About 1 GB, with Paperless almost 6 GB more. The heading comes with the first download, because everything may be here already.
listed=0
while IFS=$'\t' read -r service image name; do
  # A verified image is identified by its digest, so a local copy is enough. The latest tag moves, so it is pulled.
  if [[ "$image" == *@sha256:* ]] && docker image inspect "$image" >/dev/null 2>&1; then continue; fi
  if ((!listed)); then listed=1; msg ''; msg '  Downloading services ...'; fi
  MLSK_PHASE=images run_step --done "$name" "Downloading $name (${image%%@*})" docker pull --platform "$platform" "$image" </dev/null
done <<<"$images"
complete images
if ((listed)); then msg ''; fi
