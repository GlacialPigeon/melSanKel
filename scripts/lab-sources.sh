#!/usr/bin/env bash
# Copies the files the installed `mlsk` needs from the clone's src/ into the _lab folder and keeps the
# sub-folders (providers/, services/, ...) as they are. Used by `generate` and by `refresh-cli`.
# A module or plugin that no longer exists in src/ is removed from the _lab folder too: a plugin is loaded by its file,
# so a stale copy of a removed one (Google Drive, say) would stay alive after every update.
# Only the top of _lab and the folders that src/ has are cleaned. The other folders hold data (app-drafts, staging, ...):
# a .py file there belongs to an application of the user and is never touched.
# Usage: lab_install_sources <clone> <_lab folder> [command prefix, e.g. sudo]
lab_install_sources() {
  local clone="${1:?}" dest="${2:?}" source rel name
  shift 2
  for name in image_audit.json supported_systems.json apt_keys.json ocr_languages.json; do
    [[ -f "$clone/src/$name" ]] || { die "Missing source file: $clone/src/$name"; }
    "$@" install -m 0644 "$clone/src/$name" "$dest/$name"
  done
  while IFS= read -r -d '' source; do
    rel="${source#"$clone"/src/}"
    "$@" install -d -m 0755 "$dest/$(dirname "$rel")"
    "$@" install -m 0644 "$source" "$dest/$rel"
  done < <(find "$clone/src" -name __pycache__ -prune -o -type f -name '*.py' -print0)
  while IFS= read -r -d '' source; do
    rel="${source#"$dest"/}"
    [[ -f "$clone/src/$rel" ]] && continue
    "$@" rm -f -- "$source"
    name="$(basename "$rel" .py)"
    "$@" find "$(dirname "$source")/__pycache__" -maxdepth 1 -name "$name.*.pyc" -delete 2>/dev/null || true
  done < <(
    find "$dest" -maxdepth 1 -type f -name '*.py' -print0
    for name in "$clone"/src/*/; do
      name="$(basename "$name")"
      [[ "$name" != __pycache__ && -d "$dest/$name" ]] || continue
      find "$dest/$name" -name __pycache__ -prune -o -type f -name '*.py' -print0
    done
  )
}
