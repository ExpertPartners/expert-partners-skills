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


def proof_asset_uuids(config, catalog):
    if "proof_assets" not in config:
        return None
    proof = config["proof_assets"]
    # A staged proof may select one media kind while the other kind's inventory
    # is still unverified; it never widens selection beyond the named assets.
    if not isinstance(proof, dict) or not proof or not set(proof) <= {"photo", "video"}:
        raise ValueError("proof_assets must select one photo, one video, or one of each")

    observed = {}
    for asset in catalog:
        if not isinstance(asset, dict):
            raise ValueError("Invalid proof catalog entry")
        uuid = asset.get("uuid")
        if isinstance(uuid, str):
            observed.setdefault(uuid, []).append(asset)

    selected = set()
    source = config["source"]
    for media_type in ("photo", "video"):
        if media_type not in proof:
            continue
        target = proof[media_type]
        original_only = isinstance(target, dict) and "scope" in target
        if (
            not isinstance(target, dict)
            or set(target) - {"scope"} != {"uuid", "fingerprint"}
            or (original_only and (media_type != "video" or target["scope"] != "original_resource"))
            or not isinstance(target["uuid"], str)
            or not target["uuid"]
            or not isinstance(target["fingerprint"], str)
            or not target["fingerprint"]
            or target["uuid"] in selected
        ):
            raise ValueError("Invalid photo/video proof selector")
        uuid = target["uuid"]
        matches = observed.get(uuid, [])
        if len(matches) != 1:
            raise ValueError("Proof asset is not uniquely present in this scan")
        asset = matches[0]
        if (
            asset.get("source") != source
            or asset.get("media_type") != media_type
            or asset.get("fingerprint") != target["fingerprint"]
            or (
                asset.get("original_resource_verified") is not True
                or [r.get("role") for r in asset.get("resources") or []] != ["original"]
                if original_only
                else asset.get("inventory_verified") is not True
            )
        ):
            raise ValueError("Proof asset identity or inventory is unverified")
        resources = asset.get("resources")
        if not isinstance(resources, list) or not resources:
            raise ValueError("Proof asset has no verified resources")
        roles = set()
        for resource in resources:
            if not isinstance(resource, dict):
                raise ValueError("Invalid proof resource")
            role = resource.get("role")
            path = resource.get("path")
            if (
                not isinstance(role, str)
                or not role
                or role in roles
                or resource.get("key") != adapter.key_for(source, uuid, role)
                or not isinstance(path, str)
                or not path
            ):
                raise ValueError("Proof resource identity or path is invalid")
            roles.add(role)
            try:
                size = adapter.local_stat(Path(path)).st_size
                with Path(path).open("rb") as handle:
                    if not handle.read(1):
                        raise ValueError("Proof resource is not locally readable")
            except (OSError, adapter.PendingResource) as error:
                raise ValueError("Proof resource is not locally readable") from error
            expected = resource.get("expected_bytes")
            if expected is not None and size != expected:
                raise ValueError("Proof resource size does not match its inventory")
        selected.add(uuid)
    return selected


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
        catalog = list(catalog_reader(Path(config["library"]), config["source"]))
        state["catalog"] = adapter.discover(
            state["catalog"],
            catalog,
            config["source"],
        )
        checkpoint = lambda: store.save(state)
        checkpoint()
        if config.get("transfer_enabled", False):
            receipts = known_receipts(config)
            selected_uuids = proof_asset_uuids(config, catalog)
            directory = store.directory / "staging"
            private_directory(directory)
            transport = transport_factory(config, credential_reader(config))
            sink = sink_factory(config, state, checkpoint, store.directory, transport)
            entries = sorted(
                (
                    v
                    for v in state["catalog"]["pending"].values()
                    if (selected_uuids is None or v["asset"]["uuid"] in selected_uuids)
                    and not unchanged_import(v)
                ),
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
