"""Synthetic engineering tests, never new-iPhone or native acceptance evidence."""

import copy
from datetime import datetime, timezone, timedelta
import hashlib
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import apple_photos_adapter as adapter


SOURCE = "synthetic-library"
DATE = datetime(2026, 12, 17, 1, 0, tzinfo=timezone(timedelta(hours=-6)))


def photo(uuid="photo-new", **kwargs):
    values = dict(
        uuid=uuid,
        ismovie=False,
        path=None,
        live_photo=False,
        has_raw=False,
        hasadjustments=False,
        original_adjustments_path=None,
        original_filesize=4,
        date=DATE,
        date_original=DATE,
        date_added=DATE,
        date_modified=None,
        tzoffset=-21600,
        original_filename="synthetic.HEIC",
        fingerprint="synthetic",
    )
    values.update(kwargs)
    return SimpleNamespace(**values)


class SyntheticSink:
    def __init__(self):
        self.submissions = []
        self.outcome = None
        self.recovery = {"state": "unknown"}
        self.metadata_updates = []
        self.known = None
        self.known_checks = []

    def submit(self, path, intent):
        self.submissions.append((path.read_bytes(), copy.deepcopy(intent)))
        if self.outcome == "timeout":
            raise TimeoutError("synthetic")
        if self.outcome:
            return self.outcome
        return dict(
            state="imported",
            native_id=f"synthetic-{len(self.submissions)}",
            identity=intent["identity"],
            sha256=intent["sha256"],
            metadata_sha256=adapter.metadata_hash(intent["source_metadata"]),
        )

    def set_metadata(self, native_id, intent):
        self.metadata_updates.append(copy.deepcopy(intent))
        return dict(
            state="imported",
            native_id=native_id,
            identity=intent["identity"],
            sha256=intent["sha256"],
            metadata_sha256=adapter.metadata_hash(intent["source_metadata"]),
        )

    def adopt_known(self, receipt, intent):
        self.known_checks.append(dict(receipt))
        if self.known == "raise":
            raise TimeoutError("synthetic")
        if self.known == "verified":
            return {
                **self.set_metadata(receipt["native_id"], intent),
                "deduplicated_known_receipt": True,
            }
        return {"state": "unverified"}

    def recover(self, intent):
        if self.recovery == "success":
            return dict(
                state="imported",
                native_id="synthetic-recovered",
                identity=intent["identity"],
                sha256=intent["sha256"],
                metadata_sha256=adapter.metadata_hash(intent["source_metadata"]),
            )
        return self.recovery


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp.name)
        self.source = self.directory / "synthetic.HEIC"
        self.source.write_bytes(b"test")
        self.staging = self.directory / "stage"
        self.staging.mkdir(mode=0o700)
        self.sink = SyntheticSink()
        self.snapshots = []

    def tearDown(self):
        self.temp.cleanup()

    def entry(self, **kwargs):
        asset = adapter.describe(photo(path=str(self.source), **kwargs), SOURCE)
        asset["inventory_verified"] = True
        return dict(asset=asset, resources={}, attempts=0, next_attempt=0)

    def checkpoint(self):
        self.snapshots.append(json.loads(json.dumps(self.current)))

    def run_entry(self, entry, now=0, free=None):
        self.current = entry
        adapter.process(entry, self.sink, self.checkpoint, self.staging, 100, now, free)
        retained = {
            Path(r["staged_path"]) for r in entry["resources"].values() if r.get("staged_path")
        }
        self.assertEqual(set(self.staging.iterdir()), retained)

    def known(self, data=b"test", **kwargs):
        receipt = dict(
            sha256=hashlib.sha256(data).hexdigest(),
            bytes=len(data),
            native_id="00000000-0000-4000-8000-0000000000aa",
            verified_manifest_id="synthetic-manifest",
            name="apple-photos-prior.jpeg",
        )
        receipt.update(kwargs)
        return receipt

    def run_known(self, entry, receipts, now=0):
        self.current = entry
        adapter.process(
            entry, self.sink, self.checkpoint, self.staging, 100, now, known_receipts=receipts
        )
        self.assertEqual(list(self.staging.iterdir()), [])

    def test_verified_known_receipt_skips_upload_from_another_source(self):
        self.sink.known = "verified"
        entry = self.entry()
        self.run_known(entry, [self.known()])
        self.assertEqual(self.sink.submissions, [])
        resource = next(iter(entry["resources"].values()))
        self.assertEqual(resource["status"], "imported")
        self.assertTrue(resource["receipt"]["deduplicated_known_receipt"])
        self.assertEqual(resource["receipt"]["native_id"], self.known()["native_id"])
        self.assertTrue(adapter.verified(resource["receipt"], resource["intent"]))
        self.assertEqual(entry["status"], "imported")
        self.run_known(entry, [self.known()], now=60)
        self.assertEqual(len(self.sink.known_checks), 1)
        self.assertEqual(self.sink.submissions, [])

    def assert_held(self, entry, reason):
        self.assertEqual(self.sink.submissions, [])
        self.assertEqual(entry["resources"], {})
        self.assertEqual(entry["status"], "pending_resources")
        self.assertEqual(entry["last_source_issue"], reason)
        self.assertGreater(entry["next_attempt"], 0)

    def test_changed_or_missing_known_asset_holds_without_upload(self):
        self.sink.known = "unverified"
        entry = self.entry()
        self.run_known(entry, [self.known()])
        self.assert_held(entry, "known_receipt_unverified")

    def test_known_check_failure_holds_without_checkpoint_advance(self):
        self.sink.known = "raise"
        entry = self.entry()
        self.run_known(entry, [self.known()])
        self.assert_held(entry, "known_receipt_unverified")
        self.assertFalse(any(s["resources"] for s in self.snapshots))

    def test_ambiguous_known_receipts_hold_without_upload(self):
        self.sink.known = "verified"
        entry = self.entry()
        second = self.known(native_id="00000000-0000-4000-8000-0000000000bb")
        self.run_known(entry, [self.known(), second])
        self.assert_held(entry, "known_receipt_ambiguous")
        self.assertEqual(self.sink.known_checks, [])

    def test_known_receipt_size_mismatch_holds_without_upload(self):
        self.sink.known = "verified"
        entry = self.entry()
        self.run_known(entry, [self.known(bytes=5)])
        self.assert_held(entry, "known_receipt_ambiguous")

    def test_edited_local_bytes_are_not_matched_to_known_receipt(self):
        self.sink.known = "verified"
        entry = self.entry()
        self.run_known(entry, [self.known(data=b"prior")])
        self.assertEqual(len(self.sink.submissions), 1)
        self.assertEqual(self.sink.known_checks, [])

    def test_whole_existing_library_then_new_photo_and_video(self):
        old = adapter.describe(photo("historical"), SOURCE)
        state = adapter.discover({}, [old], SOURCE)
        self.assertEqual(set(state["pending"]), {"historical"})
        self.assertTrue(state["pending"]["historical"]["backfill"])
        new = [
            adapter.describe(photo("new-photo"), SOURCE),
            adapter.describe(photo("new-video", ismovie=True), SOURCE),
        ]
        state = adapter.discover(state, [old, *new], SOURCE)
        self.assertEqual(set(state["pending"]), {"historical", "new-photo", "new-video"})
        self.assertEqual(state["pending"]["new-video"]["asset"]["media_type"], "video")
        self.assertFalse(state["pending"]["new-video"]["backfill"])

    def test_prior_new_only_baseline_is_not_treated_as_imported(self):
        old = adapter.describe(photo("historical"), SOURCE)
        prior = {"schema": 1, "source": SOURCE, "baseline": ["historical"], "pending": {}}
        result = adapter.discover(prior, [old], SOURCE)
        self.assertEqual(result["schema"], 2)
        self.assertIn("historical", result["pending"])
        self.assertEqual(result["pending"]["historical"]["resources"], {})

    def test_cloud_pending_survives_omission_serialization_and_return(self):
        state = adapter.discover({}, [], SOURCE)
        missing = adapter.describe(photo("cloud"), SOURCE)
        missing["inventory_verified"] = True
        state = adapter.discover(state, [missing], SOURCE)
        self.run_entry(state["pending"]["cloud"])
        self.assertEqual(state["pending"]["cloud"]["status"], "pending_resources")
        state = json.loads(json.dumps(adapter.discover(state, [], SOURCE)))
        self.assertIn("cloud", state["pending"])
        local = adapter.describe(photo("cloud", path=str(self.source)), SOURCE)
        local["inventory_verified"] = True
        state = adapter.discover(state, [local], SOURCE)
        self.run_entry(state["pending"]["cloud"], now=60)
        self.assertEqual(state["pending"]["cloud"]["status"], "imported")

    def test_companions_are_explicit_even_when_missing(self):
        result = adapter.describe(
            photo(
                live_photo=True,
                path_live_photo=None,
                has_raw=True,
                path_raw=None,
                hasadjustments=True,
                path_edited=None,
                adjustments_path=None,
                path_edited_live_photo=None,
                original_adjustments_path="/synthetic.aae",
            ),
            SOURCE,
        )
        self.assertEqual(
            {r["role"] for r in result["resources"]},
            {
                "original",
                "live_original",
                "raw_companion",
                "edited",
                "adjustments",
                "live_edited",
                "original_adjustments",
            },
        )

    def test_inventory_unknown_allows_known_resource_not_asset_completion(self):
        entry = self.entry()
        entry["asset"]["inventory_verified"] = False
        self.run_entry(entry)
        self.assertEqual(entry["status"], "awaiting_inventory")
        self.assertEqual(len(self.sink.submissions), 1)
        self.assertEqual(next(iter(entry["resources"].values()))["status"], "imported")

    def test_source_bytes_dates_and_intent_checkpoint(self):
        entry = self.entry()
        before = self.source.stat()
        self.run_entry(entry)
        data, intent = self.sink.submissions[0]
        self.assertEqual(data, b"test")
        self.assertEqual(intent["sha256"], hashlib.sha256(b"test").hexdigest())
        self.assertEqual(intent["capture_date"], "2026-12-17T01:00:00-06:00")
        self.assertEqual(intent["original_capture_date"], DATE.isoformat())
        self.assertEqual(before.st_mtime_ns, self.source.stat().st_mtime_ns)
        first = next(iter(self.snapshots[0]["resources"].values()))
        self.assertEqual(first["status"], "submitting")
        self.assertEqual(entry["status"], "imported")

    def test_missing_live_companion_prevents_asset_completion(self):
        entry = self.entry(live_photo=True, path_live_photo=None)
        self.run_entry(entry)
        self.assertEqual(len(self.sink.submissions), 1)
        self.assertEqual(entry["status"], "pending_resources")

    def test_headroom_is_refreshed_per_resource(self):
        companion = self.directory / "companion.MOV"
        companion.write_bytes(b"live")
        entry = self.entry(live_photo=True, path_live_photo=str(companion))

        def free(_):
            return 1000 if not self.sink.submissions else 100

        self.run_entry(entry, free=free)
        self.assertEqual(len(self.sink.submissions), 1)
        self.assertEqual(entry["last_source_issue"], "headroom")

    def test_headroom_is_refreshed_during_copy(self):
        calls = iter([1000, 100])
        entry = self.entry()
        self.run_entry(entry, free=lambda _: next(calls))
        self.assertEqual(self.sink.submissions, [])
        self.assertEqual(entry["last_source_issue"], "headroom")

    def test_declared_size_mismatch(self):
        entry = self.entry(original_filesize=5)
        self.run_entry(entry)
        self.assertEqual(self.sink.submissions, [])
        self.assertEqual(entry["last_source_issue"], "declared_size_mismatch")

    def test_dataless_source_is_never_opened(self):
        synthetic = SimpleNamespace(st_mode=0o100600, st_size=4, st_flags=0x40000000)
        with patch.object(Path, "stat", return_value=synthetic):
            with self.assertRaisesRegex(adapter.PendingResource, "dataless"):
                adapter.local_stat(self.source)

    def test_repeat_does_not_repeat_native_submission(self):
        entry = self.entry()
        self.run_entry(entry)
        self.run_entry(entry, now=3600)
        self.assertEqual(len(self.sink.submissions), 1)
        self.assertEqual(entry["status"], "imported")

    def test_unchanged_original_is_not_recopied_every_scan(self):
        entry = self.entry()
        self.run_entry(entry)
        with patch.object(adapter, "stage", side_effect=AssertionError("unnecessary copy")):
            self.run_entry(entry, now=3600)
        self.assertEqual(len(self.sink.submissions), 1)

    def test_capture_metadata_edit_updates_without_byte_reupload(self):
        entry = self.entry()
        self.run_entry(entry)
        entry["asset"]["capture_date"] = "2026-12-16T23:00:00-06:00"
        self.run_entry(entry, now=3600)
        self.assertEqual(len(self.sink.submissions), 1)
        self.assertEqual(len(self.sink.metadata_updates), 1)
        current = next(iter(entry["resources"].values()))
        self.assertEqual(current["intent"]["capture_date"], "2026-12-16T23:00:00-06:00")
        self.assertEqual(current["intent"]["original_capture_date"], DATE.isoformat())
        self.assertEqual(entry["status"], "imported")

    def test_metadata_edit_requires_remote_readback(self):
        entry = self.entry()
        self.run_entry(entry)
        entry["asset"]["capture_date"] = "2026-12-16T23:00:00-06:00"
        with patch.object(self.sink, "set_metadata", return_value={"state": "unknown"}):
            self.run_entry(entry, now=3600)
        self.assertEqual(entry["status"], "pending_resources")
        self.assertEqual(entry["last_source_issue"], "metadata_unverified")
        self.assertEqual(len(self.sink.submissions), 1)

    def test_metadata_edit_after_local_eviction_preserves_pending_byte_check(self):
        entry = self.entry()
        self.run_entry(entry)
        entry["asset"]["capture_date"] = "2026-12-16T23:00:00-06:00"
        entry["asset"]["resources"][0]["path"] = None
        self.run_entry(entry, now=3600)
        self.assertEqual(len(self.sink.metadata_updates), 1)
        self.assertEqual(len(self.sink.submissions), 1)
        self.assertEqual(entry["status"], "pending_resources")

    def test_changed_descriptor_wakes_backoff_for_newly_local_resource(self):
        initial = adapter.describe(photo("cloud"), SOURCE)
        state = adapter.discover({}, [initial], SOURCE)
        state["pending"]["cloud"]["next_attempt"] = 86400
        local = adapter.describe(photo("cloud", path=str(self.source)), SOURCE)
        state = adapter.discover(state, [local], SOURCE)
        self.assertEqual(state["pending"]["cloud"]["next_attempt"], 0)

    def test_uploaded_bytes_without_metadata_proof_remain_unresolved(self):
        entry = self.entry()
        metadata = adapter.source_metadata(entry["asset"])
        self.sink.outcome = {
            "state": "imported",
            "native_id": "synthetic",
            "sha256": hashlib.sha256(b"test").hexdigest(),
            "identity": [SOURCE, "photo-new", "original", hashlib.sha256(b"test").hexdigest()],
        }
        self.run_entry(entry)
        self.assertEqual(entry["status"], "pending_resources")
        self.assertTrue(metadata)

    def test_source_resource_version_history(self):
        entry = self.entry()
        self.run_entry(entry)
        self.source.write_bytes(b"next")
        self.run_entry(entry, now=3600)
        self.assertEqual(len(self.sink.submissions), 2)
        current = next(iter(entry["resources"].values()))
        self.assertEqual(len(current["history"]), 1)
        self.assertNotEqual(
            current["history"][0]["intent"]["identity"], current["intent"]["identity"]
        )

    def test_identical_bytes_different_uuids_are_not_deduped(self):
        self.run_entry(self.entry(uuid="first"))
        self.run_entry(self.entry(uuid="second"))
        self.assertEqual(len(self.sink.submissions), 2)
        self.assertNotEqual(
            self.sink.submissions[0][1]["identity"], self.sink.submissions[1][1]["identity"]
        )

    def test_return_to_prior_version_reuses_exact_native_receipt(self):
        entry = self.entry()
        self.run_entry(entry)
        first_id = next(iter(entry["resources"].values()))["receipt"]["native_id"]
        self.source.write_bytes(b"next")
        self.run_entry(entry, now=3600)
        self.source.write_bytes(b"test")
        self.run_entry(entry, now=7200)
        self.assertEqual(len(self.sink.submissions), 2)
        current = next(iter(entry["resources"].values()))
        self.assertEqual(current["receipt"]["native_id"], first_id)
        self.assertEqual(len(current["history"]), 1)

    def test_changing_source_is_not_submitted(self):
        entry = self.entry()
        real_fstat = adapter.os.fstat
        calls = 0

        def mutate_after_copy(fd):
            nonlocal calls
            calls += 1
            if calls == 2:
                self.source.write_bytes(b"changed")
            return real_fstat(fd)

        with patch.object(adapter.os, "fstat", side_effect=mutate_after_copy):
            self.run_entry(entry)
        self.assertEqual(self.sink.submissions, [])
        self.assertEqual(entry["last_source_issue"], "source_changed")

    def test_timeout_remains_pending_across_restart_without_repeat(self):
        entry = self.entry()
        self.sink.outcome = "timeout"
        self.run_entry(entry)
        entry = json.loads(json.dumps(entry))
        retained = next(iter(entry["resources"].values()))["staged_path"]
        self.assertTrue(Path(retained).is_file())
        self.run_entry(entry, now=60)
        self.assertEqual(len(self.sink.submissions), 1)
        self.assertEqual(entry["status"], "pending_resources")
        self.sink.recovery = "success"
        self.run_entry(entry, now=180)
        self.assertEqual(len(self.sink.submissions), 1)
        self.assertEqual(entry["status"], "imported")
        self.assertFalse(Path(retained).exists())

    def test_definitive_failure_retries_only_after_backoff(self):
        entry = self.entry()
        self.sink.outcome = "timeout"
        self.run_entry(entry)
        self.sink.recovery = {"state": "failed"}
        self.run_entry(entry, now=60)
        self.assertEqual(len(self.sink.submissions), 1)
        self.run_entry(entry, now=179)
        self.assertEqual(len(self.sink.submissions), 1)
        self.sink.outcome = None
        self.run_entry(entry, now=180)
        self.assertEqual(len(self.sink.submissions), 2)
        self.assertEqual(entry["status"], "imported")

    def test_wrong_native_identity_or_hash_never_completes(self):
        for index, outcome in enumerate(
            [
                {"state": "imported", "native_id": "wrong", "sha256": "wrong", "identity": []},
                {"state": "imported", "sha256": hashlib.sha256(b"test").hexdigest()},
            ]
        ):
            self.staging = self.directory / f"outcome-{index}"
            self.staging.mkdir(mode=0o700)
            self.sink.outcome = outcome
            entry = self.entry()
            self.run_entry(entry)
            self.assertEqual(entry["status"], "pending_resources")

    def test_checkpoint_failure_never_submits(self):
        entry = self.entry()

        def failure():
            raise RuntimeError("synthetic durable failure")

        with self.assertRaisesRegex(RuntimeError, "durable failure"):
            adapter.process(entry, self.sink, failure, self.staging, 100, 0)
        self.assertEqual(self.sink.submissions, [])
        self.assertEqual(list(self.staging.iterdir()), [])

    def test_long_pending_delay_is_bounded_not_dropped(self):
        entry = self.entry()
        entry["attempts"] = 1000000
        adapter.defer(entry, 500, "awaiting_local")
        self.assertEqual(entry["next_attempt"], 86900)
        self.assertEqual(entry["asset"]["uuid"], "photo-new")

    def test_namespace_and_timezone_boundaries(self):
        state = adapter.discover({}, [], SOURCE)
        with self.assertRaises(ValueError):
            adapter.discover(state, [], "another-library")
        with self.assertRaises(ValueError):
            adapter.describe(photo(date=DATE.replace(tzinfo=None)), SOURCE)


if __name__ == "__main__":
    unittest.main(verbosity=2)
