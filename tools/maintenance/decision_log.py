"""Read-only Decision Log checks for the existing weekly log job.

No scheduler, state files, conversation access, or source deletion. The existing
founder-facing native writer handles capture. No model receives the full export.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import runpy
import sys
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


def inspect_log(current, frozen, rules, today):
    if not all(t.startswith(("Decision Log\n", "Decision Log\r\n")) for t in (current, frozen)):
        raise ValueError("unexpected title or incomplete export")
    if not rules.strip():
        raise ValueError("empty Rulebook")
    cutoff = today - timedelta(days=30)
    older = recent = unassigned = future = 0
    seen = None
    older_lines = 0
    for line in current.splitlines(keepends=True):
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
    delta = list(changes(frozen, current))
    flags = []
    if units(current) > 150000:
        flags.append("active_log_over_target")
    if recent > 150000:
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
        rulebook_units=units(rules),
        older_date_lines=older_lines,
        older_units=older,
        recent_units=recent,
        future_units=future,
        preamble_units=unassigned,
        source_sha256=sha(current),
        archive_sha256=sha(frozen),
        changed_ranges=delta,
        review=flags,
        live_mutations=0,
    )


def weekly(api, archive_id, expected, today, log_id, rulebook_id, review_id):
    """Read each complete export between two matching source-version sets."""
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
    if versions() != start:
        raise ValueError("changed_during_read")
    if sha(frozen) != expected:
        raise ValueError("archive digest mismatch")
    report = inspect_log(current, frozen, rules, today)
    report["versions"] = dict(zip(("live", "archive", "rulebook", "review"), start.values()))
    # Pins are provenance, never proof of semantic coverage or permission to cut over.
    pins = set(review.splitlines())
    report["review_mentions_live_digest"] = report["source_sha256"] in pins
    if not report["review_mentions_live_digest"]:
        report["review"].append("review_missing_current_digest")
    if expected not in pins:
        report["review"].append("review_missing_archive_digest")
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
    parser = argparse.ArgumentParser(description="Read-only weekly Decision Log check")
    parser.add_argument("--archive-id", required=True)
    parser.add_argument("--archive-sha256", required=True)
    for kind in ("log", "review", "rulebook"):
        parser.add_argument("--" + kind + "-id", required=True)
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
        )
    except Exception as exc:
        # A provider error can contain source text or account details.
        print(json.dumps(dict(error=type(exc).__name__, complete=False, live_mutations=0)))
        return 1
    print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
