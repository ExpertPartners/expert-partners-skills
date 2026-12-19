"""Exercise the real runner and installer on synthetic private state."""

from contextlib import closing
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

    def test_actual_catalog_plain_inventory_resolves_zero_public_size(self):
        path = self.directory / "catalog.sqlite"
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE ZASSET(Z_PK integer,ZUUID text)")
            db.execute(
                "CREATE TABLE ZINTERNALRESOURCE(ZASSET integer,ZRESOURCETYPE integer,"
                "ZDATASTORESUBTYPE integer,ZDATALENGTH integer)"
            )
            db.execute("INSERT INTO ZASSET VALUES(1,'plain')")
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
