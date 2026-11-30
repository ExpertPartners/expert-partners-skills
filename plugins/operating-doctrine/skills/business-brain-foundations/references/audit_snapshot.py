"""Read-only snapshot mechanics. Callbacks use the run's existing authorized route.

No credentials, destinations or new service are configured here. A successful
comparison proves only the declared source set and recorded inventory interval.
"""

import time


def collect_metadata(ids, read, *, attempts=7, pace=0.25, sleep=time.sleep):
    """Retry each distinct ID, retaining failures rather than dropping a batch.

    `read(id)` returns Drive metadata or raises an exception with an HTTP `code`.
    The caller must persist the returned items AND errors in its durable evidence.
    """
    if attempts < 1 or pace < 0:
        raise ValueError("attempts must be positive and pace nonnegative")
    items, errors, retries = [], [], 0
    for file_id in sorted(set(ids)):
        for attempt in range(attempts):
            sleep(pace)
            try:
                item = read(file_id)
                if item.get("id") != file_id or any(
                    not item.get(k) for k in ("version", "modifiedTime")
                ):
                    raise ValueError("Missing or mismatched id/version/modifiedTime")
                items.append(item)
                break
            except Exception as exc:
                status = getattr(exc, "code", None)
                transient = status == 429 or (isinstance(status, int) and 500 <= status < 600)
                if transient and attempt + 1 < attempts:
                    headers = getattr(exc, "headers", {}) or {}
                    try:
                        retry_after = float(headers.get("Retry-After", 0))
                    except (TypeError, ValueError):
                        retry_after = 0
                    sleep(max(2**attempt, retry_after))
                    retries += 1
                    continue
                errors.append(
                    {
                        "id": file_id,
                        "error": f"HTTP {status}: {exc}" if status else str(exc),
                        "attempts": attempt + 1,
                    }
                )
                break
    return {"items": items, "errors": errors, "retries": retries}


def compare_snapshots(snapshot):
    """Compare every declared/read/listed ID, including failed metadata reads.

    before/after each require capturedAt, items, scopes (complete scope-key to ID
    lists), errors and scopeErrors. excludedIds is only for the output/recovery
    records, never an excuse to omit an audited source.
    """
    before, after = snapshot["before"], snapshot["after"]
    excluded = set(snapshot.get("excludedIds", []))
    unreadable, scope_changes = [], []
    if excluded & set(snapshot.get("expectedIds", [])):
        scope_changes.append(
            {
                "error": "An audited expected source cannot be excluded",
                "ids": sorted(excluded & set(snapshot["expectedIds"])),
            }
        )

    def index(phase, data):
        rows = {}
        for row in data.get("items", []):
            file_id = row["id"]
            if file_id in rows and any(
                rows[file_id].get(k) != row.get(k) for k in ("version", "modifiedTime")
            ):
                unreadable.append(
                    {"id": file_id, "phase": phase, "error": "Conflicting metadata observations"}
                )
            rows[file_id] = row
        for error in data.get("errors", []):
            unreadable.append({**error, "phase": phase})
        for key in ("capturedAt", "scopes", "errors", "scopeErrors"):
            if key not in data or (key in ("capturedAt", "scopes") and not data[key]):
                scope_changes.append({"phase": phase, "error": f"Missing {key}"})
        scope_changes.extend(
            {"phase": phase, "error": error} for error in data.get("scopeErrors", [])
        )
        return rows

    b, a = index("before", before), index("after", after)
    bs, ass = before.get("scopes", {}), after.get("scopes", {})
    for scope in sorted(set(bs) | set(ass)):
        if scope not in bs or scope not in ass:
            scope_changes.append({"scope": scope, "error": "Scope not listed in both snapshots"})
        else:
            added = sorted(set(ass[scope]) - set(bs[scope]) - excluded)
            removed = sorted(set(bs[scope]) - set(ass[scope]) - excluded)
            if added or removed:
                scope_changes.append({"scope": scope, "added": added, "removed": removed})
    listed_before = {i for ids in bs.values() for i in ids}
    listed_after = {i for ids in ass.values() for i in ids}
    expected = (
        set(snapshot.get("expectedIds", []))
        | set(b)
        | set(a)
        | listed_before
        | listed_after
        | {e["id"] for e in unreadable if e.get("id")}
    ) - excluded
    added, removed, changed, unchanged = [], [], [], []
    for file_id in sorted(expected):
        if file_id not in b or file_id not in a:
            unreadable.append(
                {"id": file_id, "error": "Missing before or after metadata; UNVERIFIED"}
            )
        elif any(
            not b[file_id].get(k) or not a[file_id].get(k) for k in ("version", "modifiedTime")
        ):
            unreadable.append(
                {"id": file_id, "error": "Incomplete version/modifiedTime; UNVERIFIED"}
            )
        elif any(b[file_id][k] != a[file_id][k] for k in ("version", "modifiedTime")):
            changed.append(file_id)
        else:
            unchanged.append(file_id)
        if file_id in listed_after - listed_before:
            added.append(file_id)
        if file_id in listed_before - listed_after:
            removed.append(file_id)
    unreadable = [e for e in unreadable if e.get("id") not in excluded]
    unresolved = {e["id"] for e in unreadable if e.get("id")}
    unchanged = [i for i in unchanged if i not in unresolved]
    return {
        "verdict": "UNCHANGED"
        if expected and not (added or removed or changed or unreadable or scope_changes)
        else "NO UNCHANGED PROOF",
        "coveredIds": sorted(expected),
        "unchanged": unchanged,
        "changed": changed,
        "added": added,
        "removed": removed,
        "unreadable": unreadable,
        "scopeChanges": scope_changes,
    }
