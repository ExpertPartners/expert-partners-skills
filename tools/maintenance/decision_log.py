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
import sys
import unicodedata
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


def _native(api, doc_id, *, require_title=True):
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", doc_id):
        raise ValueError("invalid source")
    url = "https://docs.googleapis.com/v1/documents/" + doc_id
    d = _request(api, "GET", url + "?includeTabsContent=true")
    tab, current = native_body(d, doc_id, require_title=require_title)
    return url, d["revisionId"], tab, current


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
        snapshot = _native(api, doc_id, require_title=False)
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
):
    """Read each complete export between two matching source-version sets."""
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
        _, _, _, live = _native(api, log_id, require_title=False)
    except Exception as exc:
        # A version-stable Drive export still supplies an independent signal.
        # Never substitute its size for native indices or allow retirement.
        native_reason = (
            "list_paragraph" if isinstance(exc, UnsupportedList) else "native_unavailable"
        )
        live = None
    if versions() != start:
        raise ValueError("changed_during_read")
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
        held.report["held_sources"] = references
        raise held from None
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
    args = parser.parse_args()
    # Reuse the same local Workspace adapter as the Sunday log writer.
    try:
        report = weekly(
            workspace_api(),
            args.archive_id,
            args.archive_sha256,
            datetime.now(CENTRAL).date(),
            args.log_id,
            args.rulebook_id,
            args.review_id,
            retire=args.retire_preserved,
            preview=args.preview_retirement,
            held_sources=args.held_source,
        )
    except UnsafeInspection as exc:
        print(json.dumps(exc.report, sort_keys=True))
        return 1
    except RuntimeError:
        print(json.dumps(dict(error="reconcile_before_retry", complete=False, live_mutations=None)))
        return 1
    except Exception as exc:
        # A provider error can contain source text or account details.
        print(json.dumps(dict(error=type(exc).__name__, complete=False, live_mutations=0)))
        return 1
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
