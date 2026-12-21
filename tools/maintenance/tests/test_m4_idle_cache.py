"""Regression coverage for TASK-49 under host-only disk pressure."""

import importlib.util
import json
from pathlib import Path
import tempfile
import subprocess
import runpy
import sys
import os
import signal
import time
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "watch", Path(__file__).resolve().parents[1] / "m4-storage-watch.py"
)
watch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(watch)


class ProbeFailureTest(unittest.TestCase):
    def test_typed_failure_metadata_excludes_command_and_output(self):
        command = ["tool", "secret-argument"]
        cases = [
            (
                subprocess.TimeoutExpired(command, 120, output="secret", stderr="secret"),
                {"kind": "timeout", "timeout_seconds": 120},
            ),
            (
                subprocess.CalledProcessError(7, command, output="secret", stderr="secret"),
                {"kind": "exit", "returncode": 7},
            ),
            (FileNotFoundError(2, "secret-path"), {"kind": "os_error", "errno": 2}),
            (subprocess.SubprocessError("secret"), {"kind": "subprocess_error"}),
        ]
        for error, expected in cases:
            with self.subTest(error=type(error).__name__):
                failure = {}
                with patch.object(watch.subprocess, "run", side_effect=error) as run:
                    self.assertIsNone(watch.probe(command, timeout=120, failure=failure))
                self.assertEqual(failure, expected)
                self.assertEqual(run.call_args.kwargs["timeout"], 120)
                self.assertTrue(run.call_args.kwargs["check"])
                with patch.object(watch.subprocess, "run", side_effect=error):
                    self.assertIsNone(watch.probe(command))

    def test_success_and_empty_output_remain_successful(self):
        for output in ("", "value\n"):
            failure = {}
            result = subprocess.CompletedProcess(["tool"], 0, stdout=output)
            with patch.object(watch.subprocess, "run", return_value=result):
                self.assertEqual(watch.probe(["tool"], failure=failure), output.strip())
            self.assertEqual(failure, {})


class OwnedWorkTest(unittest.TestCase):
    def test_group_probe_refusal(self):
        with patch.object(watch.os, "killpg", side_effect=PermissionError):
            with patch.object(watch, "probe", return_value=" 42 Z\n 5 S"):
                self.assertFalse(watch.group_alive(42))
                self.assertTrue(watch.group_alive(5))
            with (
                patch.object(watch, "probe", return_value=None),
                self.assertRaises(PermissionError),
            ):
                watch.group_alive(42)

    def test_partial_open_file_inventory_defers_cleanup(self):
        janitor = runpy.run_path(str(Path(watch.__file__).with_name("m4-scratch-janitor.py")))
        for rc, stdout in [(1, ""), (1, "n/tmp/partial\n"), (0, "")]:
            failed = subprocess.CompletedProcess(["lsof"], rc, stdout=stdout, stderr="fixture")
            with (
                patch("shutil.which", return_value="/usr/sbin/lsof"),
                patch("subprocess.run", return_value=failed),
            ):
                opened = janitor["open_paths"]()
                self.assertIsNone(opened)
                self.assertTrue(janitor["in_use"](Path("/tmp/other"), opened))

    def test_open_file_alias_is_protected(self):
        janitor = runpy.run_path(str(Path(watch.__file__).with_name("m4-scratch-janitor.py")))
        with tempfile.TemporaryDirectory() as d:
            root = Path(d).resolve()
            active = root / "active"
            active.mkdir()
            alias = root / "alias"
            alias.symlink_to(active, target_is_directory=True)
            with (active / "open").open("w") as f:
                f.write("unsaved")
                self.assertTrue(janitor["in_use"](alias, {str(active / "open")}))
                self.assertFalse(janitor["in_use"](alias, {str(root / "active-other" / "open")}))
                self.assertTrue(janitor["in_use"](alias, None))

    def test_owned_scratch_alias(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            scratch = root / "scratch"
            scratch.mkdir()
            link = root / "link"
            link.symlink_to(scratch, target_is_directory=True)
            self.assertEqual(watch.run_owned(["/usr/bin/true"], link), 0)
            self.assertEqual(list(scratch.iterdir()), [])

    def test_compare_distinct_stable_regular_files_only(self):
        with tempfile.TemporaryDirectory() as d:
            a, b, c = (Path(d) / i for i in ("a", "b", "c"))
            a.write_bytes(b"a" * 1048581)
            b.write_bytes(a.read_bytes())
            self.assertEqual(watch.compare_copies(a, b), 0)
            original = os.fdopen

            def partial(fd, mode):
                f = original(fd, mode)
                f.read = lambda count: None
                return f

            with patch.object(watch.os, "fdopen", side_effect=partial):
                self.assertEqual(watch.compare_copies(a, b), 2)
            b.write_bytes(b"a" * 1048580 + b"b")
            self.assertEqual(watch.compare_copies(a, b), 1)
            self.assertEqual(watch.compare_copies(a, a), 2)
            self.assertEqual(watch.compare_copies(a, c), 2)
            c.symlink_to(a)
            self.assertEqual(watch.compare_copies(c, b), 2)
            c.unlink()
            os.link(a, c)
            self.assertEqual(watch.compare_copies(a, b), 2)
            self.assertEqual(a.read_bytes(), b"a" * 1048581)

    def test_m2_owned_exit_and_interrupt(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d).resolve()
            root = home / "HQ-AI-Workspace-M2/Scratch"
            root.mkdir(parents=True)
            peer = root / "peer"
            peer.write_text("unsaved")
            ready = home / "ready"
            for interrupt in (False, True):
                body = """import os,pathlib,subprocess,sys,time
tmp=pathlib.Path(os.environ["TMPDIR"])
(tmp/"generated").write_text("test")
child=subprocess.Popen([sys.executable,"-c","import time;time.sleep(20)"])
pathlib.Path(os.environ["HOME"],"ready").write_text(str(child.pid))
time.sleep(20 if sys.argv[1]=="True" else 0)
"""
                with subprocess.Popen(
                    [
                        sys.executable,
                        watch.__file__,
                        "--run-m2-temp",
                        sys.executable,
                        "-c",
                        body,
                        str(interrupt),
                    ],
                    env={**os.environ, "HOME": str(home)},
                ) as p:
                    try:
                        for _ in range(200):
                            if (ready.exists() and ready.stat().st_size) or p.poll() is not None:
                                break
                            time.sleep(0.025)
                        pid = int(ready.read_text())
                        if interrupt:
                            p.send_signal(signal.SIGTERM)
                        self.assertEqual(p.wait(timeout=12), 143 if interrupt else 0)
                    finally:
                        if p.poll() is None:
                            p.terminate()
                ready.unlink()
                for _ in range(40):
                    try:
                        os.kill(pid, 0)
                    except ProcessLookupError:
                        break
                    time.sleep(0.05)
                else:
                    self.fail("owned descendant survived")
                self.assertEqual(list(root.iterdir()), [peer])
                self.assertEqual(peer.read_text(), "unsaved")


class IdleCacheTest(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.reading = dict(free_gib=22, memory_pressure=1, load_per_cpu=0.2)
        self.limits = dict(host_gib=24, guest_gib=12, load_per_cpu=0.75)
        self.state = {"last_cache_maintenance_at": 99999}
        self.active = ""
        self.busy = False
        self.prune_fails = False
        self.rows = [
            dict(ID="valid123", Reclaimable=True, Shared=False, Mutable=False, Type="regular")
        ]
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        for key, value in dict(
            BASE=Path(directory.name).resolve(),
            probe=self.probe,
            host_reading=lambda: self.reading,
            legacy_build_running=lambda: self.busy,
        ).items():
            change = patch.object(watch, key, value)
            change.start()
            self.addCleanup(change.stop)

        home = patch.object(Path, "home", return_value=watch.BASE)
        home.start()
        self.addCleanup(home.stop)

    def probe(self, args, timeout=8, failure=None):
        self.calls.append(args)
        if "--version" in args:
            return getattr(self, "uv_version", "uv 0.11.8 (Homebrew)")
        if "ps" in args:
            return self.active
        if "du" in args:
            return "\n".join(json.dumps(row) for row in self.rows)
        if "prune" in args and self.prune_fails:
            if failure is not None:
                failure.update(kind="timeout", timeout_seconds=timeout)
            return None
        return ""

    def tick(self, now=100000):
        self.calls.clear()
        watch.maintain_idle_space(now, self.state, self.reading, 35, self.limits)

    def test_host_only_pressure(self):
        self.rows.extend(
            dict(self.rows[0], ID="skip", **bad)
            for bad in [
                {"Reclaimable": False},
                {"Shared": True},
                {"Mutable": True},
                {"Type": "exec.cachemount"},
            ]
        )
        self.tick()
        (prune,) = [cmd for cmd in self.calls if "prune" in cmd]
        for arg in ["until=24h", "type=regular", "id~=^(valid123)$", "--reserved-space"]:
            self.assertIn(arg, prune)
        self.assertNotIn("--all", prune)
        self.assertIn("fstrim", self.calls[-1])
        self.tick(100901)
        self.assertEqual(self.calls, [])

    def test_all_candidate_batches_and_late_busy_signal(self):
        self.rows = [dict(self.rows[0], ID=f"item{i:04}") for i in range(129)]
        with patch.object(watch, "idle_builder", side_effect=[True, False]):
            self.tick()
        self.assertNotIn("build_cache_retry_at", self.state)
        self.assertNotIn("last_build_cache_at", self.state)
        self.assertFalse(any("prune" in cmd or "fstrim" in cmd for cmd in self.calls))
        self.tick(100900)
        first, last = [cmd for cmd in self.calls if "prune" in cmd]
        self.assertNotIn("item0128", " ".join(first))
        self.assertIn("id~=^(item0128)$", last)

    def test_old_build_chains_expire_together(self):
        parent = dict(self.rows[0], ID="parent01", LastUsedAt="4 days ago")
        leaf = dict(
            parent,
            ID="output01",
            Mutable=True,
            Description="mount / from exec /bin/sh -c bun run build",
        )
        self.rows = [parent, leaf] + [
            dict(leaf, ID=f"skip{i:04}", **bad)
            for i, bad in enumerate(
                [
                    {"LastUsedAt": "2 days ago"},
                    {"LastUsedAt": "10 hours ago"},
                    {"LastUsedAt": None},
                    {"LastUsedAt": "unknown"},
                    {"Shared": True},
                    {"Type": "exec.cachemount"},
                    {"Description": "mount /data from exec"},
                    {"Reclaimable": False},
                    {"Mutable": None},
                ]
            )
        ]
        self.tick()
        (prune,) = [cmd for cmd in self.calls if "prune" in cmd]
        self.assertIn("id~=^(parent01|output01)$", prune)
        self.assertNotIn("until=24h", prune)
        self.assertIn("--reserved-space", prune)

    def test_buildx_timestamp_formats(self):
        with patch.object(watch.time, "time", return_value=1767484800):  # 2026-01-04 UTC
            for value in (
                "2026-01-01T00:00:00Z",
                "2025-12-31T18:00:00-06:00",
                "3 days ago",
                "1 week ago",
            ):
                self.assertTrue(watch.old_build_record(value), value)
            for value in (
                "2026-01-01T00:00:00.100000001Z",
                "0001-01-01T00:00:00Z",
                "2025-11-01",
                None,
                "2 days ago",
                "unexpected",
            ):
                self.assertFalse(watch.old_build_record(value), value)

    def test_second_uv_cache_independent_and_only_prunes_tagged_directories(self):
        home = watch.BASE
        target = home / "Library/Application Support/Claude/uv-runtime/cache"
        target.mkdir(parents=True)
        (target / "wheels-v6").mkdir()
        marker = target / "CACHEDIR.TAG"
        with patch.object(Path, "home", return_value=home):
            marker.write_bytes(b"other")
            self.tick()
            self.assertFalse(any(str(target) in cmd for cmd in self.calls))
            marker.write_bytes(b"Signature: 8a477f597d28d172789f06886806bc55")
            self.tick()
            (command,) = [c for c in self.calls if str(target) in c]
            self.assertIn("--ci", command)
            self.assertIn("--offline", command)
            self.assertEqual(self.state["last_claude_uv_cache_at"], 100000)
            self.assertEqual(self.state["last_cache_maintenance_at"], 99999)
            self.tick(100900)
            self.assertFalse(any(str(target) in c for c in self.calls))
            self.reading["free_gib"] = 29
            self.tick(122000)
            (command,) = [c for c in self.calls if str(target) in c]
            self.assertNotIn("--ci", command)

    def test_claude_prune_skips_version_and_layout_drift(self):
        cache = watch.BASE / "Library/Application Support/Claude/uv-runtime/cache"
        cache.mkdir(parents=True)
        (cache / "CACHEDIR.TAG").write_bytes(b"Signature: 8a477f597d28d172789f06886806bc55")
        (cache / "wheels-v6").mkdir()
        for self.uv_version in (None, "uv 0.11.80 (Homebrew)", "uv 0.12.0 (Homebrew)"):
            self.tick()
            self.assertFalse(any(str(cache) in cmd for cmd in self.calls))
        self.uv_version = "uv 0.11.8 (Homebrew)"
        (cache / "wheels-v7").mkdir()
        self.tick()
        self.assertFalse(any(str(cache) in cmd for cmd in self.calls))
        self.assertNotIn("last_claude_uv_cache_at", self.state)

    def test_cache_failures_record_independently_and_clear_after_recovery(self):
        user_cache = watch.BASE / ".cache/uv"
        claude_cache = watch.BASE / "Library/Application Support/Claude/uv-runtime/cache"
        for cache in (user_cache, claude_cache):
            cache.mkdir(parents=True)
            (cache / "CACHEDIR.TAG").write_bytes(b"Signature: 8a477f597d28d172789f06886806bc55")
        (claude_cache / "wheels-v6").mkdir()
        self.state.clear()
        self.prune_fails = True
        self.tick()
        for key in ("cache_maintenance", "claude_uv_cache"):
            self.assertEqual(
                self.state[f"{key}_last_error"],
                {"at": 100000, "kind": "timeout", "timeout_seconds": 120},
            )
            self.assertEqual(self.state[f"{key}_retry_at"], 100900)
            self.assertNotIn(f"last_{key}_at", self.state)
        self.tick(100899)
        self.assertFalse(any("--cache-dir" in cmd for cmd in self.calls))
        self.prune_fails = False
        self.tick(100900)
        for key in ("cache_maintenance", "claude_uv_cache"):
            self.assertNotIn(f"{key}_last_error", self.state)
            self.assertNotIn(f"{key}_retry_at", self.state)
            self.assertEqual(self.state[f"last_{key}_at"], 100900)

    def test_no_uv_prune_through_symlinks(self):
        home = watch.BASE
        target = home / "elsewhere"
        target.mkdir()
        (target / "CACHEDIR.TAG").write_bytes(b"Signature: 8a477f597d28d172789f06886806bc55")
        (home / ".cache").symlink_to(home)
        (home / "uv").symlink_to(target)
        with patch.object(Path, "home", return_value=home):
            self.state.clear()
            self.tick()
            self.assertFalse(any("--cache-dir" in cmd for cmd in self.calls))

    def test_busy_or_healthy(self):
        for update in (dict(free_gib=36), dict(memory_pressure=2), dict(load_per_cpu=0.8)):
            with patch.dict(self.reading, update):
                self.tick()
                self.assertFalse(self.calls)
        self.busy = True
        self.tick()
        self.assertFalse(self.calls)
        self.busy = False
        self.active = "container"
        self.tick()
        self.assertFalse(any("du" in cmd or "fstrim" in cmd for cmd in self.calls))

    def test_no_candidates_and_failed_prune(self):
        self.prune_fails = True
        self.tick()
        self.assertEqual(self.state["build_cache_retry_at"], 100900)
        self.tick(100600)
        self.assertFalse(any("prune" in cmd for cmd in self.calls))
        self.rows = [{"ID": "incomplete"}]
        self.tick(100901)
        self.assertFalse(any("prune" in cmd for cmd in self.calls))


if __name__ == "__main__":
    unittest.main()
