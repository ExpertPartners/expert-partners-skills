#!/usr/bin/env python3
"""Chrome native messaging adapter for tab metadata, never website contents."""

import base64
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import time

from native_tab_ownership import finish, ledger, read_json


def observer_generation():
    """The native host belongs to its verified Chrome parent, not a process scan."""
    pid = os.getppid()
    command = subprocess.run(
        ["/bin/ps", "-p", str(pid), "-o", "comm="],
        capture_output=True,
        text=True,
        timeout=3,
        check=True,
    ).stdout.strip()
    if command != "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome":
        raise ValueError("native_host_parent_not_chrome")
    started = subprocess.run(
        ["/bin/ps", "-p", str(pid), "-o", "lstart="],
        capture_output=True,
        text=True,
        timeout=3,
        check=True,
    ).stdout.strip()
    if not started:
        raise ValueError("native_host_parent_missing")
    return {"pid": pid, "started": started}


def extension_id():
    manifest = Path(__file__).resolve().parent.parent / "observer/manifest.json"
    public = base64.b64decode(json.loads(manifest.read_text())["key"])
    return "".join(chr(97 + int(c, 16)) for c in hashlib.sha256(public).hexdigest()[:32])


def ingest(config, message, current):
    profile = message.get("profile")
    tabs = message.get("tabs")
    if not isinstance(profile, str) or not re.fullmatch(r"[a-f0-9]{32}", profile):
        raise ValueError("invalid_observer_profile")
    if not isinstance(tabs, list) or len(tabs) > 3000:
        raise ValueError("invalid_observer_tabs")
    clean = {}
    for tab in tabs:
        if (
            not isinstance(tab, dict)
            or type(tab.get("tabId")) is not int
            or type(tab.get("windowId")) is not int
            or tab["tabId"] < 0
            or tab["windowId"] < 0
            or tab.get("urlClass") not in ("blank", "https", "http", "extension", "other")
            or (tab.get("openerTabId") is not None and type(tab["openerTabId"]) is not int)
            or (tab.get("birthWindowId") is not None and type(tab["birthWindowId"]) is not int)
        ):
            raise ValueError("invalid_observer_tab_identity")
        clean[str(tab["tabId"])] = {
            key: tab.get(key)
            for key in ("tabId", "windowId", "openerTabId", "birthWindowId", "urlClass")
        }
        if tab.get("anchor") is not None:
            if not re.fullmatch(
                r"(?:about:blank#|https://example\.com/#)ep-native-[a-f0-9]{32}", tab["anchor"]
            ):
                raise ValueError("invalid_ownership_anchor")
            clean[str(tab["tabId"])]["anchor"] = tab["anchor"]
        if tab.get("aiClient") is not None:
            if (
                not isinstance(tab["aiClient"], str)
                or len(tab["aiClient"]) > 512
                or not re.fullmatch(r"EP .+\[[a-f0-9]{8}\]", tab["aiClient"])
            ):
                raise ValueError("invalid_ai_client")
            clean[str(tab["tabId"])].update(
                aiClient=tab["aiClient"], aiWindow=tab.get("aiWindow") is True
            )
    with ledger(config) as value:
        observers = value.setdefault("observers", {})
        previous = observers.get(profile, {})
        old = previous.get("tabs", {}) if previous.get("generation") == current else {}
        for key, tab in clean.items():
            if tab["openerTabId"] is None and key in old:
                tab["openerTabId"] = old[key].get("openerTabId")
            if tab["birthWindowId"] is None and key in old:
                tab["birthWindowId"] = old[key].get("birthWindowId")
        observers[profile] = {
            "generation": current,
            "seen_at": time.time(),
            "tabs": clean,
            "protocol": 2 if message.get("protocol") == 2 else 1,
        }
        for tab in clean.values():
            anchor = tab.get("anchor")
            pending = value.get("pending_opens", {}).get(anchor)
            if pending and pending["lease_until"] > time.time():
                key = "open-" + anchor.rsplit("-", 1)[-1]
                value["windows"].setdefault(
                    key,
                    {
                        "session_id": pending["session_id"],
                        "purpose": pending["purpose"],
                        "profile": pending["profile"],
                        "window_id": tab["windowId"],
                        "tab_ids": [tab["tabId"]],
                        "generation": current,
                        "state": pending.get("state", "active"),
                        "job_id": None,
                        "lease_until": pending["lease_until"],
                        "owns_window": True,
                    },
                )
    return len(clean)


def read_message(stream):
    header = stream.read(4)
    if not header:
        return None
    if len(header) != 4:
        raise ValueError("truncated_frame")
    size = struct.unpack("<I", header)[0]
    if not 0 < size <= 1_048_576:
        raise ValueError("invalid_frame_size")
    data = stream.read(size)
    if len(data) != size:
        raise ValueError("truncated_frame")
    return json.loads(data)


class ObserverBackend:
    """Request exact closes in this profile; absence is proved by the next census."""

    def __init__(self, config, profile, current):
        self.profile = profile
        self.commands = []
        with ledger(config) as value:
            observers = value.get("observers", {})
            self.supports_close = observers.get(profile, {}).get("protocol") == 2
            self.own_ids = set(observers.get(profile, {}).get("tabs", {}))
            self.rows = [
                dict(tab)
                for observer in observers.values()
                if observer["generation"] == current and time.time() - observer["seen_at"] < 90
                for tab in observer["tabs"].values()
            ]

    def inventory(self):
        return list(self.rows)

    def handles(self, item):
        return self.supports_close and item.get("observer_profile") == self.profile

    def close(self, window, tab, kind):
        if str(tab) in self.own_ids:
            self.commands.append({"windowId": window, "tabId": tab, "urlClass": kind})
        return "close_unverified"


def deferred_open_commands(config, message):
    """Defer a legacy client's new allocation, never an already working job."""
    root = Path(config["state_dir"])
    reservation = read_json(root / "restart-reservation.json")
    if (
        message.get("protocol") != 2
        or not reservation
        or reservation.get("expires_at", 0) <= time.time()
        or not isinstance(reservation.get("allowed_clients"), list)
    ):
        return []
    allowed = set(x for x in reservation["allowed_clients"] if isinstance(x, str))
    commands = []
    for tab in message["tabs"]:
        client = tab.get("aiClient", "")
        if not isinstance(client, str):
            continue
        match = re.fullmatch(r"EP .+\[([a-f0-9]{8})\]", client)
        if not match or client in allowed:
            continue
        rows = [read_json(path) for path in root.glob(match.group(1) + "*.json")]
        matches = [row for row in rows if row and row.get("client_name") == client]
        # A ready job may have beaten the observer event. Preserve it and wait
        # for its normal finish, rather than interrupt actual browser work.
        if len(matches) == 1 and matches[0].get("status") in ("starting", "connecting"):
            commands.append(
                {"windowId": tab["windowId"], "tabId": tab["tabId"], "urlClass": tab["urlClass"]}
            )
    return commands


def reply(value):
    encoded = json.dumps(value).encode()
    sys.stdout.buffer.write(struct.pack("<I", len(encoded)) + encoded)
    sys.stdout.buffer.flush()


def main():
    if sys.argv[1:2] != ["chrome-extension://" + extension_id() + "/"]:
        return 2
    config = json.loads(
        (Path.home() / ".config/expert-partners/browser-jobs/route.json").read_text()
    )
    current = observer_generation()
    last_sweep = 0
    while True:
        try:
            message = read_message(sys.stdin.buffer)
            if message is None:
                return 0
            count = ingest(config, message, current)
            api = ObserverBackend(config, message["profile"], current)
            if time.monotonic() - last_sweep >= 20:
                finish(config, api=api, current=current, scope=api.handles)
                last_sweep = time.monotonic()
            reply(
                {
                    "ok": True,
                    "tabs": count,
                    "close_tabs": deferred_open_commands(config, message) + api.commands,
                }
            )
        except Exception:
            # Native messaging stdout is framed. No exception, event URL or
            # vendor payload is printed into Chrome logs.
            reply({"ok": False, "error": "observer_update_failed"})


if __name__ == "__main__":
    sys.exit(main())
