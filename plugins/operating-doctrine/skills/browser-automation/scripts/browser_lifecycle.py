#!/usr/bin/env python3
"""Session-bound browser cleanup. Never infer completion from age or inactivity."""

import argparse
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.parse


OWNER_RETENTION = 30 * 24 * 3600
NO_ARTIFACTS = "failed_no_artifacts_by_census"
NO_GENERATION = "failed_no_artifacts_by_generation"
SWEEP_LOG = "unowned-sweep.log"
# Decisions the previous sweep already logged. A sweep runs every minute, so
# rewriting every unchanged hold each run grew the logs by gigabytes a month.
SWEEP_STATE = "unowned-sweep-state.json"
SWEEP_STDOUT_LOG = "sweep-cleanup.log"
SWEEP_LOG_LIMIT = 4 * 1024 * 1024
# A signed-in session that no browser job owns is never closed by a sweep.
PROTECTED_HOSTS = ("grok.com", "x.ai")


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,160}", value):
        raise ValueError("invalid_session_id")
    return value


def job_identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{32}", value):
        raise ValueError("invalid_job_id")
    return value


def atomic_json(path, row):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, name = tempfile.mkstemp(prefix=".lifecycle-", dir=path.parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w") as stream:
            json.dump(row, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


@contextmanager
def ledger_lock(root, name="lifecycle.lock"):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(root / name, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def owner_path(root, job_id):
    return Path(root) / "owners" / (job_identifier(job_id) + ".json")


def bind(root, job_id, session_id):
    """Called by the owning route or after a native browser tool response."""
    identifier(session_id)
    with ledger_lock(root):
        receipt = json.loads((Path(root) / (job_identifier(job_id) + ".json")).read_text())
        if receipt["job_id"] != job_id:
            raise ValueError("receipt_mismatch")
        if not receipt.get("control_socket"):
            # A facade from before this lifecycle has no control channel; its
            # live jobs keep the manual browser_job_finish path.
            raise ValueError("legacy_route_not_bound")
        path = owner_path(root, job_id)
        if path.exists():
            old = json.loads(path.read_text())
            if old["session_id"] != session_id:
                raise ValueError("job_already_owned_by_peer_session")
            return old
        row = {
            "job_id": job_id,
            "session_id": session_id,
            "state": "active",
            "bound_at": time.time(),
        }
        atomic_json(path, row)
        return row


def terminal(root, session_id, event):
    identifier(session_id)
    if event not in ("Stop", "SessionEnd", "Interrupt"):
        raise ValueError("not_a_terminal_event")
    marked = []
    with ledger_lock(root):
        for path in sorted((Path(root) / "owners").glob("*.json")):
            row = json.loads(path.read_text())
            if row["session_id"] == session_id:
                row.update(state="terminal", terminal_event=event, terminal_at=time.time())
                atomic_json(path, row)
                marked.append(row["job_id"])
    return marked


def control(root, receipt, request):
    """Only the exact private facade socket recorded in this receipt is used."""
    name = receipt.get("control_socket", "")
    if not isinstance(name, str) or not re.fullmatch(r"control-[0-9a-f]{16}\.sock", name):
        raise ConnectionError("legacy_route_no_control")
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(120)
        client.connect(str(Path(root) / name))
        client.sendall((json.dumps(request) + "\n").encode())
        data = b""
        while b"\n" not in data and len(data) < 65536:
            chunk = client.recv(4096)
            if not chunk:
                break
            data += chunk
        reply = json.loads(data)
        if not reply.get("ok"):
            raise RuntimeError("live_cleanup_refused")
        return reply


def census_path(root, job_id):
    return Path(root) / "census" / (job_identifier(job_id) + ".json")


def last_allocation_activity(receipt):
    """Latest moment the allocation itself could have created a page.

    Later finish attempts only refuse, so they never move this watermark."""
    moments = [
        stage[1]
        for timing in receipt.get("timings") or []
        if timing.get("tool") != "finish"
        for stage in timing.get("stages") or []
        if len(stage) > 1 and isinstance(stage[1], (int, float))
    ]
    for item in (receipt.get("connection_diagnostics") or {}).values():
        if isinstance(item, dict) and isinstance(item.get("at"), (int, float)):
            moments.append(item["at"])
    return max(moments) if moments else None


def census_eligible(receipt):
    """Only a failed allocation that never recorded any window, tab or relay claim.

    Anything with a real ID has an exact reconciliation path and stays blocking."""
    return (
        receipt.get("status") == "failed"
        and isinstance(receipt.get("allocation_failure"), dict)
        and receipt.get("metadata") is None
        and receipt.get("initial_connector") is None
        and not receipt.get("allocation_birth")
        and not receipt.get("ownership_pending")
        and not receipt.get("relay_mode")
        and receipt.get("relay_pid") is None
        and not receipt.get("relay_cleanup")
        and receipt.get("window_disposition") is None
        and last_allocation_activity(receipt) is not None
    )


def census_attests(root, job_id, receipt):
    try:
        note = json.loads(census_path(root, job_id).read_text())
    except (OSError, ValueError):
        return None
    if (
        not census_eligible(receipt)
        or not isinstance(note, dict)
        or note.get("job_id") != job_id
        or note.get("orphans") != 0
        or not isinstance(note.get("census_at"), (int, float))
        or note["census_at"] <= last_allocation_activity(receipt)
        or note["census_at"] > time.time() + 60
    ):
        return None
    return note


def record_census(root, job_id, census_at, windows, tabs, reference):
    """Record an exact-process census that found no unmapped automation window or tab."""
    with ledger_lock(root):
        receipt = json.loads((Path(root) / (job_identifier(job_id) + ".json")).read_text())
        if not census_eligible(receipt):
            raise ValueError("receipt_has_ownership_ids_or_is_not_a_failed_allocation")
        if census_at <= last_allocation_activity(receipt):
            raise ValueError("census_predates_allocation")
        if not reference or len(reference) > 500:
            raise ValueError("census_reference_required")
        row = {
            "job_id": job_id,
            "census_at": census_at,
            "windows": windows,
            "tabs": tabs,
            "orphans": 0,
            "reference": reference,
            "recorded_at": time.time(),
        }
        atomic_json(census_path(root, job_id), row)
        return row


def sweep(config, session_id=None):
    """Terminal owner evidence is mandatory. Unknown/active receipts are untouched."""
    with ledger_lock(config["state_dir"], "sweep.lock"):
        from native_tab_ownership import finish

        native = finish(config, session_id)
        report = _sweep(config, session_id)
        report.extend(
            {
                "job_id": "native-window-" + str(row["window_id"]),
                "status": "preserved_uncertain" if row["remaining_tabs"] else "native_ui_closed",
            }
            for row in native
            if not row["job_id"]
        )
        return report


def valid_generation(value):
    return (
        isinstance(value, dict)
        and type(value.get("pid")) is int
        and value["pid"] > 0
        and isinstance(value.get("started"), str)
        and bool(value["started"].strip())
    )


def generation_path(root, job_id):
    return Path(root) / "generation" / (job_identifier(job_id) + ".json")


def generation_eligible(receipt):
    return (
        receipt.get("status") == "failed"
        and valid_generation(receipt.get("generation"))
        and not receipt.get("relay_mode")
        and receipt.get("relay_pid") is None
    )


def record_generation(root, job_id, reference):
    """Retire only a terminal failed job's dead-process IDs, never close current IDs."""
    from browser_jobs import chrome_generation

    with ledger_lock(root):
        receipt = json.loads((Path(root) / (job_identifier(job_id) + ".json")).read_text())
        owner = json.loads(owner_path(root, job_id).read_text())
        current = chrome_generation()
        if (
            receipt.get("job_id") != job_id
            or owner.get("job_id") != job_id
            or owner.get("state") != "terminal"
            or not generation_eligible(receipt)
            or not valid_generation(current)
            or current == receipt["generation"]
        ):
            raise ValueError("terminal_failed_dead_generation_required")
        if not reference or len(reference) > 500:
            raise ValueError("generation_reference_required")
        row = {
            "job_id": job_id,
            "status": NO_GENERATION,
            "previous_generation": receipt["generation"],
            "observed_generation": current,
            "recorded_at": time.time(),
            "reference": reference,
            "browser_close_issued": False,
        }
        atomic_json(generation_path(root, job_id), row)
        return row


def generation_attests(root, job_id, receipt):
    from browser_jobs import chrome_generation

    path = generation_path(root, job_id)
    try:
        contents = path.read_text()
    except FileNotFoundError:
        if path.is_symlink():
            raise ValueError("generation_note_unreadable") from None
        return None
    # An existing note owns the disposition, even when its evidence is stale
    # or unreadable. Fail closed instead of falling through to a live transport.
    note = json.loads(contents)
    if (
        generation_eligible(receipt)
        and note.get("job_id") == job_id
        and note.get("status") == NO_GENERATION
        and note.get("browser_close_issued") is False
        and note.get("previous_generation") == receipt["generation"]
        and valid_generation(note.get("observed_generation"))
        and note["observed_generation"] != receipt["generation"]
        and chrome_generation() == note["observed_generation"]
    ):
        return note
    raise ValueError("generation_note_requires_reconciliation")


def _sweep(config, session_id=None):
    root = Path(config["state_dir"]).expanduser()
    from native_tab_ownership import closed_jobs

    native_closed = closed_jobs(config) if (root / "native-tabs.json").exists() else set()
    outcomes = []
    for path in sorted((root / "owners").glob("*.json")):
        try:
            owner = json.loads(path.read_text())
            job_id = job_identifier(owner["job_id"])
            if owner["state"] != "terminal" or (session_id and owner["session_id"] != session_id):
                continue
            receipt_path = root / (job_id + ".json")
            receipt = json.loads(receipt_path.read_text())
            if (
                receipt.get("status") == "failed"
                and receipt.get("allocation_failure")
                == {"stage": "bootstrap_lock", "class": "bootstrap_busy_retry_not_replay"}
                and receipt.get("ownership_pending") is False
                and all(
                    receipt.get(key) is None
                    for key in (
                        "generation",
                        "metadata",
                        "initial_connector",
                        "allocation_birth",
                        "relay_pid",
                    )
                )
            ):
                outcomes.append(
                    {
                        "job_id": job_id,
                        "status": "allocation_not_started",
                        "original_status": "failed",
                    }
                )
                continue
            if job_id in native_closed:
                outcomes.append(
                    {
                        "job_id": job_id,
                        "status": "native_ui_closed",
                        "original_status": receipt["status"],
                    }
                )
                continue
            if receipt["status"] == "finished":
                # The receipt is the lasting record, so a long-finished owner
                # row is dropped to keep the ledger and the sweep bounded.
                if time.time() - owner["terminal_at"] > OWNER_RETENTION:
                    path.unlink(missing_ok=True)
                    outcomes.append({"job_id": job_id, "status": "owner_record_retired"})
                else:
                    outcomes.append({"job_id": job_id, "status": "already_finished"})
                continue
            generation = generation_attests(root, job_id, receipt)
            if generation:
                outcomes.append(
                    {
                        "job_id": job_id,
                        "status": NO_GENERATION,
                        "recorded_at": generation["recorded_at"],
                    }
                )
                continue
            note = census_attests(root, job_id, receipt)
            if note:
                # The receipt stays failed. Without saved IDs there is nothing
                # exact to close, and the census found nothing left to close.
                outcomes.append(
                    {"job_id": job_id, "status": NO_ARTIFACTS, "census_at": note["census_at"]}
                )
                continue
            try:
                control(
                    root,
                    receipt,
                    {"action": "finish", "job_id": job_id, "session_id": owner["session_id"]},
                )
            except (ConnectionError, FileNotFoundError):
                # No live transport can close these pages. Reuse the route's
                # exact-ID reconciliation, never a guessed window/title/age.
                from browser_jobs import Route

                route = Route(config)
                job = {**receipt, "client": None}
                try:
                    route.finish(job)
                finally:
                    route.close_control()
            outcomes.append({"job_id": job_id, "status": "finished"})
        except Exception:
            outcomes.append({"job_id": path.stem, "status": "preserved_uncertain"})
    return outcomes


STALE_FACADE_IDLE_SECONDS = 7200
_FACADE_RUNTIME = re.compile(r"(/\S*browser-jobs-runtime-[^/\s]+)/")
_FACADE_ROUTE = re.compile(r"browser_jobs\.py\s+--config\s+(\S+)")
_CONTROL_SOCKET = re.compile(r"control-[0-9a-f]{16}\.sock")


def facade_processes(runner=subprocess.run):
    """Running job facades: pid, runtime directory and the route they serve."""
    result = runner(
        ["/bin/ps", "-axo", "pid=,ppid=,command="], capture_output=True, text=True, timeout=20
    )
    found = []
    for line in result.stdout.splitlines():
        parts = line.split(None, 2)
        if len(parts) < 3 or not parts[0].isdigit():
            continue
        runtime = _FACADE_RUNTIME.search(parts[2])
        route = _FACADE_ROUTE.search(parts[2])
        if runtime and route:
            found.append(
                {"pid": int(parts[0]), "runtime": runtime.group(1), "route": route.group(1)}
            )
    return found


def facade_sockets(pid, runner=subprocess.run):
    result = runner(
        ["/usr/sbin/lsof", "-nP", "-p", str(pid)], capture_output=True, text=True, timeout=20
    )
    return set(_CONTROL_SOCKET.findall(result.stdout))


def current_routes(entries):
    """Map each route to the runtime its entry script launches, or None if unprovable."""
    current = {}
    for entry in entries:
        try:
            text = Path(entry).read_text()
        except OSError:
            return None
        runtime = _FACADE_RUNTIME.search(text)
        route = _FACADE_ROUTE.search(text)
        if not runtime or not route:
            return None
        current[route.group(1)] = runtime.group(1)
    return current


def route_receipts(route):
    try:
        root = Path(json.loads(Path(route).read_text())["state_dir"]).expanduser()
    except (OSError, ValueError, KeyError):
        return None, []
    receipts = []
    for path in root.glob("*.json"):
        if not re.fullmatch(r"[0-9a-f]{32}", path.stem):
            continue
        try:
            receipts.append((json.loads(path.read_text()), path.stat().st_mtime))
        except (OSError, ValueError):
            continue
    return root, receipts


def reap_stale_facades(config, runner=subprocess.run, now=None):
    """Retire idle job facades that run a runtime their route no longer launches.

    A facade keeps the code it loaded. After an upgrade, an old facade keeps
    allocating browser jobs without the newer guards (restart reservation,
    connector handoff). `current_entry_scripts` lists the MCP entry scripts,
    which name each route and the runtime it launches now. A facade is retired
    only when it serves one of those routes on another runtime and none of its
    jobs (matched through its control socket) was active inside the idle
    window. Nothing is reaped when the current runtimes cannot be proven.
    """
    current = current_routes(config.get("current_entry_scripts") or [])
    if not current:
        return []
    now = time.time() if now is None else now
    cache = {}
    report = []
    for facade in facade_processes(runner):
        if facade["route"] not in current or facade["runtime"] == current[facade["route"]]:
            continue
        if facade["route"] not in cache:
            cache[facade["route"]] = route_receipts(facade["route"])
        root, receipts = cache[facade["route"]]
        if root is None:
            continue
        try:
            sockets = facade_sockets(facade["pid"], runner)
        except (OSError, subprocess.SubprocessError):
            continue
        busy = any(
            r.get("control_socket") in sockets
            and r.get("status") in ("starting", "ready")
            and now - max(mtime, r.get("updated") or 0) < STALE_FACADE_IDLE_SECONDS
            for r, mtime in receipts
        )
        if busy:
            report.append(
                sweep_log(
                    root,
                    {"action": "held", "reason": "stale_runtime_job_active", "pid": facade["pid"]},
                )
            )
            continue
        try:
            os.kill(facade["pid"], signal.SIGTERM)
        except ProcessLookupError:
            continue
        report.append(
            sweep_log(
                root,
                {
                    "action": "closed",
                    "reason": "retired_stale_runtime_facade",
                    "pid": facade["pid"],
                    "runtime": facade["runtime"],
                },
            )
        )
    return report


ORPHAN_BIRTH_SECONDS = 300
_ISOLATION_MARKER = re.compile(r"#ep-isolation-([0-9a-f]{32})")
_TAB_LISTING = (
    'tell application "Google Chrome"\n'
    "set out to \"\"\n"
    "repeat with w in windows\n"
    "repeat with t in tabs of w\n"
    'set out to out & (id of w) & "|" & (id of t) & "|" & (URL of t) & linefeed\n'
    "end repeat\nend repeat\nreturn out\nend tell"
)


def chrome_tab_census(runner=subprocess.run):
    result = runner(
        ["/usr/bin/osascript", "-e", _TAB_LISTING], capture_output=True, text=True, timeout=30
    )
    tabs = []
    for line in result.stdout.splitlines():
        window, _, rest = line.partition("|")
        tab, _, url = rest.partition("|")
        if window.strip().isdigit() and tab.strip().isdigit():
            tabs.append({"windowId": int(window), "tabId": int(tab), "url": url})
    return tabs


def close_chrome_tab(window_id, tab_id, runner=subprocess.run):
    script = 'tell application "Google Chrome" to close (tab id %d of window id %d)' % (
        tab_id,
        window_id,
    )
    runner(["/usr/bin/osascript", "-e", script], capture_output=True, text=True, timeout=30)


def reap_orphan_isolation_tabs(config, runner=subprocess.run, now=None):
    """Close AI-created cleanup tabs proven by the allocation birth journal.

    A maintenance connector journals its isolation marker and seed tab before it
    creates anything. When its job fails or finishes without closing them, the
    tabs outlive it and no job owns them. Only a tab whose id is the journaled
    isolation marker, or a blank page, in the journaled window, is closed, and only after its birth is older than the grace period
    and its job is no longer starting or ready. Human tabs never match.
    """
    root = Path(config["state_dir"]).expanduser()
    now = time.time() if now is None else now
    births = {}
    for path in (root / "births").glob("*.json"):
        try:
            birth = json.loads(path.read_text())
            if now - path.stat().st_mtime < ORPHAN_BIRTH_SECONDS:
                continue
            if (birth.get("disposition") or {}).get("closed") is True:
                continue
            receipt = json.loads((root / (job_identifier(birth["job_id"]) + ".json")).read_text())
            if receipt.get("status") in ("starting", "ready"):
                continue
        except (OSError, ValueError, KeyError):
            continue
        births[birth.get("token")] = birth
    if not births:
        return []
    report = []
    for tab in chrome_tab_census(runner):
        match = _ISOLATION_MARKER.search(tab["url"])
        birth = births.get(match.group(1)) if match else None
        if birth is None:
            for candidate in births.values():
                if candidate.get("windowId") == tab["windowId"] and tab["url"].startswith(
                    "about:blank"
                ):
                    birth = candidate
        if birth is None or (birth.get("windowId") not in (None, tab["windowId"])):
            continue
        close_chrome_tab(tab["windowId"], tab["tabId"], runner)
        report.append(
            sweep_log(
                root,
                {
                    "action": "closed",
                    "reason": "orphan_isolation_tab",
                    "tab": tab["tabId"],
                    "window": tab["windowId"],
                    "job": birth.get("job_id"),
                },
            )
        )
    return report


def sweep_log(root, row):
    """One JSON line per decision: when, which job and session, which window or tab."""
    row = {"at": time.time(), **row}
    path = Path(root).expanduser()
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    handle = os.open(
        path / SWEEP_LOG, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600
    )
    with os.fdopen(handle, "a") as stream:
        stream.write(json.dumps(row, sort_keys=True) + "\n")
    return row


def decision_key(row):
    return json.dumps({k: v for k, v in row.items() if k not in ("at", "repeated")}, sort_keys=True)


def trim_log(path, limit=SWEEP_LOG_LIMIT, keep=None):
    """Bound a log in place, so a writer holding it open in append mode still lands in it.

    Lines `keep` accepts survive first, newest last; the result is at most half the limit.
    """
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size <= limit:
            return False
    except OSError:
        return False
    fd = os.open(path, os.O_RDWR | os.O_NOFOLLOW)
    with os.fdopen(fd, "r+b") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        lines = stream.read().splitlines(keepends=True)
        kept = [x for x in lines if keep is None or keep(x)]
        budget, tail = limit // 2, []
        for line in reversed(kept):
            budget -= len(line)
            if budget < 0:
                break
            tail.append(line)
        stream.seek(0)
        stream.truncate()
        stream.write(b"".join(reversed(tail)))
    return True


def lasting_decision(line):
    """Closures and failures stay in the log; repeated holds are what grow it."""
    try:
        row = json.loads(line)
    except ValueError:
        return False
    return isinstance(row, dict) and row.get("action") not in ("held", "none")


def trim_sweep_stdout(root):
    """Trim launchd's stdout log only when this process appends to that same file."""
    path = Path(root).expanduser() / SWEEP_STDOUT_LOG
    try:
        out, log = os.fstat(sys.stdout.fileno()), os.lstat(path)
        appending = fcntl.fcntl(sys.stdout.fileno(), fcntl.F_GETFL) & os.O_APPEND
    except (OSError, ValueError, AttributeError):
        return False
    if (out.st_dev, out.st_ino) != (log.st_dev, log.st_ino) or not appending:
        return False
    sys.stdout.flush()
    return trim_log(path)


def protected_hosts(config):
    extra = config.get("protected_hosts") or []
    return tuple(PROTECTED_HOSTS) + tuple(x for x in extra if isinstance(x, str) and x)


def live_sessions():
    """Sessions that still hold a browser job on this host.

    The hook creates one marker per owning session and removes it at Stop,
    SessionEnd or Interrupt, so a marker is live-session evidence for a
    session started on this machine. A session on the other Mac records its
    end through the same hook, which marks its owner rows terminal.
    """
    path = Path(
        os.environ.get(
            "EP_BROWSER_LIFECYCLE_SESSIONS", "~/.cache/expert-partners/browser-lifecycle-sessions"
        )
    ).expanduser()
    try:
        return {x.name for x in path.iterdir() if x.is_file()}
    except OSError:
        return set()


def window_tabs(config, window_id):
    """Read-only census of one window's tabs through a temporary own connector."""
    from browser_jobs import Route, STATE_JS, code

    route = Route(config)
    try:
        with route.maintenance_connector() as client:
            observed = code(
                client,
                STATE_JS
                + "return {tabs:await s.connector.evaluate(async()=>(await chrome.tabs.query({}))"
                + ".map(t=>({tabId:t.id,windowId:t.windowId,groupId:t.groupId,url:t.url||t.pendingUrl||''})))};",
            )
    finally:
        route.close_control()
    tabs = observed.get("tabs")
    if not isinstance(tabs, list):
        raise RuntimeError("window_census_unavailable")
    return tabs if window_id is None else [t for t in tabs if t.get("windowId") == window_id]


CENSUS_BACKOFF_SECONDS = 600


def census_tabs(config, cache):
    """One temporary-connector census per sweep, shared by every job it judges.

    The census lists every tab in Chrome, so judging N jobs needs one connector
    window, not N. A failed census blocks further attempts for ten minutes, so a
    broken connector cannot open a new window every minute.
    """
    if "tabs" in cache:
        return cache["tabs"]
    if "error" in cache:
        raise cache["error"]
    marker = Path(config["state_dir"]).expanduser() / "census-backoff.json"
    try:
        if json.loads(marker.read_text()).get("until", 0) > time.time():
            cache["error"] = RuntimeError("window_census_backoff")
            raise cache["error"]
    except (OSError, ValueError):
        pass
    try:
        cache["tabs"] = window_tabs(config, None)
    except Exception as error:
        cache["error"] = error
        atomic_json(marker, {"until": time.time() + CENSUS_BACKOFF_SECONDS})
        raise
    return cache["tabs"]


def window_hold(config, metadata, hosts, cache=None):
    """Reason to keep the saved window open, or None when the census shows only this job."""
    tabs = census_tabs(config, {} if cache is None else cache)
    for tab in tabs:
        if tab.get("windowId") != metadata["windowId"]:
            continue
        host = urllib.parse.urlparse(tab.get("url") or "").hostname or ""
        if any(host == name or host.endswith("." + name) for name in hosts):
            return "protected_signed_in_session"
        if metadata.get("groupId") is not None and tab.get("groupId") != metadata["groupId"]:
            return "group_mismatch"
    return None


def receipt_hold(receipt):
    """Receipt states the browser service owner ruled hold-and-log, never retried."""
    if receipt.get("status") == "failed":
        return "failed_receipt"
    if receipt.get("ownership_pending"):
        return "ownership_pending"
    if receipt.get("window_disposition") == "preserved_shared":
        return "shared_window"
    if receipt.get("relay_mode"):
        return "relay_job"
    metadata = receipt.get("metadata")
    if not isinstance(metadata, dict) or type(metadata.get("windowId")) is not int:
        return "missing_metadata"
    text = json.dumps(receipt.get("timings") or [])
    for marker in ("creation_outcome_unknown", "uncheckpointed"):
        if marker in text:
            return marker
    return None


def sweep_unowned(config):
    """Close only windows whose owning session has ended; hold and log the rest.

    Ownership comes from the durable receipts and owner ledger the browser-jobs
    facade already writes, and liveness from the hook's session markers. A job
    whose owner is running, whose ownership cannot be determined, whose receipt
    is in a hold state, or whose window still holds a protected signed-in
    session or a foreign group is held and logged, never closed. One held job
    holds its whole session, because the exact finish runs per session.
    """
    root = Path(config["state_dir"]).expanduser()
    trim_log(root / SWEEP_LOG, keep=lasting_decision)
    try:
        previous = set(json.loads((root / SWEEP_STATE).read_text()))
    except (OSError, ValueError, TypeError):
        previous = set()
    current = set()
    hosts = protected_hosts(config)
    live = live_sessions()
    report = []
    ended = {}
    held_sessions = set()
    census = {}

    def record(row):
        key = decision_key(row)
        current.add(key)
        if key in previous:
            report.append({"at": time.time(), **row, "repeated": True})
        else:
            report.append(sweep_log(root, row))

    def hold(reason, job, session=None, window=None):
        record(
            {
                "action": "held",
                "reason": reason,
                "job": job,
                "session": session,
                "window": window,
            }
        )

    from native_tab_ownership import finish as finish_native

    try:
        finish_native(config)
    except Exception as error:
        # A locked screen or a busy Chrome refuses the Aqua helper. Skipping the
        # native pass defers it to the next minute; it must not cancel the
        # receipt-owned closes below.
        from aqua_cleanup import AquaRefusal

        detail = str(error) if isinstance(error, AquaRefusal) else type(error).__name__
        record({"action": "deferred", "reason": "native_finish_unavailable", "detail": detail})

    for path in sorted((root / "owners").glob("*.json")):
        try:
            owner = json.loads(path.read_text())
            job_id = job_identifier(owner["job_id"])
            receipt = json.loads((root / (job_id + ".json")).read_text())
        except Exception:
            hold("receipt_unreadable", path.stem)
            continue
        if receipt.get("status") == "finished":
            continue
        session_id = owner.get("session_id")
        metadata = receipt.get("metadata") if isinstance(receipt.get("metadata"), dict) else {}
        window_id = metadata.get("windowId")
        if owner.get("state") != "terminal":
            reason = (
                "owner_job_running" if session_id in live else "owner_active_without_live_session"
            )
            hold(reason, job_id, session_id, window_id)
            held_sessions.add(session_id)
            continue
        if session_id in live:
            # A terminal mark plus a live marker is contradictory evidence.
            hold("session_still_live", job_id, session_id, window_id)
            held_sessions.add(session_id)
            continue
        reason = receipt_hold(receipt)
        if reason:
            hold(reason, job_id, session_id, window_id)
            held_sessions.add(session_id)
            continue
        ended.setdefault(session_id, []).append((job_id, metadata))
    for path in sorted(root.glob("*.json")):
        if not re.fullmatch(r"[0-9a-f]{32}", path.stem) or owner_path(root, path.stem).exists():
            continue
        try:
            receipt = json.loads(path.read_text())
        except Exception:
            receipt = {}
        if receipt.get("status") == "finished":
            continue
        hold(
            "no_ownership_receipt",
            path.stem,
            window=(receipt.get("metadata") or {}).get("windowId")
            if isinstance(receipt.get("metadata"), dict)
            else None,
        )
    for session_id, jobs in ended.items():
        if session_id in held_sessions:
            for job_id, metadata in jobs:
                hold("session_has_held_job", job_id, session_id, metadata.get("windowId"))
            continue
        holds = []
        for job_id, metadata in jobs:
            try:
                reason = window_hold(config, metadata, hosts, census)
            except Exception:
                reason = "window_census_unavailable"
            if reason:
                holds.append((job_id, metadata.get("windowId"), reason))
        if holds:
            for job_id, window_id, reason in holds:
                hold(reason, job_id, session_id, window_id)
            for job_id, metadata in jobs:
                if job_id not in {h[0] for h in holds}:
                    hold("session_has_held_job", job_id, session_id, metadata.get("windowId"))
            continue
        windows = {job_id: metadata.get("windowId") for job_id, metadata in jobs}
        try:
            outcomes = sweep(config, session_id)
        except Exception:
            # One session's refused finish leaves the others to close this run.
            for job_id, window_id in windows.items():
                hold("session_finish_unavailable", job_id, session_id, window_id)
            continue
        for outcome in outcomes:
            if outcome["job_id"] not in windows:
                continue
            report.append(
                sweep_log(
                    root,
                    {
                        "action": "closed" if outcome["status"] == "finished" else "held",
                        "reason": outcome["status"],
                        "job": outcome["job_id"],
                        "session": session_id,
                        "window": windows[outcome["job_id"]],
                    },
                )
            )
    if not report:
        row = {"action": "none", "reason": "nothing_to_close"}
        current.add(decision_key(row))
        if decision_key(row) not in previous:
            sweep_log(root, row)
    state = root / SWEEP_STATE
    temporary = state.with_name(state.name + ".tmp")
    temporary.write_text(json.dumps(sorted(current)))
    os.chmod(temporary, 0o600)
    os.replace(temporary, state)
    return report


def sweep_unowned_passes(config):
    """Run every sweep pass even when one fails, and report the failure as a decision."""
    root = Path(config["state_dir"]).expanduser()
    report, failed = [], False
    passes = (
        ("sweep_unowned", sweep_unowned),
        ("reap_stale_facades", reap_stale_facades),
        ("reap_orphan_isolation_tabs", reap_orphan_isolation_tabs),
    )
    for name, sweep_pass in passes:
        try:
            report += sweep_pass(config)
        except Exception as error:
            failed = True
            report.append(
                sweep_log(
                    root,
                    {
                        "action": "failed",
                        "reason": name,
                        "detail": type(error).__name__,
                    },
                )
            )
    return report, failed


def sweep_summary(report):
    counts = {}
    for row in report:
        key = "%s:%s" % (row.get("action"), row.get("reason"))
        counts[key] = counts.get(key, 0) + 1
    return {
        "at": time.time(),
        "counts": counts,
        "changed": [row for row in report if not row.get("repeated")],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--request", action="store_true")
    parser.add_argument("--sweep", action="store_true")
    parser.add_argument("--sweep-unowned", action="store_true")
    parser.add_argument("--session")
    parser.add_argument("--record-census", metavar="JOB_ID")
    parser.add_argument("--reconcile-generation", metavar="JOB_ID")
    parser.add_argument("--census-at", type=float, help="UTC epoch seconds of the census")
    parser.add_argument("--windows", type=int)
    parser.add_argument("--tabs", type=int)
    parser.add_argument("--reference", help="where the census note is recorded")
    args = parser.parse_args()
    config = json.loads(args.config.read_text())
    if args.reconcile_generation:
        report = record_generation(
            Path(config["state_dir"]).expanduser(), args.reconcile_generation, args.reference
        )
    elif args.record_census:
        if None in (args.census_at, args.windows, args.tabs):
            parser.error("--record-census needs --census-at, --windows and --tabs")
        report = record_census(
            Path(config["state_dir"]).expanduser(),
            args.record_census,
            args.census_at,
            args.windows,
            args.tabs,
            args.reference,
        )
    elif args.sweep_unowned:
        trim_sweep_stdout(config["state_dir"])
        report, failed = sweep_unowned_passes(config)
        print(json.dumps(sweep_summary(report)))
        return 1 if failed else 0
    elif args.sweep:
        report = sweep(config, args.session)
    else:
        request = json.loads(sys.stdin.read(1048576))
        session_id = identifier(request["session_id"])
        if request["action"] == "bind":
            report = bind(config["state_dir"], request["job_id"], session_id)
        elif request["action"] == "finish_session":
            from native_tab_ownership import mark_terminal, session_has_artifacts

            mark_terminal(config, session_id)
            terminal(config["state_dir"], session_id, request["event"])
            if not session_has_artifacts(config, session_id):
                report = []
            elif request["event"] in ("SessionEnd", "Interrupt"):
                # Codex permits only three seconds for SessionEnd. Persist
                # terminal evidence first, then finish in a detached helper.
                # The nightly sweep retries if that helper is interrupted.
                log = Path(config["state_dir"]) / "session-end-cleanup.log"
                fd = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
                with os.fdopen(fd, "a") as output:
                    subprocess.Popen(
                        [
                            sys.executable,
                            str(Path(__file__).resolve()),
                            "--config",
                            str(args.config.resolve()),
                            "--sweep",
                            "--session",
                            session_id,
                        ],
                        stdin=subprocess.DEVNULL,
                        stdout=output,
                        stderr=output,
                        start_new_session=True,
                        close_fds=True,
                    )
                report = {"queued": True}
            else:
                report = sweep(config, session_id)
        elif request["action"] == "observe_tabs":
            from native_tab_ownership import observe

            report = {"observed_tabs": len(observe(config, owner=session_id))}
        elif request["action"] == "finish_native_session":
            from native_tab_ownership import finish

            report = finish(config, session_id, native_only=True)
        elif request["action"] == "browser_open_preflight":
            from native_tab_ownership import maintenance

            report = {"maintenance": maintenance(config, session_id)}
            if not report["maintenance"]:
                from browser_jobs import chrome_is_running

                if not chrome_is_running():
                    from chrome_profile_state import ensure_keychain, owner_only, profile_arguments

                    profile_path = (
                        Path.home() / ".config/expert-partners/chrome-profile-state/config.json"
                    )
                    profile = json.loads(owner_only(profile_path).read_text())
                    ensure_keychain(profile)
                    arguments = profile_arguments(profile, "Default") + ["--no-startup-window"]
                    subprocess.run(arguments, check=True, capture_output=True, timeout=20)
                    for _ in range(30):
                        if chrome_is_running():
                            break
                        time.sleep(0.1)
                    else:
                        raise RuntimeError("browser_background_start_unverified")
        else:
            raise ValueError("unknown_lifecycle_request")
    print(json.dumps(report))
    return (
        2
        if isinstance(report, list)
        and any(x.get("status") == "preserved_uncertain" for x in report)
        else 0
    )


if __name__ == "__main__":
    raise SystemExit(main())
