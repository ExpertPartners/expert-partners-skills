"""Headless five-minute intake entry point. Transfers require explicit configuration."""

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import time
from uuid import UUID

import apple_photos_adapter as adapter
from apple_photos_native import NativeSink, Transport, credential
from apple_photos_state import RuntimeState, private_directory


DEFAULT_RUNTIME = Path.home() / "Library/Application Support/ExpertPartners/AspectApplePhotos"


def unchanged_import(entry):
    if entry.get("status") != "imported" or not entry["asset"]["resources"]:
        return False
    metadata = adapter.source_metadata(entry["asset"])
    try:
        for resource in entry["asset"]["resources"]:
            current = entry["resources"].get(resource["key"], {})
            if (
                current.get("status") != "imported"
                or current["intent"]["source_metadata"] != metadata
                or not resource["path"]
                or list(adapter.signature(adapter.local_stat(Path(resource["path"]))))
                != current.get("local_signature")
            ):
                return False
    except (OSError, adapter.PendingResource):
        return False
    return True


def known_receipts(config):
    """Validate prior verified native imports that other sources must not repeat."""
    receipts = config.get("known_native_receipts", [])
    if not isinstance(receipts, list):
        raise ValueError("known_native_receipts must be a list")
    for receipt in receipts:
        sha = receipt.get("sha256")
        if (
            not isinstance(sha, str)
            or len(sha) != 64
            or any(c not in "0123456789abcdef" for c in sha)
            or not isinstance(receipt.get("bytes"), int)
            or receipt["bytes"] <= 0
            or not receipt.get("verified_manifest_id")
            or not receipt.get("name")
        ):
            raise ValueError("Invalid known native receipt")
        if str(UUID(receipt["native_id"])) != receipt["native_id"]:
            raise ValueError("Known native receipt id must be a lowercase hyphenated UUID")
    return receipts


def run(
    store,
    catalog_reader=adapter.read_catalog,
    sink_factory=NativeSink,
    credential_reader=credential,
    now=time.time,
    transport_factory=Transport,
):
    with store.locked():
        state = store.load()
        config = state["config"]
        state["catalog"] = adapter.discover(
            state["catalog"],
            catalog_reader(Path(config["library"]), config["source"]),
            config["source"],
        )
        checkpoint = lambda: store.save(state)
        checkpoint()
        if config.get("transfer_enabled", False):
            receipts = known_receipts(config)
            directory = store.directory / "staging"
            private_directory(directory)
            transport = transport_factory(config, credential_reader(config))
            sink = sink_factory(config, state, checkpoint, store.directory, transport)
            entries = sorted(
                (v for v in state["catalog"]["pending"].values() if not unchanged_import(v)),
                key=lambda v: (
                    not v.get("priority_update", False),
                    v.get("backfill", False),
                    v["asset"]["added_date"] or "",
                    v["asset"]["uuid"],
                ),
            )
            started = now()
            for entry in entries:
                if now() - started >= config.get("run_seconds", 240):
                    break
                adapter.process(
                    entry,
                    sink,
                    checkpoint,
                    directory,
                    config["reserve_bytes"],
                    now(),
                    known_receipts=receipts,
                )
        elif config.get("verify_team_read", False):
            team_id = str(UUID(config["team_id"]))
            workspace_id = str(UUID(config["workspace_id"]))
            transport = transport_factory(config, credential_reader(config))
            team = transport.api("GET", "/teams/" + team_id)
            if (
                not isinstance(team, dict)
                or team.get("id") != team_id
                or team.get("workspace_id") != workspace_id
                or team.get("is_active") is not True
            ):
                raise RuntimeError("Scheduled team read identity mismatch")
            state["last_team_read"] = {"status": "verified", "at": now()}
        counts = Counter(
            v.get("status", "discovered") for v in state["catalog"]["pending"].values()
        )
        state["last_scan_at"] = now()
        checkpoint()
        result = {
            "mode": "transfer" if config.get("transfer_enabled") else "scan_only",
            "counts": dict(counts),
            "inventory_is_not_completion": True,
        }
        if not config.get("transfer_enabled") and config.get("verify_team_read"):
            result["team_read"] = state["last_team_read"]["status"]
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, default=DEFAULT_RUNTIME)
    parser.add_argument("--initialize", type=Path, help="Private JSON configuration, never a reset")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        store = RuntimeState(args.runtime)
        if args.initialize:
            config = json.loads(args.initialize.read_text())
            with store.locked():
                store.initialize(config)
            print(json.dumps({"state": "initialized"}))
        else:
            print(json.dumps(run(store)))
        return 0
    except BlockingIOError:
        print(json.dumps({"state": "already_running"}))
        return 0
    except Exception as error:
        print(json.dumps({"state": "pending", "error_type": type(error).__name__}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
