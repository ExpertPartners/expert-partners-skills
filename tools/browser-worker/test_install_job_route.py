"""The entry-point producer never launches a browser or changes credentials."""

import hashlib
import importlib.util
import json
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = (
    Path(__file__).resolve().parents[2]
    / "plugins/operating-doctrine/skills/browser-automation/scripts"
)
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location(
    "browser_route_install_source", SCRIPTS / "install_job_route.py"
)
producer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(producer)


class InstallerTests(unittest.TestCase):
    def test_standby_requires_upgrade_and_never_runs_rollback(self):
        for flags in ([], ["--rollback"], ["--upgrade", "--rollback"]):
            argv = ["installer", "--config", "fixture", "--idle-standby", *flags]
            with patch.object(sys, "argv", argv), patch.object(sys, "stderr"):
                with self.assertRaises(SystemExit) as stop:
                    producer.main()
                self.assertEqual(stop.exception.code, 2)

    def fixture(self, root):
        root = Path(root)
        runtime = root / "produced skill"
        scripts = runtime / "scripts"
        scripts.mkdir(parents=True)
        manifest = []
        for name in (
            "browser_jobs.py",
            "chrome_job_window.py",
            "chrome_identity.py",
            "job_transport.py",
            "owned_pages.js",
            "identity_probe.js",
            "aqua_cleanup.py",
            "chrome_exact_cleanup.swift",
            "owned_pages_v2.js",
            "relay_bridge.cjs",
            "relay_broker.cjs",
            "relay_claims.cjs",
            "relay_facade.py",
            "relay_ownership.py",
            "relay_rpc.py",
            "browser_lifecycle.py",
            "browser_window_cleanup.py",
            "install_browser_lifecycle.py",
        ):
            content = ("fixture " + name).encode()
            (scripts / name).write_bytes(content)
            manifest.append(hashlib.sha256(content).hexdigest() + "  ./scripts/" + name)
        (runtime / "checksums.sha256").write_text("\n".join(manifest) + "\n")
        original = b"#!/bin/sh\n# existing protected credential bootstrap, unchanged\nexit 0\n"
        entry = root / "existing launcher.sh"
        entry.write_bytes(original)
        entry.chmod(0o755)
        settings = {
            "host": socket.gethostname(),
            "profile": "Default",
            "expected_account": "worker@example.test",
            "launcher": str(entry),
            "launcher_sha256": hashlib.sha256(original).hexdigest(),
            "bootstrap_lock": str(root / "private" / "bootstrap.lock"),
            "state_dir": str(root / "private" / "receipts"),
            "headless_hook": str(root / "hook.py"),
            "mcp_version": "fixture",
        }
        return settings, runtime, root / "private" / "route.json", original

    def apply(self, settings, runtime, dest, check=lambda *_: None):
        return producer.install(
            settings, runtime, dest, sys.executable, identity_check=check, running=lambda: True
        )

    def test_activation_backs_up_exact_bootstrap_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as root:
            settings, runtime, dest, original = self.fixture(root)
            checked = []
            first = self.apply(settings, runtime, dest, lambda *args: checked.append(args))
            self.assertTrue(first["changed"])
            backup = Path(first["backup"])
            self.assertEqual(backup.read_bytes(), original)
            self.assertEqual(backup.stat().st_mode & 0o777, 0o700)
            self.assertEqual(dest.stat().st_mode & 0o777, 0o600)
            config = json.loads(dest.read_text())
            self.assertEqual(config["launcher"], str(backup))
            self.assertEqual(config["launcher_sha256"], settings["launcher_sha256"])
            wrapper = Path(settings["launcher"]).read_text()
            self.assertIn("browser_jobs.py", wrapper)
            self.assertNotIn("protected credential", wrapper)
            self.assertFalse(self.apply(settings, runtime, dest)["changed"])
            self.assertEqual(checked, [("Default", "worker@example.test")])

    def displaced(self, root):
        import shutil

        root = Path(root).resolve()
        settings, runtime, dest, original = self.fixture(root)
        self.apply(settings, runtime, dest)
        entry = Path(settings["launcher"])
        before = Path(root) / "before.sh"
        after = Path(root) / "after.sh"
        shutil.copy2(entry, before)
        other = Path(root) / "alternate release"
        shutil.copytree(runtime, other)
        entry.write_bytes(before.read_bytes().replace(bytes(runtime), bytes(other)))
        shutil.copy2(entry, after)
        return dest, entry, before, after, runtime, other, original

    def test_restore_archived_entry_preserves_receipt_then_normal_upgrade(self):
        with tempfile.TemporaryDirectory() as root:
            dest, entry, before, after, runtime, other, original = self.displaced(root)
            receipt = dest.with_suffix(".rollback.json")
            prior = receipt.read_bytes()
            with self.assertRaisesRegex(producer.InstallRefusal, "upgrade_drift"):
                producer.upgrade(dest, runtime, sys.executable)
            result = producer.restore_recorded_entry(dest, before, after)
            self.assertEqual(entry.read_bytes(), before.read_bytes())
            self.assertEqual(receipt.read_bytes(), prior)
            saved = Path(result["saved"])
            self.assertEqual((saved / "entry.sh").read_bytes(), after.read_bytes())
            self.assertEqual((saved / "rollback.json").read_bytes(), prior)
            self.assertEqual((saved / "config.json").read_bytes(), dest.read_bytes())
            self.assertTrue(producer.upgrade(dest, other, sys.executable)["changed"])
            producer.rollback(dest)
            self.assertEqual(entry.read_bytes(), original)

    def test_restore_cannot_be_combined_with_upgrade_or_rollback(self):
        for action in ("--upgrade", "--rollback"):
            argv = [
                "installer",
                "--config",
                "fixture",
                "--restore-recorded-entry",
                "a",
                "b",
                action,
            ]
            with patch.object(sys, "argv", argv), patch.object(sys, "stderr"):
                with self.assertRaises(SystemExit) as stop:
                    producer.main()
                self.assertEqual(stop.exception.code, 2)

    def test_restore_refuses_unproven_or_changed_state(self):
        for case in ("before", "after", "extra", "config", "backup", "runtime", "link"):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as root:
                dest, entry, before, after, runtime, _, _ = self.displaced(root)
                receipt = dest.with_suffix(".rollback.json")
                if case == "before":
                    before.write_bytes(after.read_bytes())
                elif case == "after":
                    after.write_bytes(before.read_bytes())
                elif case == "extra":
                    entry.write_bytes(entry.read_bytes() + b"extra command\n")
                    after.write_bytes(entry.read_bytes())
                elif case == "config":
                    entry.write_bytes(entry.read_bytes().replace(bytes(dest), b"/different"))
                    after.write_bytes(entry.read_bytes())
                elif case == "backup":
                    Path(json.loads(dest.read_text())["launcher"]).write_bytes(b"changed")
                elif case == "runtime":
                    (runtime / "scripts/browser_jobs.py").write_bytes(b"changed")
                elif case == "link":
                    entry.unlink()
                    entry.symlink_to(after)
                saved = entry.read_bytes(), receipt.read_bytes(), dest.read_bytes()
                with self.assertRaises(producer.InstallRefusal):
                    producer.restore_recorded_entry(dest, before, after)
                self.assertEqual(
                    saved, (entry.read_bytes(), receipt.read_bytes(), dest.read_bytes())
                )

    def test_upgrade_preserves_bootstrap_and_rollback(self):
        with tempfile.TemporaryDirectory() as root:
            settings, runtime, dest, original = self.fixture(root)
            self.apply(settings, runtime, dest)
            upgraded = Path(root) / "next"
            import shutil

            shutil.copytree(runtime, upgraded)
            self.assertTrue(producer.upgrade(dest, upgraded, sys.executable)["changed"])
            self.assertFalse(producer.upgrade(dest, upgraded, sys.executable)["changed"])
            producer.rollback(dest)
            self.assertEqual(Path(settings["launcher"]).read_bytes(), original)

    def test_source_or_artifact_drift_does_not_change_entry(self):
        with tempfile.TemporaryDirectory() as root:
            settings, runtime, dest, original = self.fixture(root)
            (runtime / "scripts/browser_jobs.py").write_text("changed")
            with self.assertRaises(producer.InstallRefusal):
                self.apply(settings, runtime, dest)
            self.assertEqual(Path(settings["launcher"]).read_bytes(), original)
            settings, runtime, dest, original = self.fixture(Path(root) / "second")
            settings["launcher_sha256"] = "0" * 64
            with self.assertRaises(producer.InstallRefusal):
                self.apply(settings, runtime, dest)
            self.assertEqual(Path(settings["launcher"]).read_bytes(), original)

    def test_upgrade_requires_separate_relay_opt_in(self):
        with tempfile.TemporaryDirectory() as root:
            settings, runtime, dest, _ = self.fixture(root)
            self.apply(settings, runtime, dest)
            bundle = runtime / "fixture.cjs"
            bundle.write_text("fixture")
            relay = {
                "node": sys.executable,
                "bundle": str(bundle),
                "bundle_sha256": hashlib.sha256(bundle.read_bytes()).hexdigest(),
                "helper": "/fixture/helper",
                "helper_sha256": "0" * 64,
            }
            with patch.object(producer, "AquaCleanup"):
                for enabled in (True, False):
                    producer.upgrade(dest, runtime, sys.executable, relay, enabled)
                    self.assertIs(json.loads(dest.read_text())["relay_v2"]["enabled"], enabled)
            with self.assertRaises(producer.InstallRefusal):
                producer.upgrade(dest, runtime, sys.executable, enable_relay_v2=True)

    def test_identity_probe_drift_stops_install_and_upgrade(self):
        with tempfile.TemporaryDirectory() as root:
            settings, runtime, dest, original = self.fixture(root)
            probe = runtime / "scripts/identity_probe.js"
            original_probe = probe.read_bytes()
            probe.write_text("changed")
            with self.assertRaises(producer.InstallRefusal):
                self.apply(settings, runtime, dest)
            self.assertEqual(Path(settings["launcher"]).read_bytes(), original)
            probe.write_bytes(original_probe)
            self.apply(settings, runtime, dest)
            installed = Path(settings["launcher"]).read_bytes()
            probe.write_text("changed")
            with self.assertRaises(producer.InstallRefusal):
                producer.upgrade(dest, runtime, sys.executable)
            self.assertEqual(Path(settings["launcher"]).read_bytes(), installed)

    def test_unsigned_profile_stops_before_activation(self):
        with tempfile.TemporaryDirectory() as root:
            settings, runtime, dest, original = self.fixture(root)

            def unsigned(*_):
                raise ValueError("fixture unsigned")

            with self.assertRaises(ValueError):
                self.apply(settings, runtime, dest, unsigned)
            self.assertEqual(Path(settings["launcher"]).read_bytes(), original)
            self.assertFalse(dest.exists())

    def test_rollback_restores_exact_bytes_and_preserves_backup(self):
        with tempfile.TemporaryDirectory() as root:
            settings, runtime, dest, original = self.fixture(root)
            installed = self.apply(settings, runtime, dest)
            self.assertTrue(producer.rollback(dest)["restored"])
            self.assertEqual(Path(settings["launcher"]).read_bytes(), original)
            self.assertEqual(Path(settings["launcher"]).stat().st_mode & 0o777, 0o755)
            self.assertTrue(Path(installed["backup"]).exists())


if __name__ == "__main__":
    unittest.main()
