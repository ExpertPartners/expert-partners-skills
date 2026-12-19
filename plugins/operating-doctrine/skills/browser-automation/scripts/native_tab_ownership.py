"""Profile-independent Chrome tab ownership, without a Playwright connection.

Native opens enroll automatically; existing job receipts supply historical window
anchors. Only proved AI windows and exact AI tab ids are eligible for closure.
The Chrome profile, cookies, permissions and keychain are never modified here.
"""

from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
import uuid

from aqua_cleanup import AquaCleanup


def session(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,160}", value):
        raise ValueError("native_tab_session_required")
    return value


def generation(config=None):
    from browser_jobs import chrome_generation, chrome_is_running

    return chrome_generation(config) if chrome_is_running() else {"pid": None, "started": None}


def backend(config):
    relay = config["relay_v2"]
    return AquaCleanup(
        relay["helper"], relay["helper_sha256"], Path(config["state_dir"]), config=config
    )


@contextmanager
def ledger(config):
    root = Path(config["state_dir"]).expanduser()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(root / "native-tabs.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        path = root / "native-tabs.json"
        value = json.loads(path.read_text()) if path.exists() else {"version": 1, "windows": {}}
        if value.get("version") != 1 or not isinstance(value.get("windows"), dict):
            raise ValueError("native_tab_ledger_invalid")
        yield value
        handle, name = tempfile.mkstemp(prefix=".native-tabs-", dir=root)
        try:
            os.fchmod(handle, 0o600)
            with os.fdopen(handle, "w") as stream:
                json.dump(value, stream)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, path)
        finally:
            Path(name).unlink(missing_ok=True)
    finally:
        os.close(fd)


def read_json(path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def import_receipts(config, value, rows, current):
    """Adopt exact live allocation anchors, never a global newest-tab pointer."""
    root = Path(config["state_dir"])
    live = {row["tabId"]: row for row in rows}
    receipts = []
    clients = {}
    for path in root.glob("*.json"):
        if not re.fullmatch(r"[0-9a-f]{32}", path.stem):
            continue
        receipt = read_json(path)
        if not receipt:
            continue
        owner = read_json(root / "owners" / path.name)
        if receipt.get("client_name"):
            clients.setdefault(receipt["client_name"], []).append((receipt, owner))
        if receipt.get("generation") != current:
            continue
        if not owner or not owner.get("session_id"):
            # An exact allocation id still proves an AI-created window. Preserve
            # a ready allocation with no known session; a failed one can close.
            if receipt.get("status") not in ("failed", "finished"):
                continue
            owner = {"session_id": "allocation-" + path.stem}
        metadata = receipt.get("metadata") or {}
        initial = receipt.get("initial_connector") or {}
        ids = set(metadata.get("tabIds") or [])
        if type(initial.get("connectorId")) is int:
            ids.add(initial["connectorId"])
        anchor = initial.get("windowId") or metadata.get("windowId")
        receipts.append((receipt, owner, ids, anchor))
    for receipt, owner, ids, anchor in receipts:
        initial = receipt.get("initial_connector") or {}
        if type(anchor) is not int:
            continue
        # Require a surviving exact allocation tab in its original AI window.
        anchored = type(initial.get("windowId")) is int and any(
            row["windowId"] == anchor for row in rows
        )
        key = "job-" + receipt["job_id"]
        old = value["windows"].get(key)
        if not anchored and not old and not ids.intersection(live):
            continue
        foreign = (
            set().union(
                *(
                    other_ids
                    for other, _, other_ids, _ in receipts
                    if other["job_id"] != receipt["job_id"]
                )
            )
            if len(receipts) > 1
            else set()
        )
        shared = any(row["windowId"] == anchor and row["tabId"] in foreign for row in rows)
        claimed = (
            {row["tabId"] for row in rows if row["windowId"] == anchor} - foreign
            if anchored and not shared
            else set()
        )
        claimed.update(i for i in ids if i in live and i not in foreign)
        if old:
            claimed.update(old["tab_ids"])
        state = "terminal" if receipt.get("status") in ("failed", "finished") else "active"
        if old and old["state"] in ("terminal", "closed"):
            state = old["state"]
        value["windows"][key] = {
            "session_id": session(owner["session_id"]),
            "window_id": anchor,
            "tab_ids": sorted(claimed),
            "generation": current,
            "state": state,
            "job_id": receipt["job_id"],
            "purpose": receipt.get("label", "browser task")[:160],
            "profile": old.get("profile") if old else None,
            "observer_profile": old.get("observer_profile") if old else None,
            "owns_window": anchored and not shared,
            "lease_until": max(
                old.get("lease_until", 0) if old else 0, receipt.get("updated", 0) + 300
            ),
        }
    # A failed allocation can precede the server's ID checkpoint. The observer
    # can still prove its exact connector by the non-secret client name in the
    # live extension URL. Tokens and other query parameters never leave Chrome.
    for observer in value.get("observers", {}).values():
        if observer["generation"] != current:
            continue
        for tab in observer["tabs"].values():
            matches = clients.get(tab.get("aiClient"), [])
            if len(matches) != 1 or tab["tabId"] not in live:
                continue
            receipt, owner = matches[0]
            key = "job-" + receipt["job_id"]
            old = value["windows"].get(key)
            ids = set(old["tab_ids"]) if old and old["generation"] == current else set()
            ids.add(tab["tabId"])
            foreign = {
                identity
                for name, item in value["windows"].items()
                if name != key and item["generation"] == current
                for identity in item["tab_ids"]
            }
            owns_window = tab.get("aiWindow") is True and not any(
                row["windowId"] == tab["windowId"] and row["tabId"] in foreign for row in rows
            )
            if owns_window:
                ids.update(row["tabId"] for row in rows if row["windowId"] == tab["windowId"])
            terminal = (
                receipt.get("status") in ("failed", "finished")
                or receipt.get("generation") != current
            )
            value["windows"][key] = {
                "session_id": (owner or {}).get("session_id") or "allocation-" + receipt["job_id"],
                "window_id": tab["windowId"],
                "tab_ids": sorted(ids - foreign),
                "generation": current,
                "state": "terminal" if terminal else (old or {}).get("state", "active"),
                "job_id": receipt["job_id"],
                "purpose": receipt.get("label", "browser task")[:160],
                "profile": observer.get("profile"),
                "observer_profile": old.get("observer_profile") if old else None,
                "owns_window": owns_window,
                "lease_until": max(
                    (old or {}).get("lease_until", 0), receipt.get("updated", 0) + 300
                ),
            }


def observe(config, api=None, current=None, owner=None):
    if not config.get("relay_v2"):
        return []
    api = api or backend(config)
    current = current or generation(config)
    if current.get("pid") is None:
        return []
    rows = api.inventory()
    with ledger(config) as value:
        import_receipts(config, value, rows, current)
        all_claims = {
            tab
            for item in value["windows"].values()
            if item["generation"] == current
            for tab in item["tab_ids"]
        }
        for item in value["windows"].values():
            if item["generation"] != current or item["state"] == "closed":
                continue
            # Descendant tabs and OAuth popups in an AI-created window inherit
            # ownership. Tabs already claimed by a peer stay with that peer.
            inherited = (
                {
                    row["tabId"]
                    for row in rows
                    if row["windowId"] == item["window_id"] and row["tabId"] not in all_claims
                }
                if item.get("owns_window")
                else set()
            )
            item["tab_ids"] = sorted(set(item["tab_ids"]) | inherited)
            all_claims.update(inherited)
            if owner == item["session_id"] and item["state"] == "active":
                item["lease_until"] = time.time() + 300
        # The background observer supplies real opener relationships, including
        # popups in another window and tabs later moved out of their first one.
        claimed_by = {
            tab: key
            for key, item in value["windows"].items()
            if item["generation"] == current
            for tab in item["tab_ids"]
        }
        live = {row["tabId"]: row for row in rows}
        graph = [
            tab
            for observer in value.get("observers", {}).values()
            if observer["generation"] == current
            for tab in observer["tabs"].values()
        ]
        for _ in range(len(graph) + 1):
            changed = False
            for tab in graph:
                child, parent = tab["tabId"], tab.get("openerTabId")
                origin = [
                    key
                    for key, item in value["windows"].items()
                    if item["generation"] == current
                    and item.get("owns_window")
                    and item["window_id"] == tab.get("birthWindowId")
                ]
                if (
                    child in claimed_by
                    or (parent not in claimed_by and len(origin) != 1)
                    or child not in live
                    or live[child]["windowId"] != tab["windowId"]
                ):
                    continue
                key = claimed_by[parent] if parent in claimed_by else origin[0]
                item = value["windows"][key]
                item["tab_ids"].append(child)
                if item["state"] == "closed":
                    item["state"] = "terminal"
                claimed_by[child] = key
                changed = True
            if not changed:
                break
        for item in value["windows"].values():
            if item["generation"] != current:
                continue
            profiles = [
                profile
                for profile, observer in value.get("observers", {}).items()
                if observer["generation"] == current
                and set(item["tab_ids"]).intersection(int(tab) for tab in observer["tabs"])
            ]
            if len(profiles) == 1:
                item["observer_profile"] = profiles[0]
    return rows


def enroll(
    config, owner, purpose, profile, window, tabs, current=None, owns_window=False, allocation=None
):
    owner = session(owner)
    if not isinstance(purpose, str) or not purpose.strip():
        raise ValueError("native_tab_purpose_required")
    if type(window) is not int or not tabs or any(type(tab) is not int for tab in tabs):
        raise ValueError("native_tab_identity_required")
    with ledger(config) as value:
        key = "open-" + allocation if allocation else "native-" + uuid.uuid4().hex
        old = value["windows"].get(key)
        if old and (old["session_id"] != owner or old["window_id"] != window):
            raise ValueError("native_allocation_identity_changed")
        value["windows"][key] = {
            "session_id": owner,
            "purpose": purpose[:160],
            "profile": profile,
            "window_id": window,
            "tab_ids": sorted(set(tabs)),
            "generation": current or generation(config),
            "state": old["state"] if old else "active",
            "job_id": None,
            "lease_until": time.time() + 300,
            "owns_window": owns_window,
        }
    return {"window_id": window, "tab_ids": sorted(set(tabs)), "session_id": owner}


def mark_terminal(config, owner, native_only=False):
    with ledger(config) as value:
        for item in value["windows"].values():
            if (
                item["session_id"] == session(owner)
                and item["state"] != "closed"
                and (not native_only or item.get("job_id") is None)
            ):
                item["state"] = "terminal"
        for item in value.get("pending_opens", {}).values():
            if item["session_id"] == owner:
                item["state"] = "terminal"


def session_has_artifacts(config, owner):
    with ledger(config) as value:
        if any(
            item["session_id"] == owner and item["state"] != "closed"
            for item in value["windows"].values()
        ) or any(item["session_id"] == owner for item in value.get("pending_opens", {}).values()):
            return True
    for path in (Path(config["state_dir"]).expanduser() / "owners").glob("*.json"):
        if json.loads(path.read_text())["session_id"] == owner:
            return True
    return False


def finish(config, owner=None, api=None, current=None, scope=None, native_only=False):
    """Close terminal AI tabs, even after they move; never infer human ownership."""
    if owner is not None:
        owner = session(owner)
        mark_terminal(config, owner, native_only=native_only)
        # A text-only session can have a legacy marker but no ownership. Its
        # completion must not depend on Chrome's availability or close peers.
        if not session_has_artifacts(config, owner):
            return []
    if not config.get("relay_v2"):
        return []
    api = api or backend(config)
    current = current or generation(config)
    observe(config, api, current)
    results = []
    with ledger(config) as value:
        if owner:
            for item in value["windows"].values():
                if (
                    item["session_id"] == owner
                    and item["state"] != "closed"
                    and (not native_only or item.get("job_id") is None)
                ):
                    item["state"] = "terminal"
            for item in value.get("pending_opens", {}).values():
                if item["session_id"] == owner:
                    item["state"] = "terminal"
        live = {row["tabId"]: row for row in api.inventory()}
        for key, item in value["windows"].items():
            if scope is not None and not scope(item):
                continue
            if item["state"] == "active" and item.get("lease_until", float("inf")) < time.time():
                item.update(state="terminal", close_reason="activity_lease_expired")
            if item["state"] != "terminal":
                continue
            if item["generation"] != current:
                # Browser ids can be reused after a restart. Never close by an
                # old id, or declare a website login survived from disk alone.
                item["state"] = "closed"
                item["disposition"] = "old_generation_gone"
                continue
            peer = {
                tab
                for name, other in value["windows"].items()
                if name != key and other["state"] == "active" and other["generation"] == current
                for tab in other["tab_ids"]
            }
            closed = []
            for tab in item["tab_ids"]:
                if tab not in live or tab in peer:
                    continue
                row = live[tab]
                disposition = api.close(row["windowId"], tab, row["urlClass"])
                if disposition in ("closed", "tab_missing", "window_missing"):
                    closed.append(tab)
            if closed:
                live = {row["tabId"]: row for row in api.inventory()}
            remaining = set(live) & set(item["tab_ids"])
            if not remaining:
                item.update(state="closed", disposition="tabs_absent", closed_at=time.time())
            results.append(
                {
                    "session_id": item["session_id"],
                    "job_id": item["job_id"],
                    "window_id": item["window_id"],
                    "closed_tabs": closed,
                    "remaining_tabs": sorted(remaining),
                }
            )
    return results


def closed_jobs(config):
    with ledger(config) as value:
        return {
            item["job_id"]
            for item in value["windows"].values()
            if item.get("job_id") and item["state"] == "closed"
        }


def maintenance(config, owner):
    value = read_json(Path(config["state_dir"]) / "restart-reservation.json")
    return bool(
        value and value.get("expires_at", 0) > time.time() and value.get("session_id") != owner
    )


def open_owned(config, arguments, owner, purpose, profile, runner=subprocess.run):
    """Unique anchor binds an exact new window without a census-difference guess."""
    session(owner)
    if not purpose:
        raise ValueError("native_tab_purpose_required")
    anchor = "https://example.com/#ep-native-" + uuid.uuid4().hex
    with ledger(config) as value:
        value.setdefault("pending_opens", {})[anchor] = {
            "session_id": owner,
            "purpose": purpose[:160],
            "profile": profile,
            "lease_until": time.time() + 300,
            "state": "active",
        }
    target = (
        arguments[-1]
        if arguments[-1].startswith(("https://", "chrome://", "chrome-extension://"))
        else "about:blank"
    )
    command = arguments[:-1] if target != "about:blank" else list(arguments)
    runner(command + ["--new-window", anchor], check=True, capture_output=True, timeout=20)
    # This read has a unique nonce and returns no website content or credentials.
    script = (
        "const c=Application('Google Chrome');const a="
        + json.dumps(anchor)
        + ";JSON.stringify(c.windows().flatMap(w=>w.tabs().filter(t=>t.url()===a).map(t=>({windowId:Number(w.id()),tabId:Number(t.id())}))));"
    )
    found = []
    for _ in range(20):
        result = runner(
            ["/usr/bin/osascript", "-l", "JavaScript", "-e", script],
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        )
        found = json.loads(result.stdout)
        if len(found) == 1:
            break
        time.sleep(0.1)
    if len(found) != 1:
        raise ValueError("native_window_anchor_not_unique")
    exact = found[0]
    receipt = enroll(
        config,
        owner,
        purpose,
        profile,
        exact["windowId"],
        [exact["tabId"]],
        owns_window=True,
        allocation=anchor.rsplit("-", 1)[-1],
    )
    with ledger(config) as value:
        value.get("pending_opens", {}).pop(anchor, None)
    navigate = (
        "const c=Application('Google Chrome');const w=c.windows().find(w=>Number(w.id())==="
        + str(exact["windowId"])
        + ");const t=w.tabs().find(t=>Number(t.id())==="
        + str(exact["tabId"])
        + ");t.url="
        + json.dumps(target)
        + ";"
    )
    try:
        runner(
            ["/usr/bin/osascript", "-l", "JavaScript", "-e", navigate],
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        )
    except Exception:
        finish(config, owner)
        raise
    return receipt
