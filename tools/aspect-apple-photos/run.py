"""Headless five-minute intake entry point. Transfers require explicit configuration."""

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import time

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


def run(
    store,
    catalog_reader=adapter.read_catalog,
    sink_factory=NativeSink,
    credential_reader=credential,
    now=time.time,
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
            directory = store.directory / "staging"
            private_directory(directory)
            transport = Transport(config, credential_reader(config))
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
                adapter.process(entry, sink, checkpoint, directory, config["reserve_bytes"], now())
        counts = Counter(
            v.get("status", "discovered") for v in state["catalog"]["pending"].values()
        )
        state["last_scan_at"] = now()
        checkpoint()
        return {
            "mode": "transfer" if config.get("transfer_enabled") else "scan_only",
            "counts": dict(counts),
            "inventory_is_not_completion": True,
        }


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
