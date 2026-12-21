"""Exercise the real runner and installer on synthetic private state."""

from contextlib import closing
import hashlib
import json
from pathlib import Path
import plistlib
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import apple_photos_adapter as adapter
from apple_photos_state import RuntimeState
import install
import run
from test_apple_photos_adapter import photo, SOURCE, SyntheticSink


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp.name)
        self.store = RuntimeState(self.directory / "runtime")
        self.config = {
            "library": str(self.directory / "library"),
            "source": SOURCE,
            "reserve_bytes": 0,
            "transfer_enabled": False,
        }
        self.store.initialize(self.config)

    def tearDown(self):
        self.temp.cleanup()

    def test_invalid_known_receipts_fail_closed_before_credentials(self):
        valid = dict(
            sha256="a" * 64,
            bytes=4,
            native_id="00000000-0000-4000-8000-0000000000aa",
            verified_manifest_id="manifest",
            name="prior.jpeg",
        )
        self.assertEqual(run.known_receipts({"known_native_receipts": [valid]}), [valid])
        self.assertEqual(run.known_receipts({}), [])
        for bad in (
            {**valid, "sha256": "A" * 64},
            {**valid, "bytes": 0},
            {**valid, "native_id": "x"},
            {**valid, "native_id": valid["native_id"].upper()},
        ):
            with self.assertRaises(ValueError):
                run.known_receipts({"known_native_receipts": [bad]})
        state = self.store.load()
        state["config"].update(transfer_enabled=True, known_native_receipts=[{**valid, "bytes": 0}])
        self.store.save(state)
        with self.assertRaises(ValueError):
            run.run(
                self.store,
                catalog_reader=lambda *_: [],
                credential_reader=lambda *_: self.fail("credential read"),
            )

    def test_scan_only_discovers_whole_library_without_credentials(self):
        catalog = [adapter.describe(photo("old"), SOURCE)]
        result = run.run(
            self.store,
            catalog_reader=lambda *_: catalog,
            credential_reader=lambda *_: self.fail("credential read"),
        )
        self.assertEqual(result["mode"], "scan_only")
        self.assertIn("old", self.store.load()["catalog"]["pending"])
        run.run(self.store, catalog_reader=lambda *_: [])
        self.assertIn("old", self.store.load()["catalog"]["pending"])

    def test_scan_readiness_reads_only_exact_team_without_sink(self):
        state = self.store.load()
        state["config"].update(
            verify_team_read=True,
            team_id="00000000-0000-4000-8000-000000000001",
            workspace_id="00000000-0000-4000-8000-000000000002",
        )
        self.store.save(state)
        calls = []

        def api(method, endpoint):
            calls.append((method, endpoint))
            return {
                "id": state["config"]["team_id"],
                "workspace_id": state["config"]["workspace_id"],
                "is_active": True,
                "name": "private name must not escape",
            }

        with patch.object(adapter, "process", side_effect=AssertionError("media processing")):
            result = run.run(
                self.store,
                catalog_reader=lambda *_: [adapter.describe(photo("old"), SOURCE)],
                credential_reader=lambda *_: "synthetic",
                transport_factory=lambda *_: SimpleNamespace(api=api),
                sink_factory=lambda *_: self.fail("sink created"),
                now=lambda: 10,
            )
        self.assertEqual(calls, [("GET", "/teams/" + state["config"]["team_id"])])
        self.assertEqual(result["team_read"], "verified")
        self.assertEqual(self.store.load()["last_team_read"], {"status": "verified", "at": 10})
        self.assertNotIn("private name", json.dumps(result))
        self.assertFalse((self.store.directory / "staging").exists())

    def test_scan_readiness_rejects_wrong_team_and_retains_catalog_checkpoint(self):
        state = self.store.load()
        state["config"].update(
            verify_team_read=True,
            team_id="00000000-0000-4000-8000-000000000001",
            workspace_id="00000000-0000-4000-8000-000000000002",
        )
        self.store.save(state)
        for response in (
            {},
            {"id": state["config"]["team_id"], "workspace_id": "wrong", "is_active": True},
            {
                "id": state["config"]["team_id"],
                "workspace_id": state["config"]["workspace_id"],
                "is_active": False,
            },
        ):
            with self.subTest(response=response), self.assertRaises(RuntimeError):
                run.run(
                    self.store,
                    catalog_reader=lambda *_: [adapter.describe(photo("old"), SOURCE)],
                    credential_reader=lambda *_: "synthetic",
                    transport_factory=lambda *_: SimpleNamespace(api=lambda *_: response),
                )
        self.assertIn("old", self.store.load()["catalog"]["pending"])
        self.assertNotIn("last_team_read", self.store.load())

    def test_runner_real_transfer_entrypoint_restart_and_no_repeat(self):
        path = self.directory / "original.jpg"
        path.write_bytes(b"test")
        asset = adapter.describe(photo(path=str(path)), SOURCE)
        asset["inventory_verified"] = True
        state = self.store.load()
        state["config"]["transfer_enabled"] = True
        self.store.save(state)
        sink = SyntheticSink()
        factory = lambda *_: sink
        for _ in range(2):
            result = run.run(
                RuntimeState(self.store.directory),
                catalog_reader=lambda *_: [asset],
                sink_factory=factory,
                credential_reader=lambda *_: "synthetic",
                now=lambda: 1,
            )
        self.assertEqual(result["counts"], {"imported": 1})
        self.assertEqual(len(sink.submissions), 1)

    def test_proof_pair_excludes_backfill_and_other_new_assets_on_repeat(self):
        path = self.directory / "original.jpg"
        path.write_bytes(b"test")
        assets = [
            adapter.describe(photo("old", path=str(path)), SOURCE),
            adapter.describe(photo("proof-photo", path=str(path), fingerprint="photo-v1"), SOURCE),
            adapter.describe(
                photo("proof-video", path=str(path), fingerprint="video-v1", ismovie=True), SOURCE
            ),
            adapter.describe(photo("other-new", path=str(path)), SOURCE),
        ]
        for asset in assets:
            asset["inventory_verified"] = True
        state = self.store.load()
        state["catalog"] = adapter.discover({}, assets[:1], SOURCE)
        state["config"].update(
            transfer_enabled=True,
            proof_assets={
                "photo": {"uuid": "proof-photo", "fingerprint": "photo-v1"},
                "video": {"uuid": "proof-video", "fingerprint": "video-v1"},
            },
        )
        self.store.save(state)
        sink = SyntheticSink()
        checked = []
        unchanged_import = run.unchanged_import

        def track_unchanged(entry):
            checked.append(entry["asset"]["uuid"])
            return unchanged_import(entry)

        for _ in range(2):
            with patch.object(run, "unchanged_import", side_effect=track_unchanged):
                run.run(
                    RuntimeState(self.store.directory),
                    catalog_reader=lambda *_: assets,
                    sink_factory=lambda *_: sink,
                    credential_reader=lambda *_: "synthetic",
                    now=lambda: 1,
                )
        self.assertEqual(
            {intent["identity"][1] for _, intent in sink.submissions},
            {"proof-photo", "proof-video"},
        )
        self.assertEqual(len(sink.submissions), 2)
        self.assertEqual(set(checked), {"proof-photo", "proof-video"})
        pending = self.store.load()["catalog"]["pending"]
        self.assertEqual(set(pending), {"old", "proof-photo", "proof-video", "other-new"})
        self.assertNotEqual(pending["old"].get("status"), "imported")
        self.assertNotEqual(pending["other-new"].get("status"), "imported")

    def test_proof_pair_refuses_missing_changed_or_unverified_inventory_before_credentials(self):
        path = self.directory / "original.jpg"
        path.write_bytes(b"test")
        image = adapter.describe(photo("image", path=str(path), fingerprint="image-v1"), SOURCE)
        video = adapter.describe(
            photo("video", path=str(path), fingerprint="video-v1", ismovie=True), SOURCE
        )
        image["inventory_verified"] = video["inventory_verified"] = True
        proof = {
            "photo": {"uuid": "image", "fingerprint": "image-v1"},
            "video": {"uuid": "video", "fingerprint": "video-v1"},
        }
        cases = [
            ({}, [image, video]),
            ([], [image, video]),
            ({"audio": proof["photo"]}, [image, video]),
            ({**proof, "extra": proof["photo"]}, [image, video]),
            ({"photo": {**proof["photo"], "fingerprint": "changed"}}, [image, video]),
            ({"video": proof["photo"]}, [image, video]),
            ({"photo": proof["photo"]}, [{**image, "inventory_verified": False}, video]),
            ({**proof, "video": {"uuid": "image", "fingerprint": "image-v1"}}, [image, video]),
            (proof, [image]),
            (proof, [image, {**video, "fingerprint": "changed"}]),
            (proof, [image, {**video, "inventory_verified": False}]),
            (proof, [image, video, video]),
            (
                {
                    **proof,
                    "photo": {"uuid": "video", "fingerprint": "video-v1"},
                },
                [image, video],
            ),
        ]
        for selection, assets in cases:
            with self.subTest(selection=selection, assets=len(assets)):
                state = self.store.load()
                state["config"].update(transfer_enabled=True, proof_assets=selection)
                state["catalog"] = {}
                self.store.save(state)
                with self.assertRaises(ValueError):
                    run.run(
                        self.store,
                        catalog_reader=lambda *_: assets,
                        credential_reader=lambda *_: self.fail("credential read"),
                        sink_factory=lambda *_: self.fail("sink created"),
                    )
                self.assertFalse((self.store.directory / "staging").exists())

    def test_proof_pair_requires_current_scan_not_only_retained_pending_entry(self):
        path = self.directory / "original.jpg"
        path.write_bytes(b"test")
        image = adapter.describe(photo("image", path=str(path), fingerprint="image-v1"), SOURCE)
        video = adapter.describe(
            photo("video", path=str(path), fingerprint="video-v1", ismovie=True), SOURCE
        )
        image["inventory_verified"] = video["inventory_verified"] = True
        state = self.store.load()
        state["catalog"] = adapter.discover({}, [video], SOURCE)
        state["config"].update(
            transfer_enabled=True,
            proof_assets={
                "photo": {"uuid": "image", "fingerprint": "image-v1"},
                "video": {"uuid": "video", "fingerprint": "video-v1"},
            },
        )
        self.store.save(state)
        with self.assertRaises(ValueError):
            run.run(
                self.store,
                catalog_reader=lambda *_: [image],
                credential_reader=lambda *_: self.fail("credential read"),
                sink_factory=lambda *_: self.fail("sink created"),
            )
        self.assertFalse((self.store.directory / "staging").exists())
        self.assertIn("video", self.store.load()["catalog"]["pending"])

    def test_proof_pair_keeps_prior_native_receipt_and_no_repeat(self):
        photo_path = self.directory / "proof.jpg"
        video_path = self.directory / "proof.mov"
        photo_path.write_bytes(b"test")
        video_path.write_bytes(b"clip!")
        image = adapter.describe(
            photo("image", path=str(photo_path), fingerprint="image-v1"), SOURCE
        )
        video = adapter.describe(
            photo(
                "video",
                path=str(video_path),
                fingerprint="video-v1",
                ismovie=True,
                original_filesize=5,
            ),
            SOURCE,
        )
        image["inventory_verified"] = video["inventory_verified"] = True
        prior = {
            "sha256": hashlib.sha256(b"test").hexdigest(),
            "bytes": 4,
            "native_id": "00000000-0000-4000-8000-0000000000aa",
            "verified_manifest_id": "manifest",
            "name": "prior-photo.jpeg",
        }
        state = self.store.load()
        state["config"].update(
            transfer_enabled=True,
            known_native_receipts=[prior],
            proof_assets={
                "photo": {"uuid": "image", "fingerprint": "image-v1"},
                "video": {"uuid": "video", "fingerprint": "video-v1"},
            },
        )
        self.store.save(state)
        sink = SyntheticSink()
        sink.known = "verified"
        for _ in range(2):
            run.run(
                RuntimeState(self.store.directory),
                catalog_reader=lambda *_: [image, video],
                sink_factory=lambda *_: sink,
                credential_reader=lambda *_: "synthetic",
                now=lambda: 1,
            )
        self.assertEqual(len(sink.known_checks), 1)
        self.assertEqual(len(sink.submissions), 1)
        self.assertEqual(sink.submissions[0][1]["identity"][1], "video")
        self.assertTrue(
            self.store.load()["catalog"]["pending"]["image"]["resources"][
                image["resources"][0]["key"]
            ]["receipt"]["deduplicated_known_receipt"]
        )

    def proof_catalog(self):
        path = self.directory / "proof.sqlite"
        image = self.directory / "proof.jpg"
        video = self.directory / "proof.mov"
        image.write_bytes(b"test")
        video.write_bytes(b"clip!")
        photos = [
            photo("image", path=str(image), fingerprint="image-v1"),
            photo(
                "video", path=str(video), fingerprint="video-v1", ismovie=True, original_filesize=0
            ),
            photo("old", path=str(image)),
            photo("other-new", path=str(image)),
        ]
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(
                "CREATE TABLE ZASSET(Z_PK integer,ZUUID text,ZKIND integer,ZKINDSUBTYPE integer)"
            )
            db.execute(
                "CREATE TABLE ZINTERNALRESOURCE(ZASSET integer,ZRESOURCETYPE integer,"
                "ZDATASTORESUBTYPE integer,ZDATALENGTH integer)"
            )
            for index, item in enumerate(photos, 1):
                db.execute(
                    "INSERT INTO ZASSET VALUES(?,?,?,0)", (index, item.uuid, int(item.ismovie))
                )
                db.execute(
                    "INSERT INTO ZINTERNALRESOURCE VALUES(?,?,1,?)",
                    (index, int(item.ismovie), 5 if item.ismovie else 4),
                )
        photosdb = SimpleNamespace(db_path=str(path), photos=lambda: photos)
        state = self.store.load()
        state["config"].update(
            library=str(path),
            transfer_enabled=True,
            proof_assets={
                "photo": {"uuid": "image", "fingerprint": "image-v1"},
                "video": {"uuid": "video", "fingerprint": "video-v1"},
            },
        )
        state["catalog"] = adapter.discover({}, [adapter.describe(photos[2], SOURCE)], SOURCE)
        self.store.save(state)
        return path, photos, SimpleNamespace(PhotosDB=lambda **_: photosdb)

    def test_real_reader_proof_pair_adopts_receipt_excludes_backfill_and_no_repeat(self):
        _, _, module = self.proof_catalog()
        state = self.store.load()
        state["config"]["known_native_receipts"] = [
            {
                "sha256": hashlib.sha256(b"test").hexdigest(),
                "bytes": 4,
                "native_id": "00000000-0000-4000-8000-0000000000aa",
                "verified_manifest_id": "manifest",
                "name": "prior-photo.jpeg",
            }
        ]
        self.store.save(state)
        sink = SyntheticSink()
        sink.known = "verified"
        with patch.dict(sys.modules, {"osxphotos": module}):
            for _ in range(2):
                run.run(
                    RuntimeState(self.store.directory),
                    sink_factory=lambda *_: sink,
                    credential_reader=lambda *_: "synthetic",
                    now=lambda: 1,
                )
        self.assertEqual(len(sink.known_checks), 1)
        self.assertEqual(len(sink.submissions), 1)
        self.assertEqual(sink.submissions[0][1]["identity"][1], "video")
        pending = self.store.load()["catalog"]["pending"]
        self.assertEqual(pending["image"]["status"], "imported")
        self.assertEqual(pending["video"]["status"], "imported")
        self.assertEqual(pending["video"]["asset"]["resources"][0]["expected_bytes"], 5)
        for uuid in ("old", "other-new"):
            self.assertEqual(pending[uuid]["resources"], {})
            self.assertNotEqual(pending[uuid].get("status"), "imported")
        self.assertTrue(pending["old"]["backfill"])

    def test_photo_only_stage_processes_only_selected_photo_and_no_repeat(self):
        path = self.directory / "original.jpg"
        path.write_bytes(b"test")
        assets = [
            adapter.describe(photo("old", path=str(path)), SOURCE),
            adapter.describe(photo("proof-photo", path=str(path), fingerprint="photo-v1"), SOURCE),
            adapter.describe(
                photo("unverified-video", path=str(path), fingerprint="video-v1", ismovie=True),
                SOURCE,
            ),
            adapter.describe(photo("other-new", path=str(path)), SOURCE),
        ]
        for asset in assets:
            asset["inventory_verified"] = asset["media_type"] == "photo"
        state = self.store.load()
        state["catalog"] = adapter.discover({}, assets[:1], SOURCE)
        state["config"].update(
            transfer_enabled=True,
            proof_assets={"photo": {"uuid": "proof-photo", "fingerprint": "photo-v1"}},
        )
        self.store.save(state)
        sink = SyntheticSink()
        for _ in range(2):
            run.run(
                RuntimeState(self.store.directory),
                catalog_reader=lambda *_: assets,
                sink_factory=lambda *_: sink,
                credential_reader=lambda *_: "synthetic",
                now=lambda: 1,
            )
        self.assertEqual([intent["identity"][1] for _, intent in sink.submissions], ["proof-photo"])
        pending = self.store.load()["catalog"]["pending"]
        self.assertEqual(pending["proof-photo"]["status"], "imported")
        for uuid in ("old", "unverified-video", "other-new"):
            self.assertEqual(pending[uuid]["resources"], {})
            self.assertNotEqual(pending[uuid].get("status"), "imported")
        self.assertTrue(pending["old"]["backfill"])

    def test_real_reader_photo_only_stage_adopts_receipt_while_video_stays_pending(self):
        _, _, module = self.proof_catalog()
        state = self.store.load()
        state["config"]["proof_assets"] = {"photo": {"uuid": "image", "fingerprint": "image-v1"}}
        state["config"]["known_native_receipts"] = [
            {
                "sha256": hashlib.sha256(b"test").hexdigest(),
                "bytes": 4,
                "native_id": "00000000-0000-4000-8000-0000000000aa",
                "verified_manifest_id": "manifest",
                "name": "prior-photo.jpeg",
            }
        ]
        self.store.save(state)
        with closing(sqlite3.connect(self.directory / "proof.sqlite")) as db, db:
            db.execute("INSERT INTO ZINTERNALRESOURCE VALUES(2,0,4,3)")
        sink = SyntheticSink()
        sink.known = "verified"
        with patch.dict(sys.modules, {"osxphotos": module}):
            for _ in range(2):
                run.run(
                    RuntimeState(self.store.directory),
                    sink_factory=lambda *_: sink,
                    credential_reader=lambda *_: "synthetic",
                    now=lambda: 1,
                )
        self.assertEqual(len(sink.known_checks), 1)
        self.assertEqual(sink.submissions, [])
        pending = self.store.load()["catalog"]["pending"]
        self.assertEqual(pending["image"]["status"], "imported")
        self.assertFalse(pending["video"]["asset"]["inventory_verified"])
        for uuid in ("video", "old", "other-new"):
            self.assertEqual(pending[uuid]["resources"], {})
            self.assertNotEqual(pending[uuid].get("status"), "imported")
        self.assertTrue(pending["old"]["backfill"])

    SIX_ROWS = [(0, 4, 49424), (0, 5, 29760), (1, 1, 5), (1, 6, 5), (1, 7, 18757), (14, 0, 19924)]

    def original_scope_catalog(self, rows=SIX_ROWS):
        path, photos, module = self.proof_catalog()
        for flag in adapter.ORIGINAL_ONLY_FALSE_FLAGS:
            setattr(photos[1], flag, False)
        for companion in (
            "path_edited",
            "adjustments_path",
            "path_live_photo",
            "path_edited_live_photo",
            "path_raw",
        ):
            setattr(photos[1], companion, None)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("DELETE FROM ZINTERNALRESOURCE WHERE ZASSET=2")
            db.executemany("INSERT INTO ZINTERNALRESOURCE VALUES(2,?,?,?)", rows)
        state = self.store.load()
        state["config"]["proof_assets"]["video"]["scope"] = "original_resource"
        self.store.save(state)
        return path, photos, module

    def test_original_resource_scope_records_partial_receipt_without_completion(self):
        _, _, module = self.original_scope_catalog()
        sink = SyntheticSink()
        with patch.dict(sys.modules, {"osxphotos": module}):
            for _ in range(2):
                result = run.run(
                    RuntimeState(self.store.directory),
                    sink_factory=lambda *_: sink,
                    credential_reader=lambda *_: "synthetic",
                    now=lambda: 1,
                )
        videos = [i for _, i in sink.submissions if i["identity"][1] == "video"]
        self.assertEqual(len(videos), 1)
        self.assertEqual(videos[0]["identity"][2], "original")
        self.assertEqual(videos[0]["sha256"], hashlib.sha256(b"clip!").hexdigest())
        self.assertEqual(len(sink.submissions), 2)
        pending = self.store.load()["catalog"]["pending"]
        video = pending["video"]
        self.assertEqual(video["status"], "awaiting_inventory")
        self.assertFalse(video["asset"]["inventory_verified"])
        self.assertTrue(video["asset"]["original_resource_verified"])
        self.assertEqual(
            video["asset"]["unclassified_resources"],
            [[0, 4], [0, 5], [1, 6], [1, 7], [14, 0]],
        )
        key = adapter.key_for(SOURCE, "video", "original")
        self.assertEqual(list(video["resources"]), [key])
        self.assertEqual(video["resources"][key]["status"], "imported")
        self.assertNotIn("original_resource_verified", videos[0]["source_metadata"])
        self.assertEqual(pending["image"]["status"], "imported")
        self.assertNotIn("imported", {pending[u].get("status") for u in ("old", "other-new")})
        self.assertEqual(result["counts"].get("imported"), 1)

    def test_original_resource_scope_adopts_known_receipt_and_stays_partial(self):
        _, _, module = self.original_scope_catalog()
        state = self.store.load()
        state["config"]["known_native_receipts"] = [
            {
                "sha256": hashlib.sha256(b"clip!").hexdigest(),
                "bytes": 5,
                "native_id": "00000000-0000-4000-8000-0000000000bb",
                "verified_manifest_id": "manifest",
                "name": "prior-video.mov",
            }
        ]
        self.store.save(state)
        sink = SyntheticSink()
        sink.known = "verified"
        with patch.dict(sys.modules, {"osxphotos": module}):
            for _ in range(2):
                run.run(
                    RuntimeState(self.store.directory),
                    sink_factory=lambda *_: sink,
                    credential_reader=lambda *_: "synthetic",
                    now=lambda: 1,
                )
        self.assertEqual(len(sink.known_checks), 1)
        self.assertEqual([i["identity"][1] for _, i in sink.submissions], ["image"])
        video = self.store.load()["catalog"]["pending"]["video"]
        self.assertEqual(video["status"], "awaiting_inventory")
        receipt = video["resources"][adapter.key_for(SOURCE, "video", "original")]["receipt"]
        self.assertTrue(receipt["deduplicated_known_receipt"])

    def test_original_resource_scope_refuses_unsupported_semantics_before_credentials(self):
        path, photos, module = self.original_scope_catalog()
        baseline = {f: getattr(photos[1], f) for f in adapter.ORIGINAL_ONLY_FALSE_FLAGS}
        flag_cases = [{f: True} for f in adapter.ORIGINAL_ONLY_FALSE_FLAGS] + [
            {"shared": None},
            {"syndicated": None},
            {"original_adjustments_path": str(self.directory / "adjustments")},
            {"original_filesize": 6},
        ]
        row_cases = [
            [*self.SIX_ROWS, (1, 1, 5)],
            [r for r in self.SIX_ROWS if r[:2] != (1, 1)],
            [(0, 1, 5), *[r for r in self.SIX_ROWS if r[:2] != (1, 1)]],
        ]
        selector_cases = [
            {"video": {"uuid": "video", "fingerprint": "video-v1"}},
            {"video": {"uuid": "video", "fingerprint": "video-v1", "scope": "full"}},
            {"photo": {"uuid": "image", "fingerprint": "image-v1", "scope": "original_resource"}},
        ]
        cases = (
            [("flags", c, None, None) for c in flag_cases]
            + [("rows", {}, rows, None) for rows in row_cases]
            + [("selector", {}, None, s) for s in selector_cases]
            + [("subtype", {}, None, "subtype100")]
        )
        for name, changes, rows, selector in cases:
            with self.subTest(name=name, changes=changes, rows=rows, selector=selector):
                for field, value in {
                    **baseline,
                    "original_filesize": 0,
                    "original_adjustments_path": None,
                    **changes,
                }.items():
                    setattr(photos[1], field, value)
                with closing(sqlite3.connect(path)) as db, db:
                    db.execute("DELETE FROM ZINTERNALRESOURCE WHERE ZASSET=2")
                    db.executemany(
                        "INSERT INTO ZINTERNALRESOURCE VALUES(2,?,?,?)", rows or self.SIX_ROWS
                    )
                    db.execute(
                        "UPDATE ZASSET SET ZKINDSUBTYPE=? WHERE Z_PK=2",
                        (100 if selector == "subtype100" else 0,),
                    )
                state = self.store.load()
                state["config"]["proof_assets"] = (
                    selector
                    if isinstance(selector, dict)
                    else {
                        "video": {
                            "uuid": "video",
                            "fingerprint": "video-v1",
                            "scope": "original_resource",
                        }
                    }
                )
                self.store.save(state)
                with patch.dict(sys.modules, {"osxphotos": module}), self.assertRaises(ValueError):
                    run.run(
                        self.store,
                        credential_reader=lambda *_: self.fail("credential read"),
                        sink_factory=lambda *_: self.fail("sink created"),
                    )
                self.assertFalse((self.store.directory / "staging").exists())
                pending = self.store.load()["catalog"]["pending"]
                self.assertFalse(pending["video"]["asset"]["inventory_verified"])
                self.assertTrue(all(not item["resources"] for item in pending.values()))

    def test_real_reader_proof_pair_refuses_unknown_or_incomplete_video_before_credentials(self):
        path, photos, module = self.proof_catalog()
        cases = [
            ("INSERT INTO ZINTERNALRESOURCE VALUES(2,0,4,3)", ()),
            ("INSERT INTO ZINTERNALRESOURCE VALUES(2,1,6,3)", ()),
            ("INSERT INTO ZINTERNALRESOURCE VALUES(2,14,0,3)", ()),
            ("INSERT INTO ZINTERNALRESOURCE VALUES(2,1,1,5)", ()),
            ("UPDATE ZASSET SET ZKINDSUBTYPE=100 WHERE Z_PK=2", ()),
            ("UPDATE ZASSET SET ZKIND=0 WHERE Z_PK=2", ()),
            ("UPDATE ZINTERNALRESOURCE SET ZDATALENGTH=0 WHERE ZASSET=2", ()),
            ("UPDATE ZINTERNALRESOURCE SET ZDATASTORESUBTYPE=8 WHERE ZASSET=2", ()),
            ("DELETE FROM ZINTERNALRESOURCE WHERE ZASSET=2", ()),
        ]
        for statement, parameters in cases:
            with self.subTest(statement=statement):
                with closing(sqlite3.connect(path)) as db, db:
                    db.execute("DELETE FROM ZINTERNALRESOURCE WHERE ZASSET=2")
                    db.execute("INSERT INTO ZINTERNALRESOURCE VALUES(2,1,1,5)")
                    db.execute("UPDATE ZASSET SET ZKIND=1,ZKINDSUBTYPE=0 WHERE Z_PK=2")
                    db.execute(statement, parameters)
                with patch.dict(sys.modules, {"osxphotos": module}), self.assertRaises(ValueError):
                    run.run(
                        self.store,
                        credential_reader=lambda *_: self.fail("credential read"),
                        sink_factory=lambda *_: self.fail("sink created"),
                    )
                self.assertFalse((self.store.directory / "staging").exists())
                pending = self.store.load()["catalog"]["pending"]
                self.assertFalse(pending["video"]["asset"]["inventory_verified"])
                self.assertTrue(all(not item["resources"] for item in pending.values()))

        with closing(sqlite3.connect(path)) as db, db:
            db.execute("INSERT INTO ZINTERNALRESOURCE VALUES(2,1,1,5)")
        for changes in (
            {"original_filesize": 6},
            {"path": None},
            {"hasadjustments": True, "path_edited": None, "adjustments_path": None},
            {"original_adjustments_path": str(self.directory / "missing-adjustments")},
        ):
            with self.subTest(changes=changes):
                photos[1] = photo(
                    "video",
                    path=str(self.directory / "proof.mov"),
                    fingerprint="video-v1",
                    ismovie=True,
                    original_filesize=0,
                )
                for field, value in changes.items():
                    setattr(photos[1], field, value)
                with patch.dict(sys.modules, {"osxphotos": module}), self.assertRaises(ValueError):
                    run.run(
                        self.store,
                        credential_reader=lambda *_: self.fail("credential read"),
                        sink_factory=lambda *_: self.fail("sink created"),
                    )
                self.assertFalse((self.store.directory / "staging").exists())

    def test_real_reader_unreadable_proof_resource_refuses_before_staging_or_credentials(self):
        _, _, module = self.proof_catalog()
        events = []
        private_directory = run.private_directory

        def track_staging(path):
            events.append("staging")
            return private_directory(path)

        def refuse_credentials(*_):
            events.append("credentials")
            raise RuntimeError("credential reader must not run")

        for name in ("proof.jpg", "proof.mov"):
            path = self.directory / name
            with self.subTest(name=name):
                path.chmod(0)
                try:
                    with self.assertRaises(PermissionError):
                        path.open("rb")
                    with (
                        patch.dict(sys.modules, {"osxphotos": module}),
                        patch.object(run, "private_directory", side_effect=track_staging),
                        self.assertRaisesRegex(ValueError, "not locally readable"),
                    ):
                        run.run(
                            self.store,
                            credential_reader=refuse_credentials,
                            sink_factory=lambda *_: self.fail("sink created"),
                        )
                    self.assertEqual(events, [])
                    self.assertFalse((self.store.directory / "staging").exists())
                    pending = self.store.load()["catalog"]["pending"]
                    self.assertTrue(all(not item["resources"] for item in pending.values()))
                finally:
                    path.chmod(0o600)

    def test_real_reader_six_row_video_inventory_remains_pending(self):
        path, photos, module = self.proof_catalog()
        shapes = [
            [
                (0, 4, 49424, 0, -1, 65741, 3, 414, 736, 1, None),
                (0, 5, 29760, 0, -1, 65743, 3, 311, 553, 1, None),
                (1, 1, 36973, 0, 1, 0, 3, 414, 736, 3, "avc1"),
                (1, 6, 36973, 0, -1, 131079, 3, 414, 736, 3, None),
                (1, 7, 18757, 0, -1, 131081, 3, 360, 640, 3, None),
                (14, 0, 19924, 3, 1, 327689, 0, 0, 0, 0, None),
            ],
            [
                (0, 4, 25200, 0, -1, 65741, 3, 768, 960, 1, None),
                (0, 5, 10654, 0, -1, 65743, 3, 371, 464, 1, None),
                (1, 1, 275854, 0, 1, 0, 3, 768, 960, 3, "hvc1"),
                (1, 6, 488891, 0, -1, 131079, 3, 768, 960, 3, None),
                (1, 7, 349945, 0, -1, 131081, 3, 512, 640, 3, None),
                (14, 0, 17149, 3, 1, 327689, 0, 0, 0, 0, None),
            ],
        ]
        with closing(sqlite3.connect(path)) as db, db:
            for name in (
                "ZVERSION",
                "ZLOCALAVAILABILITY",
                "ZRECIPEID",
                "ZCLOUDLOCALSTATE",
                "ZUNORIENTEDWIDTH",
                "ZUNORIENTEDHEIGHT",
                "ZUTICONFORMANCEHINT",
            ):
                db.execute(f"ALTER TABLE ZINTERNALRESOURCE ADD COLUMN {name} integer")
            db.execute("ALTER TABLE ZINTERNALRESOURCE ADD COLUMN ZCODECFOURCHARCODENAME text")
        for shape in shapes:
            with self.subTest(codec=shape[2][-1]):
                size = shape[2][2]
                (self.directory / "proof.mov").write_bytes(b"x" * size)
                photos[1].original_filesize = size
                with closing(sqlite3.connect(path)) as db, db:
                    db.execute("DELETE FROM ZINTERNALRESOURCE WHERE ZASSET=2")
                    db.executemany(
                        "INSERT INTO ZINTERNALRESOURCE VALUES(2,?,?,?,?,?,?,?,?,?,?,?)", shape
                    )
                with patch.dict(sys.modules, {"osxphotos": module}), self.assertRaises(ValueError):
                    run.run(
                        self.store,
                        credential_reader=lambda *_: self.fail("credential read"),
                        sink_factory=lambda *_: self.fail("sink created"),
                    )
                pending = self.store.load()["catalog"]["pending"]
                self.assertFalse(pending["video"]["asset"]["inventory_verified"])
                self.assertTrue(all(not item["resources"] for item in pending.values()))
                self.assertFalse((self.store.directory / "staging").exists())

    def test_actual_catalog_plain_inventory_resolves_zero_public_size(self):
        path = self.directory / "catalog.sqlite"
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(
                "CREATE TABLE ZASSET(Z_PK integer,ZUUID text,ZKIND integer,ZKINDSUBTYPE integer)"
            )
            db.execute(
                "CREATE TABLE ZINTERNALRESOURCE(ZASSET integer,ZRESOURCETYPE integer,"
                "ZDATASTORESUBTYPE integer,ZDATALENGTH integer)"
            )
            db.execute("INSERT INTO ZASSET VALUES(1,'plain',0,0)")
            db.execute("INSERT INTO ZINTERNALRESOURCE VALUES(1,0,1,4)")
            db.execute("INSERT INTO ZINTERNALRESOURCE VALUES(1,0,4,2)")
        photosdb = SimpleNamespace(
            db_path=str(path), photos=lambda: [photo("plain", original_filesize=0)]
        )
        with patch.dict(sys.modules, {"osxphotos": SimpleNamespace(PhotosDB=lambda **_: photosdb)}):
            catalog = adapter.read_catalog(path, SOURCE)
        self.assertTrue(catalog[0]["inventory_verified"])
        self.assertEqual(catalog[0]["resources"][0]["expected_bytes"], 4)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("INSERT INTO ZINTERNALRESOURCE VALUES(1,14,0,3)")
        with patch.dict(sys.modules, {"osxphotos": SimpleNamespace(PhotosDB=lambda **_: photosdb)}):
            self.assertFalse(adapter.read_catalog(path, SOURCE)[0]["inventory_verified"])

    def test_video_zero_byte_subtype_100_stays_inventory_unverified(self):
        path = self.directory / "video-catalog.sqlite"
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(
                "CREATE TABLE ZASSET(Z_PK integer,ZUUID text,ZKIND integer,ZKINDSUBTYPE integer)"
            )
            db.execute(
                "CREATE TABLE ZINTERNALRESOURCE(ZASSET integer,ZRESOURCETYPE integer,"
                "ZDATASTORESUBTYPE integer,ZDATALENGTH integer)"
            )
            db.execute("INSERT INTO ZASSET VALUES(1,'video',1,100)")
            db.executemany(
                "INSERT INTO ZINTERNALRESOURCE VALUES(1,?,?,?)",
                [(0, 5, 0), (1, 7, 0), (1, 8, 0)],
            )
        photosdb = SimpleNamespace(
            db_path=str(path),
            photos=lambda: [photo("video", ismovie=True, original_filesize=1)],
        )
        with patch.dict(sys.modules, {"osxphotos": SimpleNamespace(PhotosDB=lambda **_: photosdb)}):
            catalog = adapter.read_catalog(path, SOURCE)
        self.assertFalse(catalog[0]["inventory_verified"])

    def test_completed_prefix_cannot_consume_pending_import_budget(self):
        path = self.directory / "original.jpg"
        path.write_bytes(b"test")
        old = adapter.describe(photo("a-old", path=str(path)), SOURCE)
        old["inventory_verified"] = True
        new = adapter.describe(photo("z-new", path=str(path)), SOURCE)
        new["inventory_verified"] = True
        state = self.store.load()
        state["config"].update(transfer_enabled=True, run_seconds=1)
        state["catalog"] = adapter.discover({}, [old, new], SOURCE)
        staging = self.directory / "staging"
        staging.mkdir()
        sink = SyntheticSink()
        adapter.process(state["catalog"]["pending"]["a-old"], sink, lambda: None, staging, 0, 0)
        self.store.save(state)
        elapsed = 0
        real_process = adapter.process

        def slow_process(*args, **kwargs):
            nonlocal elapsed
            real_process(*args, **kwargs)
            elapsed += 2

        with patch.object(adapter, "process", side_effect=slow_process):
            run.run(
                self.store,
                catalog_reader=lambda *_: [old, new],
                sink_factory=lambda *_: sink,
                credential_reader=lambda *_: "synthetic",
                now=lambda: elapsed,
            )
        self.assertEqual(len(sink.submissions), 2)

    def test_installer_private_immutable_release_and_sanitized_five_minute_job(self):
        source = Path(install.__file__).parent
        agents = self.directory / "agents"
        plist = install.install(source, self.store.directory, Path(sys.executable), agents)
        data = plistlib.loads(plist.read_bytes())
        self.assertEqual(data["StartInterval"], 300)
        self.assertEqual(data["ProcessType"], "Background")
        self.assertNotIn("EnvironmentVariables", data)
        self.assertNotIn("credential", plist.read_text())
        original = self.store.load()
        with self.assertRaises(FileExistsError):
            install.install(source, self.store.directory, Path(sys.executable), agents)
        self.assertEqual(self.store.load(), original)


if __name__ == "__main__":
    unittest.main()
