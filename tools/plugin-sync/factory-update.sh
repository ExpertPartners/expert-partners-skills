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

sync_private_launcher() {
  python3 - "$1/skills/browser-automation/scripts/codex-private-browser.py" "$HOME" <<'PY'
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

source = Path(sys.argv[1])
home = Path(sys.argv[2])
entry = home / ".local/bin/codex-private-browser"
if not entry.exists() and not entry.is_symlink():
    sys.exit(0)
if entry.is_symlink() or not entry.is_file() or entry.stat().st_uid != os.getuid():
    sys.exit("factory-update: private launcher must be a user-owned regular file")
if source.is_symlink() or not source.is_file():
    sys.exit("factory-update: packaged private launcher missing or invalid")
before = entry.stat()
previous = entry.read_bytes()
data = source.read_bytes()
sha = hashlib.sha256(data).hexdigest()
if previous == data:
    print("factory-update: private launcher current " + sha)
    sys.exit(0)
backups = home / "maintenance/browser-shortcut-backups"
if backups.is_symlink():
    sys.exit("factory-update: private launcher backup directory invalid")
backups.mkdir(parents=True, exist_ok=True, mode=0o700)
backup = backups / hashlib.sha256(previous).hexdigest()
if backup.is_symlink() or (backup.exists() and not backup.is_file()):
    sys.exit("factory-update: private launcher backup verification failed")
permissions = (before.st_mode, before.st_uid, before.st_gid)
# Recopy every time so a backup left by an interrupted run carries the entry's
# current metadata; the content-addressed name keeps the same bytes.
fd, staged = tempfile.mkstemp(prefix=".backup-", dir=backups)
os.close(fd)
try:
    # macOS copy2 does not preserve ACLs or provenance metadata.
    subprocess.run(["/bin/cp", "-p", str(entry), staged], check=True)
    saved = os.stat(staged)
    if Path(staged).read_bytes() != previous:
        sys.exit("factory-update: private launcher backup verification failed")
    if (saved.st_mode, saved.st_uid, saved.st_gid) != permissions:
        sys.exit("factory-update: private launcher backup permissions differ")
    os.replace(staged, backup)
finally:
    if os.path.exists(staged):
        os.unlink(staged)
fd, temporary = tempfile.mkstemp(prefix=".private-launcher-", dir=entry.parent)
os.close(fd)
try:
    subprocess.run(["/bin/cp", "-p", str(entry), temporary], check=True)
    # A read-only launcher still gets its new bytes; its mode returns before replace.
    os.chmod(temporary, 0o600)
    with open(temporary, "wb") as output:
        output.write(data)
        output.flush()
        os.fsync(output.fileno())
    os.chmod(temporary, before.st_mode & 0o7777)
    copied = os.stat(temporary)
    if (copied.st_mode, copied.st_uid, copied.st_gid) != permissions:
        sys.exit("factory-update: private launcher permissions differ")
    current = entry.stat()
    if (current.st_ino, current.st_mtime_ns, current.st_size) != (
        before.st_ino, before.st_mtime_ns, before.st_size
    ) or entry.read_bytes() != previous:
        sys.exit("factory-update: private launcher changed during update")
    os.replace(temporary, entry)
finally:
    if os.path.exists(temporary):
        os.unlink(temporary)
print("factory-update: private launcher " + json.dumps({
    "entry": str(entry), "source": str(source), "sha256": sha, "backup": str(backup)
}))
PY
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
  if [[ "$p" == operating-doctrine && "$status" == 0 ]]; then
    sync_private_launcher "$cur" || status=1
  fi
done
if [[ "$status" == 0 ]]; then
  here="$(python3 -c 'from pathlib import Path; import sys; print(Path(sys.argv[1]).resolve().parent)' "${BASH_SOURCE[0]}")"
  if [[ -f "$here/compatibility-source.py" ]]; then
    repo="$(cd "$here/../.." && pwd)"
    python3 "$here/compatibility-source.py" "$repo" "$(git -C "$repo" rev-parse HEAD)" ||
      echo "factory-update: ATTENTION compatibility skill source reconciliation; native update completed" >&2
  else
    echo "factory-update: compatibility helper unavailable outside its checkout; native update completed" >&2
  fi
fi
exit "$status"
