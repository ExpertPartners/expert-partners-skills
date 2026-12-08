#!/usr/bin/env python3
"""Install the M4 copy prevention on this Mac. Idempotent; safe to rerun.

1. Writes ~/Library/LaunchAgents/com.expertpartners.m4-scratch-janitor.plist, which runs the
   janitor from the synced marketplace clone every 6 hours at background priority, and loads it.
2. Adds tools/hooks/ai-copy-guard.py as a PreToolUse hook for Factory (~/.factory/hooks.json)
   and Codex (~/.codex/hooks.json). Claude Code already runs it through
   pre-tool-use-enforcement.sh from the same marketplace clone.

3. Updates the installed M4 storage watcher from canonical source and installs its
   heavy-job hook for Factory, Codex and Claude Code on that Mac.
"""

import json
import os
import plistlib
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

HOME = Path.home()
SRC = Path(
    os.environ.get("EP_SKILLS_RUNTIME", HOME / ".claude/plugins/marketplaces/expert-partners")
)
JANITOR = SRC / "tools/maintenance/m4-scratch-janitor.py"
GUARD = SRC / "tools/hooks/ai-copy-guard.py"
LABEL = "com.expertpartners.m4-scratch-janitor"
PLIST = HOME / "Library/LaunchAgents" / f"{LABEL}.plist"
GUARD_CMD = f"/usr/bin/python3 {GUARD}"
WATCH_PLIST = HOME / "Library/LaunchAgents/com.expertpartners.m4-storage-watch.plist"
WATCH_SOURCE = SRC / "tools/maintenance/m4-storage-watch.py"
WATCH_LIVE = HOME / "HQ-AI-Workspace-M4/Workbench/scripts/m4-storage-watch.py"
WATCH_CMD = f"/usr/bin/python3 {shlex.quote(str(WATCH_LIVE))} --agent-hook"


def install_launchd():
    logs = HOME / "Library/Logs/m4-scratch-janitor"
    logs.mkdir(parents=True, exist_ok=True)
    plist = {
        "Label": LABEL,
        "ProgramArguments": ["/usr/bin/python3", str(JANITOR)],
        "StartInterval": 21600,
        "RunAtLoad": False,
        "ProcessType": "Background",
        "LowPriorityIO": True,
        "LowPriorityBackgroundIO": True,
        "Nice": 19,
        "EnvironmentVariables": {
            "PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin",
            "HOME": str(HOME),
        },
        "StandardOutPath": str(logs / "stdout.log"),
        "StandardErrorPath": str(logs / "stderr.log"),
    }
    new = plistlib.dumps(plist)
    if PLIST.exists() and PLIST.read_bytes() == new:
        print("launchd job already current")
    else:
        PLIST.write_bytes(new)
        uid = os.getuid()
        subprocess.run(["launchctl", "bootout", f"gui/{uid}/{LABEL}"], capture_output=True)
        subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(PLIST)], check=True)
        print(f"loaded {PLIST}")


def add_hook(path, nested, command=GUARD_CMD):
    if not path.exists():
        print(f"skip {path}: not present")
        return
    original = path.read_bytes()
    data = json.loads(original)
    root = data.setdefault("hooks", {}) if nested else data
    pre = root.setdefault("PreToolUse", [])
    if any(h.get("command") == command for m in pre for h in m.get("hooks", [])):
        print(f"{path}: guard already present")
        return
    pre.insert(
        0, {"matcher": "", "hooks": [{"type": "command", "command": command, "timeout": 10}]}
    )
    fd, temp_name = tempfile.mkstemp(dir=path.parent)
    tmp = Path(temp_name)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(data, stream, indent=2, ensure_ascii=False)
            stream.write("\n")
        tmp.chmod(path.stat().st_mode & 0o777)
        if path.read_bytes() != original:
            sys.exit(f"concurrent hook update in {path}, rerun the installer")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    print(f"{path}: guard added")


def install_storage_watch():
    # The existing watcher identifies the M4. Leave maintenance on other Macs
    # and unrelated LaunchAgents where they are.
    if not WATCH_PLIST.exists():
        return
    with WATCH_PLIST.open("rb") as stream:
        plist = plistlib.load(stream)
    if plist.get("ProgramArguments") != ["/usr/bin/python3", str(WATCH_LIVE)]:
        sys.exit(f"unexpected storage watcher command in {WATCH_PLIST}")
    source = WATCH_SOURCE.read_bytes()
    if not WATCH_LIVE.exists() or WATCH_LIVE.read_bytes() != source:
        stage = WATCH_LIVE.with_suffix(".staged.py")
        stage.write_bytes(source)
        stage.chmod(0o644)
        stage.replace(WATCH_LIVE)
    add_hook(HOME / ".factory/hooks.json", nested=False, command=WATCH_CMD)
    add_hook(HOME / ".codex/hooks.json", nested=True, command=WATCH_CMD)
    add_hook(HOME / ".claude/settings.json", nested=True, command=WATCH_CMD)


def main():
    for p in (JANITOR, GUARD):
        if not p.exists():
            sys.exit(f"missing {p}; run plugin sync first")
    install_launchd()
    add_hook(HOME / ".factory/hooks.json", nested=False)
    add_hook(HOME / ".codex/hooks.json", nested=True)
    install_storage_watch()


if __name__ == "__main__":
    main()
