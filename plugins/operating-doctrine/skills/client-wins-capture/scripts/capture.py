"""Plan access-scoped case capture and reconcile arrivals. No network or secrets."""

import hashlib
import json
import re
import sys
from datetime import datetime
from urllib.parse import urlparse

COMPANIES = {"EP", "AGI", "AGRE"}


def has_text(value):
    return isinstance(value, str) and bool(value.strip())


def https_link(value):
    if not has_text(value):
        return False
    try:
        url = urlparse(value)
        return url.scheme == "https" and bool(url.netloc) and not (url.username or url.password)
    except ValueError:
        return False


def destination_safe(destination):
    company = destination.get("company")
    if (
        company not in COMPANIES
        or not has_text(destination.get("folder"))
        or destination.get("verified") is not True
        or destination.get("access_preserved") is not True
        or type(destination.get("private")) is not bool
    ):
        return False
    if destination["private"]:
        return True
    reconciliation = destination.get("owner_reconciliation", {})
    if not isinstance(reconciliation, dict):
        return False
    return (
        company == "EP"
        and reconciliation.get("company") == company
        and reconciliation.get("folder") == destination["folder"]
        and reconciliation.get("authority") == "company_ceo"
        and reconciliation.get("verified") is True
        and reconciliation.get("private_precondition_reconciled") is True
        and https_link(reconciliation.get("reference"))
    )


def case_access_safe(record, destination):
    access = record.get("case_access", {})
    if not isinstance(access, dict):
        return False
    if (
        access.get("company") != record.get("company")
        or access.get("folder") != destination.get("folder")
        or access.get("verified") is not True
        or access.get("source_access_preserved") is not True
        or access.get("confidentiality") not in ("internal_only", "cleared_for_destination")
        or not has_text(access.get("evidence"))
    ):
        return False
    return destination["private"] or (
        record.get("consent") == "granted"
        and access["confidentiality"] == "cleared_for_destination"
        and access.get("consent_covers_destination") is True
    )


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def capture(data):
    sources = data.get("sources", [])
    source_ids = [s["id"] for s in sources]
    if len(source_ids) != len(set(source_ids)):
        raise ValueError("duplicate source configuration")
    failed = [s["id"] for s in sources if s.get("status") != "ok" or s.get("complete") is not True]
    destinations = {}
    for destination in data.get("destinations", []):
        company = destination["company"]
        if company in destinations:
            raise ValueError("ambiguous company destination")
        destinations[company] = destination
    destination_gaps = [
        company
        for company, destination in destinations.items()
        if not destination_safe(destination)
    ]
    observed = {}
    for file in data.get("files", []):
        observed.setdefault(file["key"], []).append(file)
    actions, blocked, excluded, missing, unchanged = [], [], [], [], []
    review_required = []
    seen = {}
    for record in data.get("records", []):
        source, source_id = record.get("source"), record.get("id")
        key = digest([source, source_id])
        if key in seen:
            if record != seen[key]:
                raise ValueError("conflicting records for one source key")
            continue
        seen[key] = record
        quote = record.get("quote")
        if record.get("fixture") is True or (
            has_text(quote) and re.search(r"\blorem ipsum\b", quote, re.I)
        ):
            excluded.append({"key": key, "reason": "fixture"})
            continue
        if record.get("kind") not in ("client_win", "testimonial", "review"):
            excluded.append({"key": key, "reason": "not_client_evidence"})
            continue
        reason = None
        required = ("id", "person", "quote", "date", "url")
        if any(not isinstance(record.get(f), str) or not record[f].strip() for f in required):
            reason = "missing_attribution"
        date = record.get("date")
        if not has_text(date):
            reason = "invalid_date"
        else:
            try:
                datetime.fromisoformat(date.replace("Z", "+00:00"))
                if not https_link(record.get("url")):
                    reason = "invalid_source_link"
            except ValueError:
                reason = "invalid_date"
        company = record.get("company")
        destination = destinations.get(company, {}) if has_text(company) else {}
        if not has_text(source) or source not in source_ids or source in failed:
            reason = "source_incomplete"
        elif not has_text(company) or company not in COMPANIES or not destination.get("folder"):
            reason = "destination_missing"
        elif not destination_safe(destination):
            reason = "destination_unsafe"
        elif not case_access_safe(record, destination):
            reason = "case_access_restricted"
        consent = record.get("consent", "unknown")
        if not isinstance(consent, str) or consent not in {
            "unknown",
            "internal_only",
            "granted",
            "revoked",
        }:
            reason = "invalid_consent"
        if consent == "granted" and not has_text(record.get("consent_evidence")):
            reason = "missing_consent_evidence"
        files = observed.get(key, [])
        if files and (
            consent == "revoked"
            or (
                destination.get("private") is False
                and (
                    not case_access_safe(record, destination)
                    or not has_text(record.get("consent_evidence"))
                )
            )
        ):
            review_required.append(key)
        if len(files) > 1:
            reason = "duplicate_destination_key"
        if files and (
            files[0].get("verified") is not True
            or files[0].get("folder") != destination.get("folder")
            or files[0].get("company") != company
            or type(files[0].get("private")) is not bool
            or files[0].get("private") is not destination.get("private")
            or files[0].get("access_preserved") is not True
            or (
                destination.get("private") is False
                and (
                    files[0].get("visibility") != "permission_on_record"
                    or files[0].get("consent") != "granted"
                )
            )
            or not files[0].get("id")
        ):
            reason = "unverified_existing_file"
        if reason:
            blocked.append({"key": key, "reason": reason})
            continue
        case = {f: record[f] for f in required}
        case.update(
            company=company,
            source=source,
            kind=record["kind"],
            consent=consent,
            consent_evidence=record.get("consent_evidence", ""),
            visibility=(
                "permission_on_record"
                if consent == "granted"
                and record["case_access"]["confidentiality"] == "cleared_for_destination"
                else "internal_only"
            ),
            case_access={
                field: record["case_access"].get(field)
                for field in (
                    "company",
                    "folder",
                    "verified",
                    "source_access_preserved",
                    "confidentiality",
                    "consent_covers_destination",
                    "evidence",
                )
            },
        )
        revision = digest(case)
        if files and files[0].get("revision") == revision:
            unchanged.append(key)
            continue
        missing.append(key)
        action = {
            "action": "update" if files else "create",
            "key": key,
            "revision": revision,
            "folder": destination["folder"],
            "case": case,
        }
        if files:
            action["file_id"] = files[0]["id"]
        actions.append(action)
    return {
        "complete": bool(sources)
        and bool(destinations)
        and not (failed or destination_gaps or blocked or missing),
        "failed_sources": failed,
        "destination_gaps": destination_gaps,
        "actions": actions,
        "blocked": blocked,
        "excluded": excluded,
        "unchanged": unchanged,
        "missing_arrivals": missing,
        "eligible": len(actions) + len(unchanged),
        "review_required": review_required,
    }


if __name__ == "__main__":
    try:
        print(json.dumps(capture(json.load(sys.stdin)), ensure_ascii=False))
    except (ValueError, KeyError, TypeError, AttributeError):
        print(json.dumps({"complete": False, "error": "invalid_capture_input"}))
        sys.exit(1)
