"""Local-only Apple Photos adapter for an incumbent durable transfer ledger.

No Photos UI, PhotoKit fetch, download, scheduler, credentials or destination.
The host owns serialization, exclusive locking, native transfer recovery and
durable checkpointing.
"""

from __future__ import annotations

import copy
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile
from typing import Callable, Iterable, Mapping, Protocol


class PendingResource(Exception):
    """A source resource is not safely available locally."""


class SubmissionRefused(RuntimeError):
    """Definitive refusal before any native upload launch."""


def canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def key_for(source: str, uuid: str, role: str) -> str:
    return hashlib.sha256(canonical([source, uuid, role]).encode()).hexdigest()


def iso_date(value) -> str | None:
    if value is None:
        return None
    if value.utcoffset() is None:
        raise ValueError("Capture timestamps must include an offset")
    return value.isoformat()


def describe(photo, source: str) -> dict:
    """Use only public osxphotos metadata and already-local path accessors.

    An authoritative inventory must be attached by the integration before an
    asset can be declared complete. Local path absence cannot prove that a
    cloud-only companion does not exist.
    """
    paths = {"original": photo.path}
    if photo.live_photo:
        paths["live_original"] = photo.path_live_photo
    if photo.has_raw:
        paths["raw_companion"] = photo.path_raw
    if photo.hasadjustments:
        paths["edited"] = photo.path_edited
        paths["adjustments"] = photo.adjustments_path
        if photo.live_photo:
            paths["live_edited"] = photo.path_edited_live_photo
    if photo.original_adjustments_path:
        paths["original_adjustments"] = photo.original_adjustments_path
    resources = []
    for role, path in paths.items():
        resources.append(
            {
                "key": key_for(source, photo.uuid, role),
                "role": role,
                "path": str(path) if path else None,
                "expected_bytes": photo.original_filesize if role == "original" else None,
            }
        )
    return {
        "source": source,
        "uuid": photo.uuid,
        "media_type": "video" if photo.ismovie else "photo",
        "capture_date": iso_date(photo.date),
        "original_capture_date": iso_date(photo.date_original),
        "added_date": iso_date(photo.date_added),
        "modified_date": iso_date(photo.date_modified),
        "tzoffset": photo.tzoffset,
        "original_filename": photo.original_filename,
        "fingerprint": photo.fingerprint,
        "resources": resources,
        "inventory_verified": False,
    }


def discover(state: dict, catalog: Iterable[dict], source: str) -> dict:
    """Include the entire library and merge new and edited assets on every scan."""
    result = copy.deepcopy(state)
    if result and result["source"] != source:
        raise ValueError("Wrong source namespace")
    assets = list(catalog)
    if any(asset["source"] != source for asset in assets):
        raise ValueError("Catalog source mismatch")
    first_scan = not result
    if first_scan:
        result = {"schema": 2, "source": source, "pending": {}}
    elif result.get("schema") not in {1, 2}:
        raise ValueError("Unsupported source state schema")
    # Earlier new-only baselines are inventory, never proof of a native import.
    result["schema"] = 2
    for asset in assets:
        uuid = asset["uuid"]
        entry = result["pending"].setdefault(
            uuid,
            {
                "asset": asset,
                "resources": {},
                "attempts": 0,
                "next_attempt": 0,
                "backfill": first_scan,
            },
        )
        if entry["asset"] != asset:
            entry.update(next_attempt=0, status="pending_update", priority_update=True)
        entry["asset"] = copy.deepcopy(asset)
    return result


def defer(entry: dict, now: float, reason: str) -> None:
    entry["attempts"] += 1
    # Cap the exponent as well as the delay for indefinitely pending assets.
    delay = min(3600 * 24, 60 * 2 ** min(entry["attempts"] - 1, 11))
    entry.update(status=reason, next_attempt=now + delay)


def local_stat(path: Path):
    value = path.stat()
    if not stat.S_ISREG(value.st_mode) or value.st_size == 0:
        raise PendingResource("not_regular_nonempty")
    if getattr(value, "st_flags", 0) & 0x40000000:
        raise PendingResource("dataless")
    return value


def signature(value) -> tuple:
    return value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns, value.st_ctime_ns


def stage(
    resource: Mapping,
    directory: Path,
    reserve_bytes: int,
    free: Callable[[Path], int] | None = None,
) -> tuple[Path, str, int]:
    """Copy one local original byte-for-byte, never modify media metadata."""
    if reserve_bytes < 0:
        raise ValueError("Negative reserve")
    if not resource["path"]:
        raise PendingResource("awaiting_local")
    source = Path(resource["path"])
    free = free or (lambda path: shutil.disk_usage(path).free)
    before = local_stat(source)
    expected = resource.get("expected_bytes")
    if expected is not None and (expected <= 0 or before.st_size != expected):
        raise PendingResource("declared_size_mismatch")
    if free(directory) < before.st_size + reserve_bytes:
        raise PendingResource("headroom")
    suffix = source.suffix if len(source.suffix) <= 16 else ""
    fd, filename = tempfile.mkstemp(prefix="resource-", suffix=suffix, dir=directory)
    target = Path(filename)
    try:
        digest = hashlib.sha256()
        written = 0
        with os.fdopen(fd, "wb") as out, source.open("rb") as src:
            if signature(os.fstat(src.fileno())) != signature(before):
                raise PendingResource("source_changed")
            while block := src.read(1024 * 1024):
                if free(directory) < len(block) + reserve_bytes:
                    raise PendingResource("headroom")
                out.write(block)
                digest.update(block)
                written += len(block)
            out.flush()
            os.fsync(out.fileno())
            if signature(os.fstat(src.fileno())) != signature(before):
                raise PendingResource("source_changed")
        if signature(local_stat(source)) != signature(before) or written != before.st_size:
            raise PendingResource("source_changed")
        with target.open("rb") as check:
            if hashlib.file_digest(check, "sha256").hexdigest() != digest.hexdigest():
                raise PendingResource("copy_mismatch")
        return target, digest.hexdigest(), written
    except BaseException:
        target.unlink(missing_ok=True)
        raise


class Sink(Protocol):
    def recover(self, intent: Mapping) -> Mapping:
        """Return imported, failed, in_flight or unknown with exact evidence.

        imported requires native_id and sha256. failed is definitive proof of
        no successful native write. unknown must never cause a new submission.
        """

    def submit(self, path: Path, intent: Mapping) -> Mapping:
        """Submit through the incumbent native route, then return recovery evidence."""

    def set_metadata(self, native_id: str, intent: Mapping) -> Mapping:
        """Read back exact capture and source metadata without resubmitting bytes."""

    def adopt_known(self, receipt: Mapping, intent: Mapping) -> Mapping:
        """Record this source on an exact, unchanged prior import and read it back."""


INVENTORY_FIELDS = {
    "resources",
    "inventory_verified",
    "original_resource_verified",
    "unclassified_resources",
}
# Public PhotoInfo flags (osxphotos 0.78.3) that each name a companion or a
# non-owned source the original-resource scope cannot account for.
ORIGINAL_ONLY_FALSE_FLAGS = (
    "hasadjustments",
    "live_photo",
    "has_raw",
    "shared",
    "syndicated",
    "isreference",
    "burst",
)


def source_metadata(asset: Mapping) -> dict:
    return {k: v for k, v in asset.items() if k not in INVENTORY_FIELDS}


def metadata_hash(metadata: Mapping) -> str:
    return hashlib.sha256(canonical(metadata).encode()).hexdigest()


def verified(outcome: Mapping, intent: Mapping) -> bool:
    return (
        outcome.get("state") == "imported"
        and bool(outcome.get("native_id"))
        and outcome.get("sha256") == intent["sha256"]
        and outcome.get("identity") == intent["identity"]
        and outcome.get("metadata_sha256") == metadata_hash(intent["source_metadata"])
    )


def process(
    entry: dict,
    sink: Sink,
    checkpoint: Callable[[], None],
    directory: Path,
    reserve_bytes: int,
    now: float,
    free: Callable[[Path], int] | None = None,
    known_receipts: Iterable[Mapping] = (),
) -> None:
    """Advance one new asset under the host's exclusive durable-ledger lock."""
    if now < entry["next_attempt"]:
        return
    asset = entry["asset"]
    inventory_pending = not asset.get("inventory_verified")
    incomplete = inventory_pending
    metadata = source_metadata(asset)

    def remove_staged(current: dict) -> None:
        if current.get("staged_path"):
            staged = Path(current["staged_path"])
            if staged.parent.resolve() != directory.resolve() or not staged.name.startswith(
                "resource-"
            ):
                raise ValueError("Staging path is outside the owned staging directory")
            staged.unlink(missing_ok=True)
            current.pop("staged_path")

    def refresh_metadata(current: dict) -> bool:
        if current["intent"]["source_metadata"] == metadata:
            return True
        intent = {
            **current["intent"],
            "source_metadata": metadata,
            "capture_date": asset["capture_date"],
            "original_capture_date": asset["original_capture_date"],
        }
        try:
            outcome = sink.set_metadata(current["receipt"]["native_id"], intent)
        except Exception:
            return False
        if not verified(outcome, intent):
            return False
        current.update(intent=intent, receipt=dict(outcome))
        checkpoint()
        return True

    for resource in asset["resources"]:
        key = resource["key"]
        current = entry["resources"].get(key)
        if current and current["status"] in {"submitting", "in_flight"}:
            try:
                outcome = sink.recover(current["intent"])
            except Exception:
                outcome = {"state": "unknown"}
            if verified(outcome, current["intent"]):
                current.update(status="imported", receipt=dict(outcome))
                remove_staged(current)
                checkpoint()
            elif outcome.get("state") == "failed":
                current["status"] = "retry"
                remove_staged(current)
                incomplete = True
                checkpoint()
                continue
            else:
                incomplete = True
                continue
        path = None
        submission_attempted = False
        try:
            if current and current["status"] == "imported" and not refresh_metadata(current):
                incomplete = True
                entry["last_source_issue"] = "metadata_unverified"
            local_signature = (
                signature(local_stat(Path(resource["path"]))) if resource["path"] else None
            )
            if (
                current
                and current["status"] == "imported"
                and local_signature is not None
                and list(local_signature) == current.get("local_signature")
            ):
                if not refresh_metadata(current):
                    incomplete = True
                    entry["last_source_issue"] = "metadata_unverified"
                continue
            path, digest, size = stage(resource, directory, reserve_bytes, free)
            identity = [asset["source"], asset["uuid"], resource["role"], digest]
            if (
                current
                and current["status"] == "imported"
                and current["intent"]["identity"] == identity
            ):
                if not refresh_metadata(current):
                    incomplete = True
                    entry["last_source_issue"] = "metadata_unverified"
                else:
                    current["local_signature"] = list(local_signature)
                    checkpoint()
                continue
            versions = (
                [*current.get("history", []), {k: v for k, v in current.items() if k != "history"}]
                if current
                else []
            )
            previous = next(
                (
                    v
                    for v in versions
                    if v["status"] == "imported" and v["intent"]["identity"] == identity
                ),
                None,
            )
            if previous:
                entry["resources"][key] = {
                    **previous,
                    "history": [v for v in versions if v is not previous],
                }
                restored = entry["resources"][key]
                restored["local_signature"] = list(local_signature)
                if not refresh_metadata(restored):
                    incomplete = True
                    entry["last_source_issue"] = "metadata_unverified"
                checkpoint()
                continue
            intent = {
                "identity": identity,
                "sha256": digest,
                "bytes": size,
                "capture_date": asset["capture_date"],
                "original_capture_date": asset["original_capture_date"],
                "source_metadata": metadata,
            }
            matches = [r for r in known_receipts if r.get("sha256") == digest]
            if matches:
                # These exact bytes were imported from another source library. Never
                # upload a second copy; only a fresh exact native match with this
                # source's provenance written and read back completes it.
                if len(matches) != 1 or matches[0].get("bytes") != size:
                    raise PendingResource("known_receipt_ambiguous")
                try:
                    outcome = sink.adopt_known(matches[0], intent)
                except Exception:
                    outcome = {"state": "unknown"}
                if outcome.get("native_id") != matches[0]["native_id"] or not verified(
                    outcome, intent
                ):
                    raise PendingResource("known_receipt_unverified")
                entry["resources"][key] = {
                    "status": "imported",
                    "intent": intent,
                    "history": versions,
                    "local_signature": list(local_signature),
                    "receipt": dict(outcome),
                }
                checkpoint()
                continue
            current = {
                "status": "submitting",
                "intent": intent,
                "history": versions,
                "local_signature": list(local_signature),
                "staged_path": str(path),
            }
            entry["resources"][key] = current
            checkpoint()
            try:
                submission_attempted = True
                outcome = sink.submit(path, intent)
            except SubmissionRefused:
                outcome = {"state": "failed"}
            except Exception:
                outcome = {"state": "unknown"}
            if verified(outcome, intent):
                current.update(status="imported", receipt=dict(outcome))
                remove_staged(current)
            elif outcome.get("state") == "failed":
                current.update(status="retry", receipt=dict(outcome))
                remove_staged(current)
                incomplete = True
            else:
                current.update(status="in_flight", receipt=dict(outcome))
                incomplete = True
            checkpoint()
        except (PendingResource, OSError) as exc:
            incomplete = True
            entry["last_source_issue"] = (
                str(exc) if isinstance(exc, PendingResource) else type(exc).__name__
            )
        finally:
            if path is not None and (
                not submission_attempted or current["status"] not in {"submitting", "in_flight"}
            ):
                path.unlink(missing_ok=True)
    if incomplete or not asset["resources"]:
        defer(entry, now, "awaiting_inventory" if inventory_pending else "pending_resources")
    else:
        entry.update(status="imported", attempts=0, next_attempt=0, priority_update=False)
    checkpoint()


def read_catalog(library: Path, source: str) -> list[dict]:
    import osxphotos
    import sqlite3

    database = osxphotos.PhotosDB(dbfile=str(library))
    photos = list(database.photos())
    assets = [describe(photo, source) for photo in photos]
    with closing(
        sqlite3.connect(Path(database.db_path).as_uri() + "?mode=ro", uri=True)
    ) as connection:
        connection.execute("BEGIN")
        rows = connection.execute(
            "SELECT a.ZUUID,r.ZRESOURCETYPE,r.ZDATASTORESUBTYPE,r.ZDATALENGTH,"
            "a.ZKIND,a.ZKINDSUBTYPE "
            "FROM ZASSET a JOIN ZINTERNALRESOURCE r ON r.ZASSET=a.Z_PK"
        ).fetchall()
    inventory = {}
    for uuid, kind, subtype, size, asset_kind, asset_subtype in rows:
        inventory.setdefault(uuid, []).append((kind, subtype, size, asset_kind, asset_subtype))
    for photo, asset in zip(photos, assets):
        resources = inventory.get(asset["uuid"], [])
        originals = [r for r in resources if r[1] == 1]
        # Only the plain-photo preview schema and a singleton video original are
        # mapped. Additional video rows are not evidence of optional companions.
        if (
            asset["media_type"] == "photo"
            and len(asset["resources"]) == 1
            and len(originals) == 1
            and all(r[0] == 0 and r[1] in {0, 1, 4} for r in resources)
            and originals[0][2]
            and originals[0][2] > 0
        ):
            asset["inventory_verified"] = True
            if asset["resources"][0]["expected_bytes"] == 0:
                asset["resources"][0]["expected_bytes"] = originals[0][2]
        elif (
            asset["media_type"] == "video"
            and len(asset["resources"]) == 1
            and asset["resources"][0]["role"] == "original"
            and len(resources) == 1
            and resources[0][:2] == (1, 1)
            and resources[0][3:] == (1, 0)
            and isinstance(resources[0][2], int)
            and resources[0][2] > 0
            and asset["resources"][0]["expected_bytes"] in {0, resources[0][2]}
        ):
            asset["inventory_verified"] = True
            asset["resources"][0]["expected_bytes"] = resources[0][2]
        elif asset["media_type"] == "video":
            mark_original_resource(photo, asset, resources)
    return assets


def mark_original_resource(photo, asset: dict, resources: list) -> None:
    """Verify only the public original of a video whose other rows are unclassified.

    This never sets inventory_verified, so the asset cannot complete. Every
    unclassified private row is recorded and stays pending.
    """
    originals = [r for r in resources if r[1] == 1]
    if not (
        [r["role"] for r in asset["resources"]] == ["original"]
        and photo.original_adjustments_path is None
        and all(getattr(photo, flag, None) is False for flag in ORIGINAL_ONLY_FALSE_FLAGS)
        and resources
        and all(r[3:] == (1, 0) for r in resources)
        and len(originals) == 1
        and originals[0][:2] == (1, 1)
        and isinstance(originals[0][2], int)
        and originals[0][2] > 0
        and asset["resources"][0]["expected_bytes"] in {0, originals[0][2]}
    ):
        return
    asset["original_resource_verified"] = True
    asset["resources"][0]["expected_bytes"] = originals[0][2]
    asset["unclassified_resources"] = sorted(
        [r[0], r[1]] for r in resources if r is not originals[0]
    )
