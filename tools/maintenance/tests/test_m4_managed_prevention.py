"""Fixture-only coverage of existing-cycle accounting and newly managed jobs."""

import errno
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "managed_watch", Path(__file__).resolve().parents[1] / "m4-storage-watch.py"
)
watch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(watch)


class AllocationTest(unittest.TestCase):
    def test_selected_stores_exclude_dependencies_and_dataless_roots(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            (root / "store.sqlite").write_bytes(b"fixture")
            (root / "dependency").write_bytes(b"excluded" * 1000)
            (root / "managed-job-fixture").mkdir()
            (root / "managed-job-fixture/artifact").write_bytes(b"managed")
            current = watch.allocation_snapshot(
                [
                    ("db", "fixture", root, "sqlite_files"),
                    ("jobs", "fixture", root, "managed_jobs"),
                ]
            )
            self.assertEqual(
                current["categories"]["db"]["allocated_bytes"],
                (root / "store.sqlite").stat().st_blocks * 512,
            )
            self.assertEqual(
                current["categories"]["jobs"]["allocated_bytes"],
                (root / "managed-job-fixture/artifact").stat().st_blocks * 512,
            )
            original = Path.lstat

            def dataless(path):
                info = original(path)
                return SimpleNamespace(st_dev=info.st_dev, st_flags=0x40000000)

            with (
                patch.object(Path, "lstat", dataless),
                patch.object(watch.os, "scandir") as scan,
            ):
                current = watch.allocation_snapshot([("cloud", "fixture", root)])
                scan.assert_not_called()
                self.assertFalse(current["categories"]["cloud"]["complete"])
                self.assertIn("dataless_skipped", current["categories"]["cloud"]["flags"])

    def test_sparse_hardlinks_symlinks_and_net_growth(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            one, two = root / "one", root / "two"
            one.mkdir()
            two.mkdir()
            file = one / "sparse"
            with file.open("wb") as handle:
                handle.truncate(8 * watch.GIB)
                handle.seek(0)
                handle.write(b"x" * 4096)
            os.link(file, two / "hardlink")
            (two / "outside").symlink_to(root)
            roots = [("one", "fixture", one), ("two", "fixture", two)]
            current = watch.allocation_snapshot(roots)
            self.assertTrue(all(r["complete"] for r in current["categories"].values()))
            self.assertEqual(
                sum(r["allocated_bytes"] for r in current["categories"].values()),
                file.stat().st_blocks * 512,
            )
            self.assertLess(current["categories"]["one"]["allocated_bytes"], watch.GIB)
            state = {}
            watch.record_allocation(state, current)
            self.assertIsNone(state["allocation_net_growth"]["one"]["net_allocated_bytes"])
            (one / "new").write_bytes(b"y" * 16384)
            expected = (one / "new").stat().st_blocks * 512
            watch.record_allocation(state, watch.allocation_snapshot(roots))
            self.assertEqual(state["allocation_net_growth"]["one"]["net_allocated_bytes"], expected)
            self.assertEqual(state["allocation_baseline"], current)
            self.assertNotIn("sparse", json.dumps(state))

    def test_partial_denied_missing_and_deadline_are_not_false_growth(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            roots = [("fixture", "fixture", root)]
            initial = watch.allocation_snapshot(roots)
            state = {"allocation_current": initial}
            for kwargs in ({"max_entries": 0}, {"max_seconds": 0}):
                current = watch.allocation_snapshot(roots, **kwargs)
                self.assertFalse(current["categories"]["fixture"]["complete"])
                watch.record_allocation(state, current)
                self.assertFalse(state["allocation_net_growth"]["fixture"]["comparable"])
            with patch.object(watch.os, "scandir", side_effect=PermissionError):
                current = watch.allocation_snapshot(roots)
            self.assertIn("denied_or_changed", current["categories"]["fixture"]["flags"])
            absent = watch.allocation_snapshot([("absent", "fixture", root / "absent")])
            self.assertTrue(absent["categories"]["absent"]["absent"])
            self.assertEqual(absent["categories"]["absent"]["allocated_bytes"], 0)

    def test_normal_entry_point_retains_comparable_previous_cycle(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            store, base = root / "store", root / "state"
            store.mkdir()
            base.mkdir()
            original = watch.allocation_snapshot
            reading = dict(
                free_gib=50,
                free_bytes=50 * watch.GIB,
                memory_pressure=1,
                load_per_cpu=0.8,
                swap="fixture",
            )
            with (
                patch.object(watch, "BASE", base),
                patch.object(watch, "CONFIG", base / "config.json"),
                patch.object(watch, "STATE", base / "state.json"),
                patch.object(watch, "host_reading", return_value=reading),
                patch.object(watch, "maintain_idle_space") as maintain,
                patch.object(
                    watch,
                    "allocation_snapshot",
                    side_effect=lambda: original([("fixture", "fixture", store)]),
                ),
                patch.object(sys, "argv", [watch.__file__]),
            ):
                watch.main()
                (store / "new").write_bytes(b"changed")
                watch.main()
            state = json.loads((base / "state.json").read_text())
            self.assertEqual(maintain.call_count, 2)
            self.assertEqual(state["allocation_baseline"]["host_after"], reading)
            self.assertEqual(state["allocation_current"]["host_after"], reading)
            self.assertGreater(state["allocation_net_growth"]["fixture"]["net_allocated_bytes"], 0)


class ProjectedReserveTest(unittest.TestCase):
    def test_unknown_invalid_and_worst_case_budget(self):
        limits = dict(host_gib=24, guest_gib=12, load_per_cpu=0.75)
        reading = dict(free_gib=40, free_bytes=40 * watch.GIB)
        for budget in (None, float("nan"), float("inf"), -1, 1e308, 5.000001):
            with self.subTest(budget=budget):
                self.assertTrue(watch.projected_write_reasons(reading, limits, budget, 35))
        self.assertEqual(watch.projected_write_reasons(reading, limits, 5, 35), [])
        reading["free_bytes"] -= 1
        self.assertTrue(watch.projected_write_reasons(reading, limits, 5, 35))

    def test_new_heavy_job_budget_usage_errors_and_capacity_deferrals(self):
        with tempfile.TemporaryDirectory() as d:
            with (
                patch.object(watch, "BASE", Path(d)),
                patch.object(
                    watch,
                    "host_reading",
                    return_value={
                        "free_gib": 50,
                        "free_bytes": 50 * watch.GIB,
                        "memory_pressure": 1,
                        "load_per_cpu": 0.1,
                    },
                ),
                patch.object(watch, "legacy_build_running", return_value=False),
                patch.object(watch, "run_managed", return_value=0) as run,
            ):
                limits = dict(host_gib=24, guest_gib=12, load_per_cpu=0.75)
                for budget in (None, float("nan"), float("inf"), -1, 1e308):
                    with self.subTest(budget=budget):
                        self.assertEqual(watch.run_heavy(["fixture"], False, limits, budget), 2)
                        run.assert_not_called()
                self.assertEqual(watch.run_heavy(["fixture"], False, limits, 16), 75)
                run.assert_not_called()
                self.assertEqual(watch.run_heavy(["fixture"], False, limits, 15), 0)
                self.assertEqual(run.call_args.args[2]["reserve_gib"], 35)

    def test_cli_misplaced_budget_is_usage_error_without_running_command(self):
        with tempfile.TemporaryDirectory() as d:
            marker = Path(d) / "must-not-run"
            result = subprocess.run(
                [
                    sys.executable,
                    watch.__file__,
                    "--run-heavy",
                    "/usr/bin/touch",
                    str(marker),
                    "--projected-write-gib",
                    "0",
                ],
                env={**os.environ, "HOME": d},
                capture_output=True,
                text=True,
                timeout=5,
            )
            self.assertEqual(result.returncode, 2)
            self.assertIn("before --run-heavy", result.stderr)
            self.assertFalse(marker.exists())


JOB = """import json,os,pathlib,sys
work=pathlib.Path(os.environ['M4_PRESERVED_WORK_DIR'])
(work/'unique').write_text('keep unique work')
temporary=pathlib.Path(os.environ['TMPDIR'])
(temporary/'default-temp').write_text('temporary build output')
assert os.environ['TMPDIR']==os.environ['TMP']==os.environ['TEMP']
artifacts=pathlib.Path(os.environ['M4_DISPOSABLE_DIR'])
assert temporary==artifacts
(artifacts/'cache').write_text('disposable')
out=pathlib.Path(sys.argv[1])
out.write_text('durable result')
s=out.stat()
receipt={'version':1,'job_id':os.environ['M4_MANAGED_JOB_ID'],'status':'complete',
 'durable_outputs':[{'path':str(out),'identity':[s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns]}]}
if sys.argv[2]=='wrong': receipt['job_id']='another-job'
if sys.argv[2]!='missing':
 pathlib.Path(os.environ['M4_COMPLETION_RECEIPT']).write_text(json.dumps(receipt))
sys.exit(2 if sys.argv[2]=='failed' else 0)
"""


class ManagedCleanupTest(unittest.TestCase):
    def run_fixture(self, mode, lsof=None):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name).resolve()
        scratch, projects = root / "Scratch", root / "Projects"
        scratch.mkdir()
        projects.mkdir()
        peer = scratch / "peer"
        peer.write_text("peer work")
        out = projects / "result"
        if lsof is None:
            lsof = subprocess.CompletedProcess(["lsof"], 1, stdout="", stderr="")
        with (
            patch.object(watch, "BASE", root / "state"),
            patch.object(watch.subprocess, "run", return_value=lsof),
        ):
            result = watch.run_managed([sys.executable, "-c", JOB, str(out), mode], scratch)
        folders = list(scratch.glob("managed-job-*"))
        self.assertEqual(len(folders), 1)
        receipt = json.loads(next((root / "state/managed-jobs").glob("*.json")).read_text())
        self.assertEqual(peer.read_text(), "peer work")
        self.assertEqual((folders[0] / "work/unique").read_text(), "keep unique work")
        self.assertEqual(out.read_text(), "durable result")
        return result, folders[0], receipt

    def test_only_confirmed_disposable_artifacts_removed_after_durable_completion(self):
        result, folder, receipt = self.run_fixture("complete")
        self.assertEqual(result, 0)
        self.assertFalse((folder / "disposable").exists())
        self.assertEqual(receipt["cleanup"], "removed_owned_disposable")
        self.assertTrue(receipt["durable_outputs"])

    def test_failed_missing_and_wrong_completion_preserve_artifacts(self):
        for mode in ("failed", "missing", "wrong"):
            with self.subTest(mode=mode):
                result, folder, receipt = self.run_fixture(mode)
                self.assertEqual(result, 2 if mode == "failed" else 0)
                self.assertTrue((folder / "disposable/cache").exists())
                self.assertTrue((folder / "disposable/default-temp").exists())
                self.assertEqual(receipt["cleanup"], "retained_no_durable_completion")

    def test_receipt_write_failure_retains_artifacts_and_preserves_child_exit(self):
        original = watch.durable_json
        for mode, expected in (("complete", 0), ("failed", 2)):
            with self.subTest(mode=mode):

                def fail_completion(path, value):
                    if "finished_at" in value:
                        raise OSError(errno.ENOSPC, "fixture")
                    return original(path, value)

                stderr = io.StringIO()
                with (
                    patch.object(watch, "durable_json", side_effect=fail_completion),
                    redirect_stderr(stderr),
                ):
                    result, folder, receipt = self.run_fixture(mode)
                self.assertEqual(result, expected)
                self.assertTrue((folder / "disposable/default-temp").exists())
                self.assertEqual(receipt["cleanup"], "retained")
                self.assertIn(f"receipt update failed (errno={errno.ENOSPC})", stderr.getvalue())

    def test_disk_reading_failure_retains_artifacts_and_preserves_child_exit(self):
        stderr = io.StringIO()
        with (
            patch.object(watch.shutil, "disk_usage", side_effect=OSError(errno.EIO, "fixture")),
            redirect_stderr(stderr),
        ):
            result, folder, receipt = self.run_fixture("complete")
        self.assertEqual(result, 0)
        self.assertTrue((folder / "disposable/default-temp").exists())
        self.assertEqual(receipt["cleanup"], "retained")
        self.assertIn(f"receipt update failed (errno={errno.EIO})", stderr.getvalue())

    def test_open_or_partial_inventory_preserves_artifacts(self):
        for rc, stdout, stderr in ((0, "nfixture", ""), (1, "", "denied")):
            with self.subTest(rc=rc, stderr=stderr):
                _, folder, receipt = self.run_fixture(
                    "complete",
                    subprocess.CompletedProcess(["lsof"], rc, stdout=stdout, stderr=stderr),
                )
                self.assertTrue((folder / "disposable/cache").exists())
                self.assertEqual(receipt["cleanup"], "retained_open_or_unknown")

    def test_links_and_incomplete_tree_are_never_disposable(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            outside, folder = root / "outside", root / "disposable"
            outside.write_text("unique")
            folder.mkdir()
            (folder / "alias").symlink_to(outside)
            self.assertIsNone(watch.disposable_inventory(folder))
            (folder / "alias").unlink()
            os.link(outside, folder / "hardlink")
            self.assertIsNone(watch.disposable_inventory(folder))
            self.assertIsNone(watch.disposable_inventory(folder, max_entries=0))
            self.assertEqual(outside.read_text(), "unique")

    def test_receipt_identity_change_and_unstable_output_retain(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            scratch, projects = root / "Scratch", root / "Projects"
            scratch.mkdir()
            projects.mkdir()
            out, request = projects / "output", root / "completion.json"
            out.write_text("durable")
            s = out.stat()
            data = {
                "version": 1,
                "job_id": "fixture",
                "status": "complete",
                "durable_outputs": [
                    {
                        "path": str(out),
                        "identity": [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns],
                    }
                ],
            }
            raw = json.dumps(data)
            request.write_text(raw)
            original = json.loads

            def changed_receipt(text):
                request.write_text(raw + " ")
                return original(text)

            with patch.object(watch.json, "loads", side_effect=changed_receipt):
                self.assertIsNone(watch.durable_job_outputs(request, "fixture", scratch))
            request.write_text(raw)
            with patch.object(watch.os, "fsync", side_effect=lambda fd: out.write_text("changed")):
                self.assertIsNone(watch.durable_job_outputs(request, "fixture", scratch))
            alias = projects / "alias"
            alias.symlink_to(out)
            data["durable_outputs"][0]["path"] = str(alias)
            request.write_text(json.dumps(data))
            self.assertIsNone(watch.durable_job_outputs(request, "fixture", scratch))

    def test_tree_change_or_unwritten_durable_receipt_never_removes(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            folder = root / "disposable"
            folder.mkdir(mode=0o700)
            (folder / "cache").write_text("disposable")
            before = watch.disposable_inventory(folder)
            empty = subprocess.CompletedProcess(["lsof"], 1, stdout="", stderr="")
            with (
                patch.object(watch.subprocess, "run", return_value=empty),
                patch.object(watch, "disposable_inventory", side_effect=[before, []]),
                patch.object(watch.shutil, "rmtree") as remove,
            ):
                self.assertEqual(
                    watch.cleanup_managed_disposable(folder, root / "receipt", {}),
                    "retained_changed",
                )
                remove.assert_not_called()
            with (
                patch.object(watch.subprocess, "run", return_value=empty),
                patch.object(watch, "durable_json", side_effect=OSError("fixture")),
                patch.object(watch.shutil, "rmtree") as remove,
            ):
                self.assertEqual(
                    watch.cleanup_managed_disposable(folder, root / "receipt", {}),
                    "retained_cleanup_unverified",
                )
                remove.assert_not_called()

    def test_active_job_keeps_artifacts_until_foreground_completion(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            scratch = root / "Scratch"
            scratch.mkdir()
            launcher = (
                "import importlib.util,pathlib,signal,sys;"
                f"s=importlib.util.spec_from_file_location('watch',{watch.__file__!r});"
                "w=importlib.util.module_from_spec(s);s.loader.exec_module(w);"
                f"w.BASE=pathlib.Path({str(root / 'state')!r});"
                "signal.signal(signal.SIGTERM,w.request_shutdown);"
                "sys.exit(w.run_managed([sys.executable,'-c',"
                "'import os,pathlib,time; "
                "p=pathlib.Path(os.environ[\"M4_DISPOSABLE_DIR\"])/\"active\"; "
                "p.write_text(\"unfinished\"); time.sleep(20)'],"
                f"pathlib.Path({str(scratch)!r})))"
            )
            process = subprocess.Popen([sys.executable, "-c", launcher])
            try:
                active = []
                for _ in range(100):
                    active = list(scratch.glob("managed-job-*/disposable/active"))
                    if active or process.poll() is not None:
                        break
                    time.sleep(0.01)
                self.assertTrue(active)
                self.assertEqual(active[0].read_text(), "unfinished")
                process.terminate()
                self.assertEqual(process.wait(timeout=10), 143)
                self.assertEqual(active[0].read_text(), "unfinished")
                saved = json.loads(next((root / "state/managed-jobs").glob("*.json")).read_text())
                self.assertEqual(saved["cleanup"], "retained_no_durable_completion")
                self.assertIsNone(saved["returncode"])
            finally:
                if process.poll() is None:
                    process.terminate()
                    process.wait(timeout=10)


if __name__ == "__main__":
    unittest.main()
