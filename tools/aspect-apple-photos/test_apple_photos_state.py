"""Private persistence and restart checks using synthetic state."""

import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from apple_photos_state import RuntimeState, atomic_json


class StateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp.name) / "runtime"
        self.store = RuntimeState(self.directory)

    def tearDown(self):
        self.temp.cleanup()

    def test_roundtrip_after_restart_and_private_modes(self):
        with self.store.locked():
            state = self.store.initialize({"source": "synthetic"})
            state["native"]["synthetic-transfer"] = {"status": "in_flight"}
            self.store.save(state)
        restarted = RuntimeState(self.directory)
        self.assertEqual(restarted.load(), state)
        self.assertEqual(stat.S_IMODE(self.directory.stat().st_mode), 0o700)
        for path in self.directory.iterdir():
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

    def test_initialize_never_resets(self):
        original = self.store.initialize({})
        with self.assertRaises(FileExistsError):
            self.store.initialize({"source": "different"})
        self.assertEqual(self.store.load(), original)

    def test_missing_state_cannot_be_recreated(self):
        state = self.store.initialize({})
        self.store.path.unlink()
        with self.assertRaisesRegex(RuntimeError, "missing"):
            self.store.load()
        with self.assertRaises(RuntimeError):
            self.store.save(state)
        with self.assertRaises(FileExistsError):
            self.store.initialize({})

    def test_uninitialized_requires_explicit_initialization(self):
        with self.assertRaises(RuntimeError):
            self.store.load()
        with self.assertRaises(RuntimeError):
            self.store.save({})

    def test_overlapping_run_is_refused(self):
        with self.store.locked():
            with self.assertRaises(BlockingIOError):
                with RuntimeState(self.directory).locked():
                    self.fail("overlapping lock acquired")

    def test_failed_replace_preserves_previous_checkpoint(self):
        original = self.store.initialize({})
        with patch("apple_photos_state.os.replace", side_effect=OSError("synthetic")):
            with self.assertRaises(OSError):
                self.store.save({**original, "native": {"changed": True}})
        self.assertEqual(self.store.load(), original)
        self.assertFalse(list(self.directory.glob(".checkpoint-*")))

    def test_unsafe_modes_are_refused(self):
        self.store.initialize({})
        self.store.path.chmod(0o644)
        with self.assertRaises(ValueError):
            self.store.load()
        self.store.path.chmod(0o600)
        (self.directory / "run.lock").touch(mode=0o644)
        (self.directory / "run.lock").chmod(0o644)
        with self.assertRaises(ValueError):
            with self.store.locked():
                pass

    def test_symlink_state_marker_and_broken_target_are_refused(self):
        original = self.store.initialize({})
        for path in (self.store.path, self.store.marker):
            body = path.read_text()
            path.unlink()
            path.symlink_to(self.directory / "missing")
            with self.assertRaises((RuntimeError, ValueError)):
                self.store.load()
            with self.assertRaises(ValueError):
                atomic_json(path, original)
            with self.assertRaises(FileExistsError):
                self.store.initialize({})
            path.unlink()
            path.write_text(body)
            path.chmod(0o600)

    def test_invalid_schema_is_not_saved(self):
        self.store.initialize({})
        with self.assertRaises(ValueError):
            self.store.save({"runtime_schema": 99})
        self.assertEqual(self.store.load()["runtime_schema"], 1)

    def test_symlink_directory_is_refused(self):
        link = Path(self.temp.name) / "link"
        link.symlink_to(self.directory)
        with self.assertRaises(ValueError):
            RuntimeState(link)


if __name__ == "__main__":
    unittest.main()
