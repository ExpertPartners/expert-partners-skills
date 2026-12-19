"""Native protocol tests, not live platform acceptance."""

import copy
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apple_photos_native import NativeSink
import apple_photos_adapter as adapter
from test_apple_photos_adapter import photo, SOURCE


class FakeTransport:
    def __init__(self, config, data):
        self.config = config
        self.data = data
        self.asset = None
        self.calls = []
        self.values = {}
        self.timeout = False

    def cli(self, args):
        self.calls.append(args)
        if args[0] == "upload":
            name = Path(args[1]).name
            self.asset = dict(
                id="synthetic-native",
                name=name,
                size_bytes=len(self.data),
                workspace_id=self.config["workspace_id"],
                team_id=self.config["team_id"],
                parent_id=self.config["parent_id"],
                is_uploaded=True,
                manifest_id="synthetic-version",
            )
            if self.timeout:
                raise TimeoutError("synthetic ambiguous launch")
            return {"id": "synthetic-transfer"}
        if args[0] == "download":
            (Path(args[2]) / self.asset["name"]).write_bytes(self.data)
            return {"success": True}
        return {"status": "succeeded"}

    def api(self, method, endpoint, body=None):
        if endpoint == "/assets/list":
            return [copy.deepcopy(self.asset)] if self.asset else []
        if endpoint.startswith("/assets/"):
            return copy.deepcopy(self.asset)
        if method == "PUT":
            self.values[endpoint.rsplit("/", 1)[1]] = body["value"]
            return {"value": body["value"]}
        return {"values": [{"attribute_id": k, "value": v} for k, v in self.values.items()]}


class NativeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp.name)
        self.config = {
            "workspace_id": "00000000-0000-4000-8000-000000000001",
            "team_id": "00000000-0000-4000-8000-000000000002",
            "parent_id": "00000000-0000-4000-8000-000000000003",
            "provenance_attribute_id": "00000000-0000-4000-8000-000000000004",
            "reserve_bytes": 0,
        }
        self.path = self.directory / "resource-synthetic.jpg"
        self.path.write_bytes(b"test")
        self.intent = {
            "identity": ["synthetic", "uuid", "original", hashlib.sha256(b"test").hexdigest()],
            "sha256": hashlib.sha256(b"test").hexdigest(),
            "bytes": 4,
            "source_metadata": {"capture_date": "2026-12-17T00:00:00+00:00"},
        }
        self.state = {
            "native": {},
            "capacity": {
                "no_extra_spend_verified": True,
                "evidence": "synthetic",
                "expires_at": 100,
                "remaining_adapter_bytes": 4,
            },
        }
        self.snapshots = []
        self.transport = FakeTransport(self.config, b"test")
        self.sink = NativeSink(
            self.config, self.state, self.checkpoint, self.directory, self.transport, now=lambda: 10
        )

    def tearDown(self):
        self.temp.cleanup()

    def checkpoint(self):
        self.snapshots.append(copy.deepcopy(self.state))

    def known_receipt(self):
        return dict(
            sha256=self.intent["sha256"],
            bytes=4,
            native_id="00000000-0000-4000-8000-0000000000aa",
            verified_manifest_id="synthetic-version",
            name="apple-photos-prior.jpg",
        )

    def prior_asset(self, provenance_sha=None):
        receipt = self.known_receipt()
        self.transport.asset = dict(
            id=receipt["native_id"],
            name=receipt["name"],
            size_bytes=4,
            workspace_id=self.config["workspace_id"],
            team_id=self.config["team_id"],
            parent_id=self.config["parent_id"],
            is_uploaded=True,
            manifest_id="synthetic-version",
        )
        self.transport.values[self.config["provenance_attribute_id"]] = adapter.canonical(
            {"identity": ["other"], "sha256": provenance_sha or receipt["sha256"]}
        )
        return receipt

    def test_adopt_known_records_this_source_without_upload(self):
        receipt = self.prior_asset()
        result = self.sink.adopt_known(receipt, self.intent)
        self.assertTrue(adapter.verified(result, self.intent))
        self.assertTrue(result["deduplicated_known_receipt"])
        self.assertEqual(result["native_id"], receipt["native_id"])
        self.assertEqual(self.transport.calls, [])
        self.assertEqual(self.state["capacity"]["remaining_adapter_bytes"], 4)
        provenance = adapter.canonical(
            {
                "identity": self.intent["identity"],
                "sha256": self.intent["sha256"],
                "source_metadata": self.intent["source_metadata"],
            }
        )
        self.assertEqual(self.transport.values[self.config["provenance_attribute_id"]], provenance)
        record = next(iter(self.state["native"].values()))
        self.assertEqual(record["status"], "imported")
        self.assertNotIn("upload_path", record)
        edited = copy.deepcopy(self.intent)
        edited["source_metadata"] = {"capture_date": "2026-12-18T00:00:00+00:00"}
        self.assertTrue(
            adapter.verified(self.sink.set_metadata(receipt["native_id"], edited), edited)
        )
        self.assertEqual(
            self.sink.submit(self.path, self.intent)["native_id"], receipt["native_id"]
        )
        self.assertEqual(self.transport.calls, [])

    def test_adopt_known_refuses_other_bytes(self):
        receipt = self.prior_asset()
        other = {**self.intent, "sha256": "0" * 64}
        self.assertEqual(self.sink.adopt_known(receipt, other), {"state": "unverified"})
        self.assertEqual(self.state["native"], {})

    def test_adopt_known_refuses_changed_moved_or_unprovenanced_assets(self):
        for change in ("manifest_id", "parent_id", "size_bytes", "provenance", "missing"):
            receipt = self.prior_asset("0" * 64 if change == "provenance" else None)
            if change == "manifest_id":
                self.transport.asset["manifest_id"] = "edited"
            elif change == "parent_id":
                self.transport.asset["parent_id"] = "elsewhere"
            elif change == "size_bytes":
                self.transport.asset["size_bytes"] = 5
            elif change == "missing":
                self.transport.asset = {}
            self.assertEqual(
                self.sink.adopt_known(receipt, self.intent), {"state": "unverified"}, change
            )
            self.assertEqual(self.state["native"], {})

    def test_exact_native_bytes_metadata_and_no_repeat(self):
        result = self.sink.submit(self.path, self.intent)
        self.assertEqual(result["state"], "imported")
        self.assertEqual(result["sha256"], self.intent["sha256"])
        self.assertEqual(next(iter(self.snapshots[0]["native"].values()))["status"], "launching")
        self.assertEqual(self.state["capacity"]["remaining_adapter_bytes"], 0)
        self.assertFalse(list(self.sink.uploads.iterdir()))
        self.sink.submit(self.path, self.intent)
        self.assertEqual(len([x for x in self.transport.calls if x[0] == "upload"]), 1)
        self.assertEqual(len([x for x in self.transport.calls if x[0] == "download"]), 1)

    def test_capacity_refusal_then_restored_allowance_resumes_adapter(self):
        asset = adapter.describe(photo(path=str(self.path)), SOURCE)
        asset["inventory_verified"] = True
        entry = dict(asset=asset, resources={}, attempts=0, next_attempt=0)
        staging = self.directory / "staging"
        staging.mkdir()
        self.state["capacity"]["remaining_adapter_bytes"] = 0
        adapter.process(entry, self.sink, self.checkpoint, staging, 0, 0)
        self.assertEqual(self.transport.calls, [])
        self.state["capacity"]["remaining_adapter_bytes"] = 4
        adapter.process(entry, self.sink, self.checkpoint, staging, 0, 60)
        self.assertEqual(entry["status"], "imported")
        self.assertEqual(len([x for x in self.transport.calls if x[0] == "upload"]), 1)

    def test_lookup_failure_is_definitively_before_launch(self):
        with patch.object(self.transport, "api", side_effect=TimeoutError("synthetic")):
            with self.assertRaises(adapter.SubmissionRefused):
                self.sink.submit(self.path, self.intent)
        self.assertEqual(self.state["native"], {})
        self.assertEqual(self.transport.calls, [])
        self.assertEqual(self.sink.submit(self.path, self.intent)["state"], "imported")

    def test_ambiguous_launch_recovers_after_restart_without_upload_repeat(self):
        self.transport.timeout = True
        with self.assertRaises(TimeoutError):
            self.sink.submit(self.path, self.intent)
        state = copy.deepcopy(self.state)
        restarted = NativeSink(
            self.config, state, self.checkpoint, self.directory, self.transport, now=lambda: 10
        )
        self.assertEqual(restarted.recover(self.intent)["state"], "imported")
        self.assertEqual(len([x for x in self.transport.calls if x[0] == "upload"]), 1)

    def test_wrong_bytes_never_complete(self):
        self.transport.data = b"fail"
        with self.assertRaisesRegex(RuntimeError, "bytes"):
            self.sink.submit(self.path, self.intent)
        self.assertTrue(list(self.sink.uploads.iterdir()))

    def test_wrong_destination_never_complete(self):
        self.transport.timeout = True
        with self.assertRaises(TimeoutError):
            self.sink.submit(self.path, self.intent)
        self.transport.asset["team_id"] = "wrong"
        self.assertNotEqual(self.sink.recover(self.intent)["state"], "imported")

    def test_capacity_expiry_budget_and_missing_evidence_refuse_before_upload(self):
        for field, value in [
            ("expires_at", 0),
            ("remaining_adapter_bytes", 3),
            ("evidence", ""),
            ("no_extra_spend_verified", False),
        ]:
            old = self.state["capacity"][field]
            self.state["capacity"][field] = value
            with self.assertRaises(RuntimeError):
                self.sink.submit(self.path, self.intent)
            self.state["capacity"][field] = old
        self.assertEqual(self.transport.calls, [])


if __name__ == "__main__":
    unittest.main()
