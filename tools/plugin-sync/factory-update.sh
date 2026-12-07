#!/usr/bin/env bash
# factory-update.sh -- update Expert Partners plugins in Factory (droid) on this Mac
# without breaking running sessions.
#
# A running Factory session resolves each plugin hook to its absolute install folder,
# for example ~/.factory/plugins/cache/<marketplace>-<id>/<plugin>-<id>/<release>/hooks/x.py,
# when the session starts. `droid plugin update` installs the new release in a new
# folder and removes the old one, so every running session's hooks then fail with
# "No such file or directory" until it restarts. After updating, this script points
# each removed release folder at the plugin's current release, so those sessions keep
# running and pick up the current hooks. It never edits plugin content.
#
#   factory-update.sh [plugin ...]   default plugin: operating-doctrine
# DROID_BIN overrides the droid binary. FACTORY_PLUGIN_CACHE overrides the cache root.

set -uo pipefail

MARKETPLACE="expert-partners-skills"
CACHE="${FACTORY_PLUGIN_CACHE:-$HOME/.factory/plugins/cache}"
DROID="${DROID_BIN:-$(command -v droid 2>/dev/null || echo "$HOME/.local/bin/droid")}"
PLUGINS=("$@")
[[ ${#PLUGINS[@]} -eq 0 ]] && PLUGINS=(operating-doctrine)

releases() {
  # Every release folder or alias currently present for one plugin, one per line.
  local p="$1" d
  for d in "$CACHE"/"$MARKETPLACE"-*/"$p"-*/*; do
    [[ -e "$d" || -L "$d" ]] && printf '%s\n' "$d"
  done
}

current_release() {
  # The newest real release folder (not an alias) for one plugin.
  local p="$1" d best="" best_t=0 t
  for d in "$CACHE"/"$MARKETPLACE"-*/"$p"-*/*; do
    [[ -d "$d" && ! -L "$d" ]] || continue
    # BSD stat (macOS) first; GNU stat -f prints filesystem status, so check the result.
    t="$(stat -f %m "$d" 2>/dev/null)"
    [[ "$t" =~ ^[0-9]+$ ]] || t="$(stat -c %Y "$d" 2>/dev/null)"
    [[ "$t" =~ ^[0-9]+$ ]] || continue
    (( t > best_t )) && { best="$d"; best_t="$t"; }
  done
  printf '%s' "$best"
}

[[ -x "$DROID" ]] || { echo "factory-update: droid not found ($DROID)" >&2; exit 1; }

declare -a before=()
for p in "${PLUGINS[@]}"; do
  while IFS= read -r d; do before+=("$p|$d"); done < <(releases "$p")
done

"$DROID" plugin marketplace update "$MARKETPLACE" || { echo "factory-update: marketplace update failed" >&2; exit 1; }
status=0
for p in "${PLUGINS[@]}"; do
  "$DROID" plugin update "$p@$MARKETPLACE" --scope user || { echo "factory-update: $p update failed" >&2; status=1; }
done

for entry in "${before[@]}"; do
  p="${entry%%|*}" d="${entry#*|}"
  [[ -e "$d" || -L "$d" ]] && continue
  cur="$(current_release "$p")"
  if [[ -z "$cur" || "$(dirname "$cur")" != "$(dirname "$d")" ]]; then
    echo "factory-update: $p release $(basename "$d") was removed and no current release shares its folder" >&2
    status=1
    continue
  fi
  ln -s "$(basename "$cur")" "$d" && echo "factory-update: kept $(basename "$d") running sessions on $(basename "$cur")"
done

for p in "${PLUGINS[@]}"; do
  cur="$(current_release "$p")"
  echo "factory-update: $p current release $(basename "${cur:-none}")"
done
exit "$status"
