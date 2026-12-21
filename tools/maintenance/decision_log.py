"""Decision Log maintenance for the existing weekly job. Read-only by default.

No separate scheduler, credentials, persistent state or conversation access. The existing
founder-facing native writer handles capture. No model receives the full export.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import runpy
import subprocess
import sys
import unicodedata
from collections import Counter
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher
from pathlib import Path
from zoneinfo import ZoneInfo

CENTRAL = ZoneInfo("America/Chicago")
MONTHS = (
    "January February March April May June July August September October November December".split()
)
DATE = re.compile(r"^\s*(" + "|".join(MONTHS) + r") (\d{1,2}), (\d{4})\b|^\s*(\d{4}-\d\d-\d\d)\b")
DRIVE = "https://www.googleapis.com/drive/v3/files/"


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def units(text):
    return len(text.encode("utf-16-le")) // 2


def day(line):
    match = DATE.match(line)
    if not match:
        return None
    month, number, year, iso = match.groups()
    if iso:
        return date.fromisoformat(iso)
    return date(int(year), MONTHS.index(month) + 1, int(number))


def boundaries(lines):
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + units(line))
    return offsets


def changes(frozen, current):
    """Diff all lines, including insertions inside older decisions."""
    before = frozen.splitlines(keepends=True)
    after = current.splitlines(keepends=True)
    left, right = boundaries(before), boundaries(after)
    # Do not skip repeated headings or discard whitespace as junk.
    for op, a, b, c, d in SequenceMatcher(None, before, after, autojunk=False).get_opcodes():
        if op != "equal":
            yield dict(
                kind=op,
                archive_range=[left[a], left[b]],
                live_range=[right[c], right[d]],
                before_sha256=sha("".join(before[a:b])),
                after_sha256=sha("".join(after[c:d])),
            )


def _inspection_view(current, frozen, delta):
    """Keep a displaced archive title out of dated statistics. Never used by a writer."""
    titles = ("Decision Log\n", "Decision Log\r\n")
    if not frozen.startswith(titles):
        raise ValueError("unexpected archive title")
    if current.startswith(titles):
        return current, 0

    # Older entries can quote a standalone title too. Require a dated prefix
    # and proof that the entire pinned source survived in order, including
    # the original title. Do not guess from a substring or a later quotation.
    title = frozen.splitlines(keepends=True)[0]
    lines = current.splitlines(keepends=True)
    if (
        not ENTRY.match(current)
        or not delta
        or any(edit["kind"] != "insert" for edit in delta)
        or delta[0]["archive_range"] != [0, 0]
        or current.splitlines().count("Decision Log") != frozen.splitlines().count("Decision Log")
    ):
        raise ValueError("unexpected title or incomplete export")
    prefix = "".join(lines[: lines.index(title)])
    offset = units(prefix)
    if delta[0]["live_range"] != [0, offset]:
        raise ValueError("ambiguous title offset")
    # Count undated instructions and archive links with the title. Keep
    # every dated section in its original order in the diagnostic view.
    body = current[len(prefix) :]
    start = 0
    for line in body.splitlines(keepends=True):
        if day(line) is not None:
            break
        start += len(line)
    return body[:start] + prefix + body[start:], offset


def inspect_log(current, frozen, rules, today):
    delta = list(changes(frozen, current))
    view, title_offset = _inspection_view(current, frozen, delta)
    if not rules.strip():
        raise ValueError("empty Rulebook")
    cutoff = today - timedelta(days=30)
    older = recent = unassigned = future = 0
    seen = None
    older_lines = 0
    for line in view.splitlines(keepends=True):
        when = day(line)
        if when is not None:
            seen = when
            if when < cutoff:
                older_lines += 1
        if not seen:
            unassigned += units(line)
        elif seen < cutoff:
            older += units(line)
        elif seen > today:
            future += units(line)
        else:
            recent += units(line)
    if seen is None:
        raise ValueError("no date boundaries")
    flags = []
    if title_offset:
        flags.append("dated_entries_before_title")
    if units(current) > ACTIVE_LIMIT:
        flags.append("active_log_over_target")
    if recent > ACTIVE_LIMIT:
        flags.append("retention_alone_insufficient")
    if older:
        flags.append("older_authority_requires_review")
    if units(rules) > 100000:
        flags.append("rulebook_over_target")
    if future:
        flags.append("future_date_requires_review")
    if delta:
        flags.append("compare_all_changed_ranges")
    # Dates are only diagnostic. Mixed paragraphs and partial supersessions
    # cannot safely be classified, moved or discarded by a date or keyword.
    return dict(
        as_of=today.isoformat(),
        older_than=cutoff.isoformat(),
        log_units=units(current),
        title_offset_utf16=title_offset,
        rulebook_units=units(rules),
        older_date_lines=older_lines,
        older_units=older,
        recent_units=recent,
        future_units=future,
        preamble_units=unassigned,
        source_sha256=sha(current),
        archive_sha256=sha(frozen),
        changed_ranges=delta,
        retention=retention(view, today),
        review=flags,
        live_mutations=0,
    )


# Shared by the weekly check and the existing native writer. Authority and the
# initiating founder are established by the caller, never inferred from prose.
ACTIVE_LIMIT = 150_000
# Operational warning from observed native indexing, never a provider diagnosis.
OBSERVED_END = 1_536_000


def capacity(native, exported, insertion=""):
    end = 1 + units(native)
    projected = end + units(insertion)
    projected_export = exported + units(insertion) + insertion.count("\n")
    hold = projected_export > ACTIVE_LIMIT or projected >= OBSERVED_END
    warn = projected_export >= ACTIVE_LIMIT * 9 // 10 or projected >= OBSERVED_END * 9 // 10
    return dict(
        native_units=end - 1,
        native_end_index=end,
        export_units=exported,
        projected_end_index=projected,
        projected_export_units=projected_export,
        high_water=warn,
        capacity_hold=hold,
        next_action=(
            "retain_source_and_review_preserved_authority"
            if hold
            else "review_capacity"
            if warn
            else "continue_checks"
        ),
    )


class UnsafeInspection(ValueError):
    def __init__(self, reason, measurements, versions):
        super().__init__(reason)
        self.report = dict(
            error="inspection_held",
            complete=False,
            live_mutations=0,
            capacity=measurements,
            versions=versions,
            next_action="preserve_source_and_reconcile_before_retry",
        )


class ProviderFailure(ValueError):
    def __init__(self, status):
        super().__init__("incomplete provider response")
        self.status = status if type(status) is int and 100 <= status <= 599 else None


ENTRY = re.compile(
    r"^(?:(?:" + "|".join(MONTHS) + r") \d{1,2}, 20\d{2}|20\d{2}-\d\d-\d\d)(?:[.,:]|\s[-–—|])\s*\S"
)
RECEIPT = re.compile(
    r"^(?:(?:weekly|daily|routine|build|implementation|delivery|deployment|test|handoff|execution)\s+)?"
    r"(?:receipts?|acknowledg(?:e)?ments?|status(?: updates?)?|progress reports?|test results?|"
    r"ci checks?|health checks?|readbacks?|checkpoints?)\b",
    re.I,
)


def normalize(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def frames(text):
    """Exact dated spans, including any embedded inserts, without resorting them."""
    if not text.startswith(("Decision Log\n", "Decision Log\r\n")):
        raise ValueError("unexpected title")
    starts = []
    cursor = 0
    for line in text.splitlines(keepends=True):
        if ENTRY.match(line):
            starts.append((cursor, day(line)))
        cursor += len(line)
    if not starts:
        raise ValueError("no complete dated records")
    return [
        (when, start, starts[n + 1][0] if n + 1 < len(starts) else len(text))
        for n, (start, when) in enumerate(starts)
    ]


def retention(text, today):
    """Protect the boundary date until more than thirty full days have elapsed."""
    cutoff = today - timedelta(days=30)
    spans = frames(text)
    older = recent = future = 0
    months = {}
    dates = {}
    seen = set()
    duplicates = 0
    for n, (when, start, end) in enumerate(spans, 1):
        piece = text[start:end]
        key = sha(normalize(piece))
        if key in seen:
            duplicates += 1
        seen.add(key)
        if when > today:
            future += 1
        elif when < cutoff:
            older += 1
            month = when.isoformat()[:7]
            months[month] = months.get(month, 0) + 1
        else:
            recent += 1
            dates.setdefault(when.isoformat(), []).append(n)
    return dict(
        first_retained_day=cutoff.isoformat(),
        date_sections=len(spans),
        older_sections=older,
        recent_sections=recent,
        future_sections=future,
        older_months=months,
        exact_duplicate_candidates=duplicates,
        recent_calendar_sha256=sha(json.dumps(dates, sort_keys=True, separators=(",", ":"))),
        over_target=max(units(text) - ACTIVE_LIMIT, 0),
    )


def field(value):
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value.splitlines()) != 1
        or any(unicodedata.category(c) in {"Cc", "Cf", "Zl", "Zp"} for c in value)
    ):
        raise ValueError("invalid or multiline field")
    return value.strip()


def entry_text(event, today, actor):
    """Serialize only a classified, attributable, consequential company choice."""
    if (
        event.get("kind") != "founder_decision"
        or event.get("visibility") != "company"
        or event.get("consequential") is not True
        or event.get("founder") != actor
    ):
        raise ValueError("out of capture scope")
    actor = field(actor)
    when = date.fromisoformat(event["date"])
    if not today - timedelta(days=30) <= when <= today:
        raise ValueError("outside active window")
    title, decision, scope, origin = [
        field(event[k]) for k in ("title", "decision", "scope", "source")
    ]
    if RECEIPT.match(normalize(title)) or RECEIPT.match(normalize(decision)):
        raise ValueError("operational receipt")
    value = (
        f"{when.isoformat()}. {title}\nDecision. {decision}\nScope. {scope}\n"
        f"Source. {actor} • {origin}\n"
    )
    if event.get("supersedes"):
        value += f"Supersedes. {field(event['supersedes'])}\n"
    return value


def capture_plan(current, event, today, actor):
    text = entry_text(event, today, actor)
    fields = text.splitlines()
    key, scope, source = map(normalize, fields[1:4])
    if not current.startswith("Decision Log\n") or not current.endswith("\n"):
        raise ValueError("expected native Decision Log")
    start = current.index("\n") + 1
    if current[start:].strip():
        spans = frames(current)
        # Keep archive links and instructions in the undated preamble. Moving
        # them into a new decision changes its scope and prevents retirement.
        start = spans[0][1]
        for _, a, b in spans:
            chunk = current[a:b]
            lines = {normalize(line) for line in chunk.splitlines()}
            if key in lines and scope in lines:
                if {line for line in lines if line.startswith("supersedes. ")} != {
                    normalize(line) for line in fields[4:]
                }:
                    raise ValueError("conflicting scope change")
                return None
            if source in lines or normalize(event["decision"]) in normalize(chunk):
                raise ValueError("existing source or clause requires reconciliation")
    # Enforce the same size as the weekly Drive plain-text export. The
    # required final Docs newline is omitted and internal breaks are CRLF.
    projected = units(current) + units(text) + current.count("\n") + text.count("\n") - 2
    if projected > ACTIVE_LIMIT:
        raise ValueError("archive before capture")
    return start, start, text


class UnsupportedList(ValueError):
    """Exported numbering is not part of a native text run."""


def native_body(doc, expected_id, *, editable=True, require_title=True):
    """Refuse unsupported containers before creating a write request."""
    if doc.get("documentId") != expected_id or (editable and not doc.get("revisionId")):
        raise ValueError("missing native revision")
    tabs = doc.get("tabs", [])
    if len(tabs) != 1 or tabs[0].get("childTabs"):
        raise ValueError("expected one leaf tab")
    tab = tabs[0]
    tab_id = tab["tabProperties"]["tabId"]
    if not isinstance(tab_id, str) or not tab_id.strip():
        raise ValueError("missing tab identity")
    parts = []
    offset = 1
    for part in tab["documentTab"]["body"]["content"]:
        if "sectionBreak" in part and not parts and part.get("endIndex") == 1:
            continue
        if "paragraph" not in part or part.get("startIndex") != offset:
            raise ValueError("non-contiguous native body")
        if "bullet" in part["paragraph"]:
            raise UnsupportedList("list paragraph requires review")
        for el in part["paragraph"]["elements"]:
            if "textRun" not in el or any(k.startswith("suggested") for k in el):
                raise ValueError("unsupported content or pending suggestions")
            t = el["textRun"]
            if t.get("suggestedInsertionIds") or t.get("suggestedDeletionIds"):
                raise ValueError("pending suggestions")
            parts.append(t["content"])
            offset += units(t["content"])
        if part["endIndex"] != offset:
            raise ValueError("native offset mismatch")
    body = "".join(parts)
    if (require_title and not body.startswith("Decision Log\n")) or not body.endswith("\n"):
        raise ValueError("invalid body")
    return tab_id, body


def rotation_plan(current, archive, archive_id, rules, today):
    """Only retire whole, previously preserved entries of the native writer.

    A date hit, a topical similarity, a generic pointer or a stale snapshot
    cannot qualify a legacy section. Preserve all ambiguous content.
    """
    if archive != current or not re.fullmatch(r"[A-Za-z0-9_-]+", archive_id):
        raise ValueError("rollback snapshot is not the exact preimage")
    changes = []
    cutoff = today - timedelta(days=30)
    references = set(rules.splitlines())
    spans = frames(current)
    for when, a, b in spans:
        if when >= cutoff:
            continue
        block = current[a:b]
        lines = block.splitlines()
        if (
            len(lines) not in (4, 5)
            or not lines[0].startswith(when.isoformat() + ". ")
            or not all(
                line.startswith(prefix) and line[len(prefix) :].strip()
                for line, prefix in zip(
                    lines[1:], ("Decision. ", "Scope. ", "Source. ", "Supersedes. ")
                )
            )
            or " • " not in lines[3]
        ):
            continue
        # The dated, verbatim standing clause and its exact archived entry
        # must already be present together in the current Rulebook.
        reference = " ".join(lines) + f" https://docs.google.com/document/d/{archive_id}/edit"
        if reference not in references:
            continue
        changes.append((a, b, ""))
    if changes and len(changes) == len(spans):
        raise ValueError("would leave no dated entry")
    return changes


def _request(api, method, url, body=None):
    payload = {"method": method, "url": url}
    if body is not None:
        payload["body"] = body
    r = api(payload)
    if r.get("status") != 200 or r.get("truncated") or not isinstance(r.get("response"), str):
        raise ProviderFailure(r.get("status"))
    return json.loads(r["response"])


def _native(api, doc_id, *, require_title=True, guard_index=False, include_document=False):
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", doc_id):
        raise ValueError("invalid source")
    url = "https://docs.googleapis.com/v1/documents/" + doc_id
    d = _request(api, "GET", url + "?includeTabsContent=true")
    tab, current = native_body(d, doc_id, require_title=require_title)
    if guard_index and _linked_rows(d["tabs"][0], doc_id):
        raise ValueError("linked entries require owner index binding")
    result = (url, d["revisionId"], tab, current)
    return (*result, d) if include_document else result


class Unconfirmed(RuntimeError):
    def __init__(self, reason, status):
        super().__init__(reason)
        self.status = status


def _commit(api, doc_id, snapshot, changes):
    url, rev, tab, before = snapshot
    if not changes:
        return {"outcome": "unchanged", "live_mutations": 0, "digest": sha(before)}
    requests = []
    after = before
    # Docs owns the final paragraph newline. For a tail removal retain the
    # preceding paragraph break as that newline, then verify the full result.
    merged = []
    for a, b, text in sorted(changes):
        if merged and not text and not merged[-1][2] and merged[-1][1] == a:
            merged[-1] = (merged[-1][0], b, "")
        else:
            merged.append((a, b, text))
    guard = len(before)
    for a, b, text in reversed(merged):
        if not len("Decision Log\n") <= a <= b <= guard or before[a - 1] != "\n":
            raise ValueError("overlap or preamble change")
        if b == len(before) and a != b:
            if text:
                raise ValueError('unexpected tail edit')
            a -= 1
            b -= 1
        lo, hi = 1 + units(before[:a]), 1 + units(before[:b])
        if b > a:
            requests.append(
                {"deleteContentRange": {"range": {"tabId": tab, "startIndex": lo, "endIndex": hi}}}
            )
        if text:
            requests.append({"insertText": {"location": {"tabId": tab, "index": lo}, "text": text}})
        after = after[:a] + text + after[b:]
        guard = a
    if not requests or after == before:
        return {"outcome": "unchanged", "live_mutations": 0, "digest": sha(before)}
    result = None
    provider_status = None
    try:
        result = _request(
            api,
            "POST",
            url + ":batchUpdate",
            {"requests": requests, "writeControl": {"requiredRevisionId": rev}},
        )
    except ProviderFailure as exc:
        provider_status = exc.status
    except Exception:
        # A lost reply can follow a successful write. Never replay it.
        pass
    try:
        _, new_rev, new_tab, observed = _native(api, doc_id)
    except Exception:
        raise Unconfirmed(
            "unknown write outcome: reconcile before retry", provider_status
        ) from None
    if (
        observed != after
        or new_tab != tab
        or new_rev == rev
        or (
            result is not None
            and result.get("writeControl", {}).get("requiredRevisionId") != new_rev
        )
    ):
        raise Unconfirmed("write not confirmed: reconcile before retry", provider_status)
    return {
        "outcome": "readback" if result is not None else "reconciled",
        "live_mutations": 1,
        "digest": sha(after),
    }


def _export(api, doc_id):
    response = api({"method": "GET", "url": DRIVE + doc_id + "/export?mimeType=text%2Fplain"})
    if (
        response.get("status") != 200
        or response.get("truncated")
        or not isinstance(response.get("response"), str)
    ):
        raise ProviderFailure(response.get("status"))
    return response["response"].removeprefix("\ufeff")


def _same_body(body, export):
    return export.replace("\r\n", "\n") == body[:-1]


def _exact_once(body, entry):
    # A quoted, partial or interleaved entry is not a standalone decision.
    source = normalize(entry.splitlines()[3])
    return (
        body.count(entry) == 1
        and sum(normalize(line) == source for line in body.splitlines()) == 1
        and sum(body[a:b] == entry for _, a, b in frames(body)) == 1
    )


def capture(
    api, doc_id, expected_revision, event, today, actor, *, recovery=None, check_only=False
):
    """Use the authorized writer's existing source receipt. No secondary queue.

    read(key) returns the current item or None. replace(key, old, new) must
    compare-and-set that same owner's durable item. Read after every transition.
    A missing adapter or unavailable receipt stops the write. Only a new owner
    authorization can release an uncertain attempt that is absent on readback.
    """
    entry = entry_text(event, today, actor)
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", doc_id):
        raise ValueError("invalid source")
    owner = recovery if recovery is not None else getattr(api, "recovery", None)
    if owner is None:
        raise ValueError("retain source with existing owner before capture")
    if owner.document_id != doc_id:
        raise ValueError("wrong owner document")
    key = sha(normalize(event["source"]))
    item = owner.read(key)
    binding = dict(document=doc_id, entry=entry, tab=field(owner.tab_id))
    if item is not None and (
        not isinstance(item, dict) or any(item.get(k) != v for k, v in binding.items())
    ):
        raise ValueError("existing source requires reconciliation")
    previous = item.get("state") if item is not None else None
    if item is not None and previous not in {
        "pending",
        "authorized_retry",
        "local_hold",
        "attempting",
        "unconfirmed",
        "verified",
        "needs_reconciliation",
    }:
        raise ValueError("unknown recovery state")
    measured = None

    def record(state, **evidence):
        nonlocal item
        if check_only:
            return
        updated = dict(item or {}, **binding, state=state, capacity=measured, **evidence)
        if updated != item:
            owner.replace(key, item, updated)
            if owner.read(key) != updated:
                raise RuntimeError("owner receipt unconfirmed: reconcile before retry")
            item = updated

    if item is None:
        if check_only:
            raise ValueError("missing owner receipt")
        record("pending")
    guarded = previous not in (None, "pending", "local_hold", "authorized_retry")
    try:
        pin = getattr(owner, "index_pin", None)
        if pin is not None and (
            not isinstance(pin, (tuple, list))
            or len(pin) != 3
            or not all(isinstance(v, str) and v for v in pin)
        ):
            raise ValueError("invalid owner index pin")
        snapshot = _native(api, doc_id, require_title=False, guard_index=pin is None)
        _, rev, tab, body = snapshot
        if tab != binding["tab"]:
            raise ValueError("changed tab")
        export = _export(api, doc_id)
        measured = capacity(body, units(export), entry)
        if not _same_body(body, export):
            raise ValueError("native/export difference")
        if rev != expected_revision:
            raise ValueError("changed_during_read")
        if not body.startswith("Decision Log\n"):
            raise ValueError("invalid body")
        if pin is not None:
            proposal = _index_capture(api, doc_id, snapshot, tuple(pin), entry, today)
            if not guarded or (
                previous == "needs_reconciliation"
                and item.get("index", {}).get("action") == "preserve_original_with_owner"
            ):
                record("needs_reconciliation", index=proposal)
            return dict(
                outcome="held_for_owner", index=proposal, live_mutations=0, capacity=measured
            )
        # Existing entries still need verification even if the log is full.
        plan = capture_plan(body, event, today, actor)
        if plan is None:
            if _exact_once(body, entry):
                if _native(api, doc_id) != snapshot:
                    raise ValueError("changed_during_read")
                record("verified", digest=sha(body))
                return dict(
                    outcome="verified_existing",
                    digest=sha(body),
                    live_mutations=0,
                    capacity=measured,
                )
            if not guarded:
                record("needs_reconciliation")
            return dict(outcome="needs_reconciliation", live_mutations=0, capacity=measured)
        if previous == "verified":
            raise ValueError("verified entry no longer present")
        if check_only or guarded:
            return dict(outcome="held_for_owner", live_mutations=0, capacity=measured)
        if measured["capacity_hold"]:
            raise ValueError("archive before capture")
        a, b, _ = plan
        if not _exact_once(body[:a] + entry + body[b:], entry):
            raise ValueError("ambiguous entry")
    except (ValueError, KeyError, TypeError, OSError) as exc:
        if not guarded:
            record(
                "local_hold",
                provider_status=getattr(exc, "status", None),
                reason="list_paragraph"
                if isinstance(exc, UnsupportedList)
                else "provider_read"
                if isinstance(exc, ProviderFailure)
                else "capacity"
                if measured and measured["capacity_hold"]
                else "local_validation",
            )
        raise

    # If killed between the POST and its reply, the next call is read-only.
    record("attempting", preimage=sha(body))
    try:
        result = _commit(api, doc_id, snapshot, [plan])
        export = _export(api, doc_id)
        verified = _native(api, doc_id)
        _, new_rev, new_tab, observed = verified
        if not _same_body(observed, export) and sha(observed) == result["digest"]:
            # Exports can lag the committed revision. Refresh only the reads.
            export = _export(api, doc_id)
            if _native(api, doc_id) != verified:
                raise Unconfirmed("changed_during_read", None)
        if (
            new_tab != tab
            or new_rev == rev
            or sha(observed) != result["digest"]
            or not _same_body(observed, export)
            or not _exact_once(observed, entry)
        ):
            raise Unconfirmed("reconcile before retry", None)
    except Exception as exc:
        status = getattr(exc, "status", None)
        record("unconfirmed", provider_status=status, preimage=sha(body))
        raise Unconfirmed("write not confirmed: reconcile before retry", status) from None
    record("verified", digest=result["digest"])
    return dict(result, capacity=measured)


def retire_preserved(api, doc_id, archive_id, rules_id, pins, today, *, apply=False):
    """Use the existing job's reviewed snapshot, never dates alone.

    The weekly owner supplies the preimage, rules and locked archive pins
    after independent acceptance. The default path makes no changes.
    """
    if len({doc_id, archive_id, rules_id}) != 3 or not all(
        re.fullmatch(r"[a-zA-Z0-9_-]+", v) for v in (doc_id, archive_id, rules_id)
    ):
        raise ValueError("invalid source set")

    def frozen(fid, locked=False):
        info = _request(
            api,
            "GET",
            DRIVE
            + fid
            + "?supportsAllDrives=true&fields=id,version,trashed,mimeType,contentRestrictions(readOnly)",
        )
        if (
            info.get("id") != fid
            or info.get("trashed") is not False
            or info.get("mimeType") != "application/vnd.google-apps.document"
            or not info.get("version")
            or pins[fid]["version"] != info["version"]
        ):
            raise ValueError("changed_during_read")
        if locked and not any(
            c.get("readOnly") is True for c in info.get("contentRestrictions", [])
        ):
            raise ValueError("archive is editable")

    for fid in (doc_id, archive_id, rules_id):
        frozen(fid, fid == archive_id)
    snapshot = _native(api, doc_id)
    archive, rules = [
        _request(
            api,
            "GET",
            "https://docs.googleapis.com/v1/documents/" + fid + "?includeTabsContent=true",
        )
        for fid in (archive_id, rules_id)
    ]
    # A read-only copy can legitimately omit the caller's edit revision.
    frozen_text = native_body(archive, archive_id, editable=False)[1]
    rule_text = native_body(rules, rules_id, editable=False, require_title=False)[1]
    for fid, t in zip((doc_id, archive_id, rules_id), (snapshot[3], frozen_text, rule_text)):
        if sha(t) != pins[fid]["native_sha256"]:
            raise ValueError("digest mismatch")
    edits = rotation_plan(snapshot[3], frozen_text, archive_id, rule_text, today)
    for fid in (archive_id, rules_id, doc_id):
        frozen(fid, fid == archive_id)
    if not apply:
        return {"eligible": len(edits), "live_mutations": 0}
    return _commit(api, doc_id, snapshot, edits)


def _doc(api, fid):
    return _request(
        api, "GET", "https://docs.googleapis.com/v1/documents/" + fid + "?includeTabsContent=true"
    )


def _linked_rows(tab, doc_id):
    # A policy citation inside a full entry is not an index. Require a
    # self-contained dated row linked throughout to a different document.
    rows = [p["paragraph"] for p in tab["documentTab"]["body"]["content"] if "paragraph" in p]
    following = ""
    for p in reversed(rows):
        runs = [e["textRun"] for e in p["elements"]]
        text = "".join(t["content"] for t in runs).strip()
        if not text:
            continue
        if day(text) and (not following or day(following) or _GROUP.fullmatch(following)):
            urls = {
                r.get("textStyle", {}).get("link", {}).get("url", "")
                for r in runs
                if r["content"].strip()
            }
            if len(urls) == 1:
                match = re.fullmatch(
                    r"https://docs\.google\.com/document/d/([\w-]+)/edit(?:\?tab=[\w.-]+)?#heading=[\w.-]+",
                    urls.pop(),
                )
                if match and match[1] != doc_id:
                    return True
        following = text
    return False


def _link_spans(tab):
    # Compare relative UTF-16 positions in identical, aligned paragraphs.
    lines = []
    links = {}
    for part in tab["documentTab"]["body"]["content"]:
        if "paragraph" not in part:
            continue
        cursor = 0
        spans = []
        text = []
        for element in part["paragraph"]["elements"]:
            run = element["textRun"]
            text.append(run["content"])
            end = cursor + units(run["content"])
            link = run.get("textStyle", {}).get("link")
            if link is not None:
                if spans and spans[-1][1:] == [cursor, link]:
                    spans[-1][1] = end
                else:
                    spans.append([cursor, end, link])
            cursor = end
        if spans:
            links[len(lines)] = spans
        lines.append("".join(text))
    return lines, links


def _compare_links(before, after):
    a, old = _link_spans(before)
    b, new = _link_spans(after)
    mapped = {}
    for i, j, size in SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
        for n in range(size):
            if i + n in old:
                mapped[j + n] = old[i + n]
    return sum(map(len, old.values())), len(mapped) == len(old) and mapped == new


def _paragraphs(tab):
    """Keep native links separate from visible text. Coalesce adjacent styled runs only."""
    for part in tab["documentTab"]["body"]["content"]:
        if "paragraph" not in part:
            continue
        p = part["paragraph"]
        pieces = []
        links = []
        previous = None
        for element in p["elements"]:
            run = element["textRun"]
            link = run.get("textStyle", {}).get("link")
            pieces.append(run["content"])
            if link is not None and run["content"].strip() and link != previous:
                links.append(link)
            previous = link
        yield "".join(pieces), p.get("paragraphStyle", {}).get("headingId"), links


class IndexHold(ValueError):
    def __init__(self, reason, **evidence):
        super().__init__(reason)
        self.evidence = dict(reason=reason, **evidence)


def _location(api, fid, location):
    """Check snapshot ancestry only. This never assigns a custodian or destination."""
    folder, parent, drive = location
    if len(set((fid, *location))) != 4 or not all(
        re.fullmatch(r"[a-zA-Z0-9_-]+", x) for x in location
    ):
        raise IndexHold("invalid_snapshot_location")
    observed = []
    for item, container in ((fid, folder), (folder, parent), (parent, drive)):
        data = _request(
            api,
            "GET",
            DRIVE
            + item
            + "?supportsAllDrives=true&fields=id,parents,driveId,trashed,mimeType,version",
        )
        kind = "document" if item == fid else "folder"
        if (
            data.get("id") != item
            or data.get("trashed") is not False
            or data.get("driveId") != drive
            or data.get("parents") != [container]
            or data.get("mimeType") != "application/vnd.google-apps." + kind
        ):
            raise IndexHold("snapshot_location_changed")
        observed.append(data.get("version"))
    if not all(isinstance(v, str) and v.isdecimal() for v in observed):
        raise IndexHold("snapshot_location_unverified")
    return observed


def _held_paragraph(text, number, digest):
    paragraphs = (line for line in text.splitlines() if line.strip())
    line = next((line for i, line in enumerate(paragraphs, 1) if i == number), None)
    return line is not None and sha(line) == digest


def _locked_index_source(api, pin):
    fid, version, digest = pin
    if (
        not re.fullmatch(r"[a-zA-Z0-9_-]+", fid)
        or not version.isdecimal()
        or not re.fullmatch(r"[a-f0-9]{64}", digest)
    ):
        raise ValueError("bad index pin")

    def check():
        data = _request(
            api,
            "GET",
            DRIVE
            + fid
            + "?supportsAllDrives=true&fields=id,version,trashed,mimeType,contentRestrictions(readOnly)",
        )
        if (
            data.get("id") != fid
            or data.get("trashed") is not False
            or data.get("mimeType") != "application/vnd.google-apps.document"
            or not any(x.get("readOnly") is True for x in data.get("contentRestrictions", []))
        ):
            raise IndexHold("archive_identity_or_lock_changed")
        observed = data.get("version")
        if not isinstance(observed, str) or not re.fullmatch(r"[0-9]+", observed):
            raise IndexHold("archive_version_unavailable")
        if observed != version:
            raise IndexHold(
                "archive_file_version_changed",
                expected_version=version,
                observed_version=observed,
                next_action="reconcile_version_with_owner",
            )

    check()
    doc = _doc(api, fid)
    tab_id, body = native_body(doc, fid, editable=False)
    exported = _export(api, fid)
    check()
    if sha(exported) != digest or not _same_body(body, exported):
        raise IndexHold("unverified_searchable_archive")
    if not re.fullmatch(r"[\w.-]+", tab_id):
        raise ValueError("bad archive tab")
    return doc["tabs"][0], exported


_EMBEDDED = re.compile(r"(?<=\w)(?:" + "|".join(MONTHS) + r") \d{1,2}, 20\d\d\. \S")
_GROUP = re.compile(
    r"^(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday), (?:"
    + "|".join(MONTHS)
    + r") \d{1,2}$"
)


def _source_sections(tab, fid):
    # Include even noncanonical dated paragraphs as review candidates. A day
    # boundary supplies an address only, never a retirement or authority decision.
    rows = list(_paragraphs(tab))
    headings = [h for _, h, _ in rows if h]
    if len(set(headings)) != len(headings):
        raise ValueError("ambiguous archive headings")
    offsets = boundaries([t for t, _, _ in rows])
    exported = boundaries([t.replace("\n", "\r\n") for t, _, _ in rows])
    exported[-1] -= 2
    dates = [i for i, (t, _, _) in enumerate(rows) if day(t)]
    if not dates:
        raise ValueError("no dated source")
    base = f"https://docs.google.com/document/d/{fid}/edit"

    def section(i, end, when):
        title, h, _ = rows[i]
        body = "".join(t for t, _, _ in rows[i:end])
        if h and not re.fullmatch(r"[\w.-]+", h):
            raise ValueError("bad archive heading")
        return dict(
            date=when.isoformat(),
            heading=h,
            url=f"{base}?tab={tab['tabProperties']['tabId']}#heading={h}" if h else None,
            native_range=[offsets[i] + 1, offsets[end] + 1],
            export_range=[exported[i], exported[end]],
            digest=sha(body),
            review_boundary=not bool(ENTRY.match(title)),
            supersession_review=bool(
                re.search(r"\b(?:supersed\w*|replac\w*|overrid\w*|rescind\w*)\b", body, re.I)
            ),
        )

    for i, end in zip(dates, dates[1:] + [len(rows)]):
        when = day(rows[i][0])
        parent = section(i, end, when)
        yield parent
        # An inserted heading may interrupt a sentence. Keep the entire
        # enclosing span intact. Its marker points into that same context.
        for j in range(i + 1, end):
            text, heading, _ = rows[j]
            match = _EMBEDDED.search(text)
            short = text.startswith(f"{MONTHS[when.month - 1]} {when.day} clarification")
            if not (match or short):
                continue
            start = match.start() if match else 0
            point = section(j, end, day(text[start:]) if match else when)
            point.update(
                marker_index=offsets[j] + 1 + units(text[:start]),
                context_range=parent["native_range"],
                review_boundary=True,
            )
            yield point


def _review_tab(doc, fid, tab_id):
    # Do not concatenate sibling tabs or silently use tab zero.
    def walk(tabs):
        for node in tabs:
            yield node
            yield from walk(node.get("childTabs", []))

    selected = [t for t in walk(doc["tabs"]) if t["tabProperties"]["tabId"] == tab_id]
    if len(selected) != 1:
        raise ValueError("index tab missing or ambiguous")
    tab = selected[0]
    _, body = native_body(
        dict(documentId=doc["documentId"], tabs=[tab]), fid, editable=False, require_title=False
    )
    return tab, body


def _target(link, fid, tab):
    base = f"https://docs.google.com/document/d/{fid}/edit"
    url = link.get("url", "")
    if not isinstance(url, str):
        return None
    prefix, _, h = url.partition("#heading=")
    if prefix not in (base, base + "?tab=" + tab) or not re.fullmatch(r"[\w.-]+", h):
        return None
    return h


def _index_report(source, pin, draft, today, current, *, details=False):
    archive, frozen = source
    tab, body = draft
    fid, version, digest = pin
    archive_tab = archive["tabProperties"]["tabId"]
    floor = today - timedelta(days=30)
    entries = list(_source_sections(archive, fid))
    recent = [s for s in entries if floor <= date.fromisoformat(s["date"]) <= today]
    known = {s["heading"]: s for s in entries if s["heading"]}
    refs = {}
    flags = []
    rows = list(_paragraphs(tab))
    for n, (line, label, links) in enumerate(rows, 1):
        if not line.strip():
            continue
        when = day(line)
        targets = [_target(x, fid, archive_tab) for x in links]
        if not refs and not any(targets):
            # A cover count and document navigation are not decisions.
            if (
                when
                and re.fullmatch(r".+?\s+•\s+Review copy\s+•\s+\d+ linked entries", line.strip())
                and not links
            ):
                continue
            if (
                not when
                and len(links) == 1
                and re.fullmatch(
                    r"https://docs\.google\.com/document/d/[\w-]+/edit(?:\?tab=[\w.-]+)?",
                    links[0].get("url", ""),
                )
            ):
                continue
        if not when and not links:
            if label and _GROUP.fullmatch(line.strip()):
                continue
            if refs:
                flags.append([n, "unclassified_index_text"])
            continue
        if len(targets) != 1 or targets[0] not in known:
            flags.append([n, "missing_or_invalid_target" if len(targets) < 2 else "multiple_links"])
            continue
        h = targets[0]
        date_value = known[h]["date"]
        if (
            not when
            or when.isoformat() != date_value
            or not line[DATE.match(line).end() :].strip(" .,:-•\n")
        ):
            flags.append([n, "verify_date_and_decision"])
            continue
        if not floor <= when <= today:
            flags.append([n, "preserve_authority_before_window_change"])
        refs.setdefault(h, []).append(n)
    counts = Counter(s["digest"] for s in entries)
    for s in recent:
        matches = refs.get(s["heading"], [])
        s["rows"] = matches
        s["row_digests"] = [sha(rows[n - 1][0]) for n in matches]
        s["repeat_source"] = counts[s["digest"]] > 1
        s["action"] = (
            "restore_anchor"
            if not s["heading"]
            else "review_missing"
            if not matches
            else "review_duplicate"
            if len(matches) > 1
            else "review_boundary"
            if s["review_boundary"]
            else "keep_link"
        )
    missing = [s for s in recent if not s["rows"]]
    duplicates = [s for s in recent if len(s["rows"]) > 1]
    delta = list(changes(frozen, current))
    # Compare in the coordinate system of the pinned export. An insertion
    # exactly between clauses marks both neighbors for review.
    edits = [edit["archive_range"] for edit in delta]
    for s in entries:
        a, b = s["export_range"]
        s["source_changed"] = any(
            left < b and right > a or left == right and a <= left <= b for left, right in edits
        )
        if s["source_changed"] and s.get("action") == "keep_link":
            s["action"] = "review_changed_source"
    index_units = units(body[:-1].replace("\n", "\r\n"))
    result = dict(
        archive_version=version,
        archive_sha256=digest,
        first_retained_day=floor.isoformat(),
        recent_candidates=len(recent),
        older_review=sum(date.fromisoformat(s["date"]) < floor for s in entries),
        future_review=sum(date.fromisoformat(s["date"]) > today for s in entries),
        boundary_review=sum(s["review_boundary"] for s in recent),
        interleaved_review=sum("context_range" in s for s in recent),
        supersession_review=sum(s["supersession_review"] for s in recent),
        repeat_source_review=sum(s["repeat_source"] for s in recent),
        missing=len(missing),
        duplicate_targets=len(duplicates),
        matched_once=len(recent) - len(missing) - len(duplicates),
        row_exceptions=len(flags),
        examples=flags[:8],
        index_native_units=units(body),
        index_export_estimate=index_units,
        index_over_target=index_units > ACTIVE_LIMIT,
        source_export_units=units(frozen),
        source_delta_count=len(delta),
        changed_sections=sum(s["source_changed"] for s in entries),
        changed_recent=sum(s["source_changed"] for s in recent),
        source_delta=delta if details else delta[:8],
        index_sha256=sha(json.dumps(rows, sort_keys=True)),
        coverage_sha256=sha(json.dumps(recent, sort_keys=True)),
        next_action="review_delta_with_source_owner" if delta else "review_links_and_authority",
        cutover_authorized=False,
        live_mutations=0,
    )
    if details:
        result.update(
            candidates=recent,
            row_findings=flags,
            older_changes=[
                s for s in entries if s["source_changed"] and date.fromisoformat(s["date"]) < floor
            ],
        )
    return result


def _index_capture(api, doc_id, snapshot, pin, entry, today):
    """Return a proposal to the same receipt. Never write either document or settle by link."""
    if pin[0] == doc_id:
        raise ValueError("cannot self-archive")
    archive, _ = _locked_index_source(api, pin)
    native = "".join(t for t, _, _ in _paragraphs(archive))
    matches = [s for s in _source_sections(archive, pin[0]) if s["digest"] == sha(entry)]
    d = _doc(api, doc_id)
    tab, body = native_body(d, doc_id)
    if (d["revisionId"], tab, body) != snapshot[1:]:
        raise ValueError("changed_during_read")
    source_line = normalize(entry.splitlines()[3])

    def has_source(text):
        return any(normalize(line) == source_line for line in text.splitlines())

    if not matches:
        return dict(
            action="reconcile_existing"
            if has_source(native) or has_source(body)
            else "preserve_original_with_owner"
        )
    if len(matches) != 1 or not matches[0]["url"] or not _exact_once(native, entry):
        raise ValueError("ambiguous preserved source")
    original = matches[0]
    references = [
        line
        for line, _, links in _paragraphs(d["tabs"][0])
        for link in links
        if _target(link, pin[0], archive["tabProperties"]["tabId"]) == original["heading"]
    ]
    held = bool(references or has_source(body))
    return dict(
        action="reconcile_existing" if held else "review_link",
        url=original["url"],
        source_sha256=original["digest"],
        native_range=original["native_range"],
        export_range=original["export_range"],
        archive_version=pin[1],
        link_count=len(references),
        as_of=today.isoformat(),
    )


class VersionDrift(ValueError):
    def __init__(self, labels):
        super().__init__("changed_during_read")
        self.labels = labels


def weekly(
    api,
    archive_id,
    expected,
    today,
    log_id,
    rulebook_id,
    review_id,
    *,
    retire=False,
    preview=False,
    held_sources=(),
    index_pin=None,
    index_tab=None,
    index_details=False,
    snapshot_location=None,
    held_paragraph=None,
):
    """Read each complete export between two matching source-version sets."""
    if (index_pin is not None or index_tab is not None or index_details) and (
        not index_pin
        or len(index_pin) != 3
        or not index_tab
        or preview
        or retire
        or index_pin[0] in (log_id, archive_id, rulebook_id, review_id)
    ):
        raise ValueError("index check requires independent pinned read-only sources")
    if (snapshot_location or held_paragraph) and not index_pin:
        raise ValueError("source evidence requires pinned index inspection")
    if held_paragraph and (
        len(held_paragraph) != 3
        or not re.fullmatch(r"[1-9][0-9]{0,7}", held_paragraph[0])
        or not all(re.fullmatch(r"[0-9a-f]{64}", h) for h in held_paragraph[1:])
        or held_paragraph[1] == held_paragraph[2]
    ):
        raise ValueError("invalid held replacement")
    if held_sources and (retire or preview):
        raise ValueError("held source inspection is read-only")
    if preview and retire:
        raise ValueError("preview is read-only")
    targets = (log_id, archive_id, rulebook_id, review_id)
    if (
        any(not re.fullmatch(r"[a-zA-Z0-9_-]+", key) for key in targets)
        or len(set(targets)) != len(targets)
        or not re.fullmatch(r"[a-f0-9]{64}", expected)
    ):
        raise ValueError("invalid archive pin")

    def read(fid, suffix):
        result = api({"method": "GET", "url": DRIVE + fid + suffix})
        if (
            result.get("status") != 200
            or result.get("truncated")
            or not isinstance(result.get("response"), str)
        ):
            raise ValueError("incomplete Drive read")
        return result["response"]

    def versions():
        pins = {}
        for fid in targets:
            info = json.loads(
                read(fid, "?supportsAllDrives=true&fields=id,version,trashed,mimeType")
            )
            if (
                info.get("id") != fid
                or info.get("trashed") is not False
                or info.get("mimeType") != "application/vnd.google-apps.document"
                or not info.get("version")
            ):
                raise ValueError("wrong or unavailable source")
            pins[fid] = info["version"]
        return pins

    start = versions()
    current, frozen, rules, review = [
        read(fid, "/export?mimeType=text%2Fplain").removeprefix("\ufeff") for fid in targets
    ]
    # Native indices and Drive exports use different line endings. Do not
    # infer one from the other or allow the inspection view to become a writer.
    try:
        _, _, _, live, live_doc = _native(api, log_id, require_title=False, include_document=True)
    except Exception as exc:
        # A version-stable Drive export still supplies an independent signal.
        # Never substitute its size for native indices or allow retirement.
        native_reason = (
            "list_paragraph" if isinstance(exc, UnsupportedList) else "native_unavailable"
        )
        live = None
    index_result = None
    if index_pin and live is not None:
        provenance = {}
        if held_paragraph:
            n, before, after = held_paragraph
            # The position belongs to the immutable original. New captures
            # shift the live paragraph, so require a unique exact fingerprint.
            lines = (line for line in live.splitlines() if line.strip())
            matches = [i for i, line in enumerate(lines, 1) if sha(line) == after]
            provenance["replacement"] = dict(
                paragraph=int(n),
                live_matches=len(matches) == 1,
                live_occurrences=len(matches),
                live_paragraph=matches[0] if len(matches) == 1 else None,
                locked_matches=None,
                next_action="preserve_both_and_review_exceptions",
            )
        try:
            if snapshot_location:
                observed = _location(api, index_pin[0], snapshot_location)
                provenance["snapshot_location_verified"] = False
                provenance["continuing_custody_verified"] = False
            source = _locked_index_source(api, index_pin)
            if snapshot_location:
                if observed[0] != index_pin[1] or observed != _location(
                    api, index_pin[0], snapshot_location
                ):
                    raise IndexHold("snapshot_location_changed")
                provenance["snapshot_location_verified"] = True
            if held_paragraph:
                replacement = provenance["replacement"]
                replacement["locked_matches"] = _held_paragraph(source[1], int(n), before)
            draft = _review_tab(_doc(api, review_id), review_id, index_tab)
            index_result = _index_report(
                source, index_pin, draft, today, current, details=index_details
            )

            count, same = _compare_links(source[0], live_doc["tabs"][0])
            index_result["original_link_count"] = count
            index_result["original_links_match"] = same
            if not same and not index_result["source_delta_count"]:
                index_result["next_action"] = "review_original_link_changes"
        except Exception as exc:
            # Never print provider text or drop the independent capacity warning.
            index_result = {
                "error": "verify_locked_source_and_index_tab",
                "cutover_authorized": False,
                "live_mutations": 0,
            }
            if isinstance(exc, IndexHold):
                index_result.update(exc.evidence)
        index_result.update(provenance)
        if held_paragraph and "error" not in index_result:
            if not replacement["locked_matches"] or not replacement["live_matches"]:
                index_result["reason"] = "held_paragraph_changed"
            index_result.update(error="unresolved_replacement", next_action="review_both_originals")
    end = versions()
    if end != start:
        raise VersionDrift(
            [
                label
                for label, fid in zip(("live", "archive", "rulebook", "review"), targets)
                if start[fid] != end[fid]
            ]
        )
    versions_read = dict(zip(("live", "archive", "rulebook", "review"), start.values()))
    if live is None:
        measured = dict(
            native_units=None,
            native_end_index=None,
            export_units=units(current),
            high_water=units(current) >= ACTIVE_LIMIT * 9 // 10,
            capacity_hold=True,
            export_matches_body=None,
            reason=native_reason,
            next_action="restore_native_inspection",
        )
    else:
        measured = capacity(live, units(current))
        measured["export_matches_body"] = _same_body(live, current)
    # Older receipts can predate structured capture. These counts are leads
    # for the owning team only. Never release, infer absence or replay them.
    references = {
        sha(normalize(ref)): dict(
            native_mentions=live.count(ref) if live is not None else None,
            export_mentions=current.count(ref),
            action="reconcile_with_owner",
        )
        for ref in map(field, held_sources)
    }
    try:
        if sha(frozen) != expected:
            raise ValueError("archive digest mismatch")
        if live is None:
            raise ValueError("native inspection unavailable")
        report = inspect_log(current, frozen, rules, today)
    except ValueError as exc:
        held = UnsafeInspection(str(exc), measured, versions_read)
        if index_result is not None:
            held.report["index"] = index_result
        held.report["held_sources"] = references
        raise held from None
    if index_result is not None:
        report["index"] = index_result
        report["review"].append("verify_index_and_authority")
        if "error" in index_result:
            report.update(complete=False, error="index_held")
    report["capacity"] = measured
    report["held_sources"] = references
    if not measured["export_matches_body"]:
        report["review"].append("reconcile_native_export_difference")
    if measured["high_water"]:
        report["review"].append("capacity_high_water")
    if report["title_offset_utf16"] and (preview or retire):
        raise ValueError("displaced title requires review")
    if report["retention"]["exact_duplicate_candidates"]:
        report["review"].append("verify_duplicate_candidates")
    report["versions"] = versions_read
    # Pins are provenance, never proof of semantic coverage or permission to cut over.
    pins = set(review.splitlines())
    report["review_mentions_live_digest"] = report["source_sha256"] in pins
    if not report["review_mentions_live_digest"]:
        report["review"].append("review_missing_current_digest")
    if expected not in pins:
        report["review"].append("review_missing_archive_digest")
    report["maintenance_status"] = (
        "review_required" if report["review"] or references else "inspected"
    )
    if retire or preview:
        if (
            not measured["export_matches_body"]
            or current != frozen
            or not report["review_mentions_live_digest"]
        ):
            raise ValueError("requires matching reviewed preimage")

        def native_hash(value):
            return sha(value.replace("\r\n", "\n") + "\n")

        pins_by_id = {
            fid: dict(version=start[fid], native_sha256=native_hash(value))
            for fid, value in ((log_id, current), (archive_id, frozen), (rulebook_id, rules))
        }
        result = retire_preserved(
            api, log_id, archive_id, rulebook_id, pins_by_id, today, apply=retire
        )
        report["rotation"] = result
        report["live_mutations"] = result["live_mutations"]
    # Bound the returned evidence, not what is compared. A noisy diff must
    # never become an alternate way to feed the entire log to every client.
    report["changed_range_count"] = len(report["changed_ranges"])
    report["more_ranges"] = len(report["changed_ranges"]) > 12
    report["changed_ranges"] = report["changed_ranges"][:12]
    return report


def workspace_api():
    # This is the existing private job's local file, not an installable
    # dependency. Never resolve a same-named module from the checkout or PyPI.
    adapter = Path.home() / "work" / "rules-rollout-20261130" / "g.py"
    if not adapter.is_file() or adapter.resolve() != adapter:
        raise ValueError("missing or redirected weekly adapter")
    return runpy.run_path(str(adapter))["g"].google_api


def _notice(day, today, client, *, run=subprocess.run):
    """Use only the scheduled job's verified private client, never the shared alert.

    Status is authoritative across process restarts. There is no local send queue.
    A missing response after submission is uncertain, never a reason to send again.
    """
    if day != today.isoformat() or today.weekday() != 6:
        return dict(state="outside_scheduled_day", attempted=False)
    incident = "weekly-maintenance:" + day
    attempted = False

    def receipt(state):
        return dict(
            incident=incident, state=state, attempted=attempted, confirmed=state == "delivered"
        )

    def call(mode):
        # The binding is supplied only by the existing private adapter. No
        # caller-selected recipient, text, shell, executable or secret options.
        path, digest = client
        path = Path(path)
        if path.name != "factory_hook.py" or path.resolve() != path or not path.is_file():
            raise ValueError("unverified maintenance client")
        # Execute exactly the verified bytes even if the installed path is
        # replaced by a deployment between verification and dispatch.
        source = path.read_bytes()
        if hashlib.sha256(source).hexdigest() != digest:
            raise ValueError("unverified maintenance client")
        args = [sys.executable, "-I", "-B", "-", "--maintenance-" + mode, day]
        if mode == "result":
            args.append("1")
        response = run(args, input=source, capture_output=True, timeout=80, check=False)
        result = json.loads(response.stdout)
        state = result["state"]
        if (
            set(result) != {"incident", "state", "provider_id"}
            or result["incident"] != incident
            or state
            not in ("unknown", "submitted", "accepted", "delivered", "uncertain", "rejected")
            or response.returncode != (0 if state in ("accepted", "delivered") else 1)
        ):
            raise ValueError("unverified maintenance result")
        handle = result["provider_id"]
        if state in ("accepted", "delivered"):
            if not isinstance(handle, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,200}", handle):
                raise ValueError("unverified delivery reference")
        elif handle is not None:
            raise ValueError("unverified maintenance state")
        return state, handle

    try:
        if not client:
            return receipt("unbound")
        state, _ = call("status")
        if state not in ("unknown", "rejected"):
            return receipt(state)
        attempted = True
        state, handle = call("result")
        if state == "unknown":
            return receipt("uncertain")
        if state == "accepted":
            # Never downgrade a known acceptance or confuse it with delivery.
            try:
                verified, readback = call("status")
                if verified == "delivered" and handle == readback:
                    return receipt("delivered")
            except Exception:
                pass
        return receipt(state)
    except Exception:
        return receipt("uncertain" if attempted else "unavailable")


def _finish(report, scheduled_day, client, today):
    failed = report.get("complete") is False or bool(report.get("error"))
    if scheduled_day is not None:
        index = report.get("index", {})
        capacity_report = report.get("capacity", {})
        failed = (
            failed
            or not capacity_report.get("export_matches_body")
            or capacity_report.get("capacity_hold")
            or capacity_report.get("high_water")
            or report.get("live_mutations") != 0
            or set(report.get("versions", {})) != {"live", "archive", "rulebook", "review"}
            or not all(report["versions"].values())
            or not report.get("review_mentions_live_digest")
            or "review_missing_archive_digest" in report.get("review", [])
            or bool(report.get("held_sources"))
            or index.get("matched_once") != index.get("recent_candidates")
            or not index.get("recent_candidates")
            or index.get("original_links_match") is not True
            or any(
                index.get(key)
                for key in (
                    "missing",
                    "duplicate_targets",
                    "row_exceptions",
                    "index_over_target",
                    "source_delta_count",
                )
            )
        )
        if failed:
            report["maintenance_status"] = "unresolved"
            report["complete"] = False
            report["notification"] = _notice(scheduled_day, today, client)
        else:
            report["notification"] = dict(state="silent", attempted=False)
    print(json.dumps(report, sort_keys=True))
    return 1 if failed else 0


def main():
    parser = argparse.ArgumentParser(description="Weekly Decision Log check (read-only by default)")
    parser.add_argument("--archive-id", required=True)
    parser.add_argument("--archive-sha256", required=True)
    for kind in ("log", "review", "rulebook"):
        parser.add_argument("--" + kind + "-id", required=True)
    parser.add_argument(
        "--held-source",
        action="append",
        default=[],
        help="Existing receipt reference only. Count mentions without replay.",
    )
    parser.add_argument(
        "--index-source",
        nargs=3,
        metavar=("ID", "VERSION", "SHA256"),
        help="Pinned, locked searchable original",
    )
    parser.add_argument("--index-tab", help="Exact review tab, read only")
    parser.add_argument("--snapshot-location", nargs=3, metavar=("FOLDER", "PARENT", "DRIVE"))
    parser.add_argument(
        "--held-paragraph", nargs=3, metavar=("NUMBER", "BEFORE_SHA256", "AFTER_SHA256")
    )
    parser.add_argument(
        "--index-details",
        action="store_true",
        help="Include heading URLs, ranges and fingerprints without source text",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--preview-retirement",
        action="store_true",
        help="Check the locked snapshot, authority and eligibility without writing",
    )
    mode.add_argument(
        "--retire-preserved",
        action="store_true",
        help="Only after release, move exact preserved entries already carried in the Rulebook",
    )
    parser.add_argument("--scheduled-date", help="Existing Sunday job only, Central YYYY-MM-DD")
    args = parser.parse_args()
    today = datetime.now(CENTRAL).date()
    if args.scheduled_date is not None and (
        args.scheduled_date != today.isoformat()
        or today.weekday() != 6
        or not args.index_source
        or not args.index_tab
        or args.index_details
        or args.retire_preserved
        or args.preview_retirement
    ):
        parser.error("scheduled mode requires the current Sunday read-only index check")
    client = None
    # Reuse the same local Workspace adapter as the Sunday log writer.
    try:
        api = workspace_api()
        if args.scheduled_date is not None:
            client = getattr(getattr(api, "__self__", api), "private_maintenance_client", None)
        report = weekly(
            api,
            args.archive_id,
            args.archive_sha256,
            today,
            args.log_id,
            args.rulebook_id,
            args.review_id,
            retire=args.retire_preserved,
            preview=args.preview_retirement,
            held_sources=args.held_source,
            index_pin=args.index_source,
            index_tab=args.index_tab,
            index_details=args.index_details,
            snapshot_location=args.snapshot_location,
            held_paragraph=args.held_paragraph,
        )
    except VersionDrift as exc:
        report = dict(
            error="changed_during_read",
            changed=exc.labels,
            next_action="discard_and_refresh_reads",
            complete=False,
            live_mutations=0,
        )
    except UnsafeInspection as exc:
        report = exc.report
    except RuntimeError:
        report = dict(error="reconcile_before_retry", complete=False, live_mutations=None)
    except Exception as exc:
        # Do not expose provider text, account details or credentials.
        report = dict(error=type(exc).__name__, complete=False, live_mutations=0)
    return _finish(report, args.scheduled_date, client, today)


if __name__ == "__main__":
    sys.exit(main())
