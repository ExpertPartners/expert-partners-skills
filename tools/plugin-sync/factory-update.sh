#!/usr/bin/env bash
# factory-update.sh -- update Expert Partners plugins in Factory (droid) on this Mac
# without breaking running sessions.
#
# A running Factory session resolves each plugin hook to its absolute install folder,
# for example ~/.factory/plugins/cache/<marketplace>-<id>/<plugin>-<id>/<release>/hooks/x.py,
# when the session starts. `droid plugin update` installs the new release in a new
# folder and removes the old one, so every running session's hooks then fail with
# "No such file or directory" until it restarts. While the update runs and again after
# it, this script points each removed release folder at the plugin's current release,
# so those sessions keep running and pick up the current hooks. It never edits plugin content.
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

declare -a made=()

heal() {
  # Point every release path that existed before the update, and is now gone or a
  # dangling alias, at the plugin's current release. In the final pass ($1 = report),
  # also re-point aliases this run made mid-update, since droid may have finished in a
  # different folder than the newest one seen while it ran, and report any removed path
  # that has no current release in its folder.
  local entry p d cur rc=0 m ours
  (( ${#before[@]} )) || return 0
  for entry in "${before[@]}"; do
    p="${entry%%|*}" d="${entry#*|}"
    if [[ -L "$d" ]]; then
      if [[ -e "$d" ]]; then
        [[ "${1:-}" == report ]] || continue
        ours=0
        for m in ${made[@]+"${made[@]}"}; do [[ "$m" == "$d" ]] && { ours=1; break; }; done
        (( ours )) || continue
      fi
    elif [[ -e "$d" ]]; then
      continue
    fi
    cur="$(current_release "$p")"
    if [[ -z "$cur" || "$cur" == "$d" || "$(dirname "$cur")" != "$(dirname "$d")" ]]; then
      [[ "${1:-}" == report ]] && echo "factory-update: $p release $(basename "$d") was removed and no current release shares its folder" >&2
      rc=1
      continue
    fi
    [[ -L "$d" && "$(readlink "$d")" == "$(basename "$cur")" ]] && continue
    if ln -sfn "$(basename "$cur")" "$d" 2>/dev/null; then
      made+=("$d")
      echo "factory-update: kept $(basename "$d") running sessions on $(basename "$cur")"
    fi
  done
  return "$rc"
}
"$DROID" plugin marketplace update "$MARKETPLACE" || { echo "factory-update: marketplace update failed" >&2; exit 1; }

# `droid plugin update` removes the old release folder before it exits, and running
# sessions fail their hooks for as long as that path is missing. Heal while the update
# runs instead of only after it, so the gap is one poll interval rather than the rest
# of the update.
(
  rc=0
  for p in "${PLUGINS[@]}"; do
    "$DROID" plugin update "$p@$MARKETPLACE" --scope user || { echo "factory-update: $p update failed" >&2; rc=1; }
  done
  exit "$rc"
) &
updater=$!
# Without job control the background updater ignores SIGINT, and killing it mid-update
# could leave the plugin half-installed. On interrupt, keep healing until it finishes.
trap 'echo "factory-update: interrupt received, finishing the update so running sessions keep their hooks" >&2; interrupted=1' INT TERM
interrupted=0
while kill -0 "$updater" 2>/dev/null; do
  heal 2>/dev/null || true
  sleep "${FACTORY_UPDATE_POLL:-0.05}"
done
wait "$updater"; status=$?
trap - INT TERM
(( interrupted )) && status=130
heal report || status=1
for p in "${PLUGINS[@]}"; do
  cur="$(current_release "$p")"
  echo "factory-update: $p current release $(basename "${cur:-none}")"
done
exit "$status"
