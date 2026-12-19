"""Bind an existing Chrome data root to its owning user and live main process."""

import json
import os
from pathlib import Path
import pwd
import re
import socket
import subprocess
import time


class SelectionError(ValueError):
    pass


def selection(config=None):
    if os.getuid() != os.geteuid():
        raise SelectionError("browser_user_session_mismatch")
    account = pwd.getpwuid(os.getuid())
    expected = {
        "uid": os.getuid(),
        "user": account.pw_name,
        "session": "gui/" + str(os.getuid()),
        "chrome_data": str(Path(account.pw_dir) / "Library/Application Support/Google/Chrome"),
        "executable": "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    }
    configured = (config or {}).get("browser_selection")
    if configured is not None:
        if not isinstance(configured, dict) or set(configured) != set(expected):
            raise SelectionError("browser_selection_invalid")
        if any(configured[k] != expected[k] for k in ("uid", "user", "session")):
            raise SelectionError("browser_user_session_mismatch")
        expected = dict(configured)
    for key in ("chrome_data", "executable"):
        path = Path(expected[key])
        if not path.is_absolute() or path.is_symlink() or str(path.resolve()) != str(path):
            raise SelectionError("browser_selection_path_invalid")
    root = Path(expected["chrome_data"])
    if not root.is_dir() or root.stat().st_uid != expected["uid"]:
        raise SelectionError("browser_data_owner_mismatch")
    return expected


def lock_pid(selected):
    lock = Path(selected["chrome_data"]) / "SingletonLock"
    try:
        if lock.lstat().st_uid != selected["uid"]:
            raise SelectionError("browser_lock_owner_mismatch")
        host, pid = os.readlink(lock).rsplit("-", 1)
    except (OSError, ValueError):
        raise SelectionError("browser_instance_lock_unavailable") from None
    if host != socket.gethostname() or not pid.isdigit() or int(pid) <= 0:
        raise SelectionError("browser_instance_lock_invalid")
    return int(pid)


def process(pid, selected):
    result = subprocess.run(
        ["/bin/ps", "-p", str(pid), "-o", "uid=,sess=,lstart=,comm="],
        capture_output=True,
        text=True,
        timeout=3,
        check=False,
    )
    fields = re.fullmatch(
        r"\s*(\d+)\s+(\S+)\s+([A-Za-z]{3} [A-Za-z]{3} [ \d]\d \d\d:\d\d:\d\d \d{4})\s+(.+?)\s*",
        result.stdout,
    )
    if result.returncode or fields is None:
        raise SelectionError("browser_instance_missing")
    uid, session, stamp, executable = fields.groups()
    if uid != str(selected["uid"]) or executable != selected["executable"]:
        raise SelectionError("browser_instance_identity_mismatch")
    return {**selected, "pid": pid, "started": stamp, "process_session": session}


def require_unique_main(selected, pid):
    # A peer window handoff briefly starts the same executable. Allow it to
    # settle, but never choose another PID or inspect process arguments.
    for attempt in range(30):
        census = subprocess.run(
            ["/bin/ps", "-ww", "-U", str(selected["uid"]), "-o", "pid=,comm="],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if census.returncode:
            raise SelectionError("chrome_generation_unavailable")
        mains = []
        for row in census.stdout.splitlines():
            fields = row.split(None, 1)
            if len(fields) == 2 and fields[1] == selected["executable"]:
                mains.append(fields[0])
        if mains == [str(pid)]:
            return
        if str(pid) not in mains or attempt == 29:
            raise SelectionError("chrome_generation_ambiguous")
        time.sleep(0.1)


def snapshot(config=None):
    selected = selection(config)
    pid = lock_pid(selected)
    first = process(pid, selected)
    require_unique_main(selected, pid)
    # A restart or replaced singleton between reads must never rebind an old handle.
    if lock_pid(selected) != pid or process(pid, selected) != first:
        raise SelectionError("browser_instance_changed")
    return first


def generation(config=None):
    value = snapshot(config)
    return {key: value[key] for key in ("pid", "started")}


def launch_environment(config, identity):
    return {
        "EP_BROWSER_SELECTION": json.dumps(selection(config), sort_keys=True),
        "EP_BROWSER_INSTANCE": json.dumps(identity, sort_keys=True),
        "EP_BROWSER_PROFILE": config["profile"],
        "EP_BROWSER_EXECUTABLE": identity["executable"],
    }
