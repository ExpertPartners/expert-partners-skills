"""Validate an inbox listing and emit a fail-closed, metadata-only manifest."""

import json
import sys

FOLDER = "application/vnd.google-apps.folder"
SHORTCUT = "application/vnd.google-apps.shortcut"


def manifest(data: dict) -> dict:
    source, listing = data["source"], data["listing"]
    expected_id, drive_id = data["inbox_id"], data["drive_id"]
    if (
        not expected_id
        or not drive_id
        or source.get("id") != expected_id
        or source.get("drive_id") != drive_id
        or source.get("parents") != [drive_id]
        or source.get("mime_type") != FOLDER
        or source.get("name") != "Deep Research"
        or source.get("trashed") is not False
    ):
        raise ValueError("unexpected_source")
    if (
        listing.get("success") is not True
        or listing.get("incomplete_search") is not False
        or listing.get("next_page_token") is not None
    ):
        raise ValueError("incomplete_listing")
    holds = set(data["held_ids"])
    if not all(isinstance(file_id, str) and file_id for file_id in holds):
        raise ValueError("invalid_holds")
    seen = set()
    candidates = []
    held = 0
    for item in listing["files"]:
        file_id = item["id"]
        mime_type = item["mime_type"]
        if not file_id or file_id in seen or item.get("parents") != [expected_id]:
            raise ValueError("unexpected_child")
        seen.add(file_id)
        if mime_type in (FOLDER, SHORTCUT):
            continue
        if file_id in holds or item.get("properties", {}).get("epResearchIntakeV1"):
            held += 1
        else:
            candidates.append(file_id)
    return {"expected": held + len(candidates), "held": held, "candidate_ids": candidates}


def main() -> int:
    try:
        result = manifest(json.load(sys.stdin))
    except (KeyError, TypeError, ValueError, AttributeError):
        print('{"error":"inbox_verification_failed","expected":null}')
        return 1
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
