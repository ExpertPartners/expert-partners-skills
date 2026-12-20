"""Offline test for factory-update.sh: a stub droid installs a new release folder and
removes the old one, as the real command does, and the script must leave the old
path resolving to the new release so running sessions keep their hooks."""

import os
import hashlib
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
SCRIPT = HERE / "factory-update.sh"

STUB = textwrap.dedent('''\
    #!/usr/bin/env bash
    echo "$*" >> "$STUB_CALLS"
    [[ "$1 $2" == "plugin marketplace" ]] && exit 0
    if [[ "$1 $2" == "plugin update" ]]; then
      [[ -n "${STUB_FAIL:-}" ]] && exit 1
      [[ -n "${STUB_NOOP:-}" ]] && exit 0
      plugin_dir="$FACTORY_PLUGIN_CACHE/expert-partners-skills-ab/operating-doctrine-cd"
      if [[ -n "${STUB_STAGE:-}" ]]; then
        mkdir -p "$plugin_dir/stage333/hooks" && echo new > "$plugin_dir/stage333/hooks/native_save.py"
        rm -rf "$plugin_dir/old111"
        sleep "$STUB_STAGE"
        mv "$plugin_dir/stage333" "$plugin_dir/new222"
        exit 0
      fi
      release="${STUB_RELEASE:-new222}"
      mkdir -p "$plugin_dir/$release/hooks" && echo new > "$plugin_dir/$release/hooks/native_save.py"
      if [[ -n "${STUB_LAUNCHER_SOURCE:-}" ]]; then
        mkdir -p "$plugin_dir/$release/skills/browser-automation/scripts"
        cp "$STUB_LAUNCHER_SOURCE" "$plugin_dir/$release/skills/browser-automation/scripts/codex-private-browser.py"
      fi
      [[ "$release" == new222 ]] || rm -rf "$plugin_dir/new222"
      rm -rf "$plugin_dir/old111"
      if [[ -n "${STUB_LINGER:-}" ]]; then
        sleep "$STUB_LINGER"
        if [[ -f "$plugin_dir/old111/hooks/native_save.py" ]]; then echo resolved; else echo missing; fi > "$STUB_PROBE"
      fi
    fi
''')


class FactoryUpdateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.home = root / "home"
        self.home.mkdir()
        self.cache = root / "cache"
        self.plugin_dir = self.cache / "expert-partners-skills-ab" / "operating-doctrine-cd"
        (self.plugin_dir / "old111" / "hooks").mkdir(parents=True)
        (self.plugin_dir / "old111" / "hooks" / "native_save.py").write_text("old")
        self.droid = root / "droid"
        self.droid.write_text(STUB)
        self.droid.chmod(0o755)
        self.calls = root / "calls"
        self.env = {
            **os.environ,
            "HOME": str(self.home),
            "DROID_BIN": str(self.droid),
            "FACTORY_PLUGIN_CACHE": str(self.cache),
            "STUB_CALLS": str(self.calls),
        }

    def tearDown(self):
        self.tmp.cleanup()

    def run_script(self, **extra):
        return subprocess.run(
            ["bash", str(SCRIPT)], env={**self.env, **extra}, capture_output=True, text=True
        )

    def test_a_removed_release_keeps_resolving_to_the_current_release(self):
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        old = self.plugin_dir / "old111"
        self.assertTrue(old.is_symlink())
        self.assertEqual(os.readlink(old), "new222")
        self.assertEqual((old / "hooks" / "native_save.py").read_text().strip(), "new")
        self.assertIn(
            "plugin update operating-doctrine@expert-partners-skills --scope user",
            self.calls.read_text(),
        )

    def test_a_second_run_keeps_the_alias_and_reports_current(self):
        self.run_script()
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("current release new222", result.stdout)

    def test_symlink_and_standalone_copy_preserve_successful_native_update(self):
        for copied in (False, True):
            with self.subTest(copied=copied):
                entry = self.home / ("copied-update.sh" if copied else "linked-update.sh")
                if copied:
                    entry.write_bytes(SCRIPT.read_bytes())
                else:
                    entry.symlink_to(SCRIPT)
                result = subprocess.run(
                    ["bash", str(entry)], env=self.env, capture_output=True, text=True
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("current release new222", result.stdout)

    def test_a_no_op_update_after_a_run_keeps_the_existing_alias(self):
        self.run_script()
        result = self.run_script(STUB_NOOP="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(os.readlink(self.plugin_dir / "old111"), "new222")
        self.assertIn("current release new222", result.stdout)

    def test_a_removed_release_resolves_while_the_update_is_still_running(self):
        probe = Path(self.tmp.name) / "probe"
        result = self.run_script(STUB_LINGER="1", STUB_PROBE=str(probe))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(probe.read_text().strip(), "resolved")

    def test_an_alias_made_to_a_staging_folder_is_repointed_at_the_final_release(self):
        result = self.run_script(STUB_STAGE="0.5")
        self.assertEqual(result.returncode, 0, result.stderr)
        old = self.plugin_dir / "old111"
        self.assertEqual(os.readlink(old), "new222")
        self.assertEqual((old / "hooks" / "native_save.py").read_text().strip(), "new")

    def test_a_first_install_with_no_prior_release_reports_current(self):
        for p in sorted(self.plugin_dir.rglob("*"), reverse=True):
            p.unlink() if p.is_file() else p.rmdir()
        result = self.run_script(STUB_LINGER="0.3", STUB_PROBE=os.devnull)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("current release new222", result.stdout)

    def test_a_failed_update_is_reported_and_nothing_is_aliased(self):
        result = self.run_script(STUB_FAIL="1")
        self.assertEqual(result.returncode, 1)
        self.assertFalse((self.plugin_dir / "old111").is_symlink())
        self.assertTrue((self.plugin_dir / "old111" / "hooks" / "native_save.py").exists())

    def test_supported_shortcut_tracks_this_and_future_releases_without_execution(self):
        entry = self.home / ".local/bin/codex-private-browser"
        entry.parent.mkdir(parents=True)
        entry.write_bytes(b"old launcher\n")
        entry.chmod(0o700)
        before = entry.stat()
        supported = self.home / "supported-bin/codex-private-browser"
        supported.parent.mkdir()
        supported.symlink_to(entry)
        source = self.home / "source.py"
        marker = self.home / "must-not-run"
        for release, payload in (
            ("new222", b"new launcher\n"),
            ("future333", b"future launcher\n"),
        ):
            previous = entry.read_bytes()
            source.write_bytes(b"#!/bin/sh\ntouch " + str(marker).encode() + b"\n" + payload)
            result = self.run_script(STUB_LAUNCHER_SOURCE=str(source), STUB_RELEASE=release)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(supported.read_bytes(), source.read_bytes())
            self.assertEqual(os.readlink(supported), str(entry))
            self.assertEqual(entry.stat().st_mode, before.st_mode)
            self.assertEqual(
                (entry.stat().st_uid, entry.stat().st_gid), (before.st_uid, before.st_gid)
            )
            backup = (
                self.home
                / "maintenance/browser-shortcut-backups"
                / hashlib.sha256(previous).hexdigest()
            )
            self.assertEqual(backup.read_bytes(), previous)
            self.assertEqual(backup.stat().st_mode, before.st_mode)
            self.assertFalse(marker.exists())
            current = entry.stat()
            result = self.run_script(STUB_NOOP="1")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                (entry.stat().st_ino, entry.stat().st_mtime_ns),
                (current.st_ino, current.st_mtime_ns),
            )

    def test_read_only_shortcut_is_refreshed_and_stays_read_only(self):
        entry = self.home / ".local/bin/codex-private-browser"
        entry.parent.mkdir(parents=True)
        entry.write_bytes(b"old launcher\n")
        entry.chmod(0o500)
        source = self.home / "source.py"
        source.write_bytes(b"new launcher\n")
        result = self.run_script(STUB_LAUNCHER_SOURCE=str(source))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(entry.read_bytes(), b"new launcher\n")
        self.assertEqual(entry.stat().st_mode & 0o7777, 0o500)
        backup = (
            self.home
            / "maintenance/browser-shortcut-backups"
            / hashlib.sha256(b"old launcher\n").hexdigest()
        )
        self.assertEqual(backup.read_bytes(), b"old launcher\n")
        self.assertEqual(backup.stat().st_mode & 0o7777, 0o500)

    def test_retry_after_mode_change_refreshes_a_stale_backup(self):
        entry = self.home / ".local/bin/codex-private-browser"
        entry.parent.mkdir(parents=True)
        entry.write_bytes(b"old launcher\n")
        entry.chmod(0o755)
        backups = self.home / "maintenance/browser-shortcut-backups"
        backups.mkdir(parents=True)
        stale = backups / hashlib.sha256(b"old launcher\n").hexdigest()
        stale.write_bytes(b"old launcher\n")
        stale.chmod(0o555)
        source = self.home / "source.py"
        source.write_bytes(b"new launcher\n")
        result = self.run_script(STUB_LAUNCHER_SOURCE=str(source))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(entry.read_bytes(), b"new launcher\n")
        self.assertEqual(entry.stat().st_mode & 0o7777, 0o755)
        self.assertEqual(stale.read_bytes(), b"old launcher\n")
        self.assertEqual(stale.stat().st_mode & 0o7777, 0o755)
        self.assertEqual([p.name for p in backups.iterdir()], [stale.name])

    def test_failed_update_does_not_replace_supported_shortcut(self):
        entry = self.home / ".local/bin/codex-private-browser"
        entry.parent.mkdir(parents=True)
        entry.write_bytes(b"old launcher\n")
        entry.chmod(0o700)
        result = self.run_script(STUB_FAIL="1")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(entry.read_bytes(), b"old launcher\n")

    def test_missing_packaged_launcher_leaves_supported_shortcut_unchanged(self):
        entry = self.home / ".local/bin/codex-private-browser"
        entry.parent.mkdir(parents=True)
        entry.write_bytes(b"old launcher\n")
        entry.chmod(0o700)
        result = self.run_script()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(entry.read_bytes(), b"old launcher\n")


if __name__ == "__main__":
    unittest.main()
