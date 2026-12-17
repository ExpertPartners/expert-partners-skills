#!/bin/bash
# One-command check that a Mac matches the shared recipe.
# Usage: tools/machine/check.sh [m2|m4]
# Exit code 0 means the Mac matches. Nothing is installed or changed.
set -u
export HOMEBREW_NO_AUTO_UPDATE=1
DIR="$(cd "$(dirname "$0")" && pwd)"
ROLE="${1:-}"
FAIL=0

echo "== Homebrew recipe"
if brew bundle check --no-upgrade --verbose --file="$DIR/Brewfile.common"; then
  echo "ok   Brewfile.common"
else
  echo "FIX  run: brew bundle --file=$DIR/Brewfile.common"
  FAIL=1
fi
if [ -n "$ROLE" ] && [ -f "$DIR/Brewfile.$ROLE" ]; then
  if brew bundle check --no-upgrade --verbose --file="$DIR/Brewfile.$ROLE"; then
    echo "ok   Brewfile.$ROLE"
  else
    echo "FIX  run: brew bundle --file=$DIR/Brewfile.$ROLE"
    FAIL=1
  fi
fi

echo "== AI agents and tools"
for c in claude codex gemini droid gh rg jq op git; do
  if command -v "$c" >/dev/null 2>&1; then
    printf "ok   %-7s %s\n" "$c" "$("$c" --version 2>/dev/null | head -1)"
  else
    echo "MISS $c"
    FAIL=1
  fi
done

echo "== Result"
if [ "$FAIL" -eq 0 ]; then echo "PASS this Mac matches the recipe"; else echo "FAIL see FIX and MISS lines above"; fi
exit "$FAIL"
