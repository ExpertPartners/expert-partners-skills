"""Concurrent-user and restart regressions for existing Chrome selection."""

import json
import importlib
import os
from pathlib import Path
import pwd
import socket
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SCRIPTS = (
    Path(__file__).resolve().parents[2]
    / "plugins/operating-doctrine/skills/browser-automation/scripts"
)
sys.path.insert(0, str(SCRIPTS))
identity = importlib.import_module("chrome_identity")
browser_jobs = importlib.import_module("browser_jobs")
chrome_job_window = importlib.import_module("chrome_job_window")


class ChromeIdentityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.selected = {
            "uid": os.getuid(),
            "user": pwd.getpwuid(os.getuid()).pw_name,
            "session": "gui/" + str(os.getuid()),
            "chrome_data": str(self.root),
            "executable": "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        }
        self.config = {"browser_selection": self.selected}
        self.lock = self.root / "SingletonLock"
        self.lock.symlink_to(socket.gethostname() + "-123")

    def ps(self, uid=None, stamp="Thu Dec 17 12:49:17 2026"):
        return SimpleNamespace(
            returncode=0,
            stdout=f'{os.getuid() if uid is None else uid} 0 {stamp} {self.selected["executable"]}\n',
        )

    def commands(self, processes, stamp="Thu Dec 17 12:49:17 2026"):
        def run(argv, **kwargs):
            if "-U" in argv:
                self.assertEqual(
                    argv, ["/bin/ps", "-ww", "-U", str(os.getuid()), "-o", "pid=,comm="]
                )
                rows = [
                    f"{pid} {self.selected['executable']}"
                    for uid, pid in processes
                    if uid == int(argv[3])
                ]
                return SimpleNamespace(returncode=0, stdout="\n".join(rows))
            self.assertEqual(argv, ["/bin/ps", "-p", "123", "-o", "uid=,sess=,lstart=,comm="])
            return self.ps(stamp=stamp)

        return run

    def test_concurrent_users_select_exact_root(self):
        uid = os.getuid()
        run = self.commands([(uid + 1, 121), (uid, 123), (uid + 2, 125)])
        with patch.object(identity.subprocess, "run", side_effect=run):
            current = identity.snapshot(self.config)
        self.assertEqual(current["pid"], 123)
        self.assertEqual(current["uid"], uid)
        self.assertEqual(current["session"], self.selected["session"])

    def test_zero_two_or_non_singleton_current_user_mains_refuse(self):
        uid = os.getuid()
        for local in ([], [123, 124], [124]):
            processes = [(uid + 1, 125)] + [(uid, pid) for pid in local]
            with (
                self.subTest(local=local),
                patch.object(identity.subprocess, "run", side_effect=self.commands(processes)),
                patch.object(identity.time, "sleep"),
                self.assertRaisesRegex(browser_jobs.Refusal, "chrome_generation_ambiguous"),
            ):
                browser_jobs.chrome_generation(self.config)

    def test_peer_handoff_settles_for_configured_executable(self):
        self.selected["executable"] = str(self.root / "Chrome Beta")
        uid = os.getuid()
        processes = [(uid, 123), (uid, 124)]
        with (
            patch.object(identity.subprocess, "run", side_effect=self.commands(processes)),
            patch.object(identity.time, "sleep", side_effect=lambda _: processes.pop()) as sleep,
        ):
            self.assertEqual(identity.snapshot(self.config)["pid"], 123)
        sleep.assert_called_once()

    def test_wrong_user_session_and_root_refuse(self):
        for field, value in (("uid", os.getuid() + 1), ("user", "other"), ("session", "gui/999")):
            with self.subTest(field=field), self.assertRaises(identity.SelectionError):
                identity.snapshot({"browser_selection": {**self.selected, field: value}})
        with patch.object(identity.subprocess, "run", return_value=self.ps(uid=os.getuid() + 1)):
            with self.assertRaisesRegex(identity.SelectionError, "identity_mismatch"):
                identity.snapshot(self.config)

    def test_missing_stale_or_foreign_lock_never_falls_back(self):
        self.lock.unlink()
        with self.assertRaisesRegex(identity.SelectionError, "lock_unavailable"):
            identity.snapshot(self.config)
        self.lock.symlink_to("another-host-123")
        with self.assertRaisesRegex(identity.SelectionError, "lock_invalid"):
            identity.snapshot(self.config)
        self.lock.unlink()
        self.lock.symlink_to(socket.gethostname() + "-123")
        with patch.object(
            identity.subprocess, "run", return_value=SimpleNamespace(returncode=1, stdout="")
        ):
            with self.assertRaisesRegex(identity.SelectionError, "instance_missing"):
                identity.snapshot(self.config)

    def test_restart_and_pid_reuse_during_selection_refuse(self):
        with (
            patch.object(identity, "require_unique_main"),
            patch.object(
                identity.subprocess,
                "run",
                side_effect=[self.ps(), self.ps(stamp="Fri Dec 18 12:49:17 2026")],
            ),
        ):
            with self.assertRaisesRegex(identity.SelectionError, "instance_changed"):
                identity.snapshot(self.config)
        with (
            patch.object(identity, "require_unique_main"),
            patch.object(identity, "lock_pid", side_effect=[123, 456]),
            patch.object(identity.subprocess, "run", return_value=self.ps()),
        ):
            with self.assertRaisesRegex(identity.SelectionError, "instance_changed"):
                identity.snapshot(self.config)

    def test_generation_contract_stays_compatible_with_owned_receipts(self):
        with patch.object(
            identity.subprocess, "run", side_effect=self.commands([(os.getuid(), 123)])
        ):
            self.assertEqual(
                browser_jobs.chrome_generation(self.config),
                {"pid": 123, "started": "Thu Dec 17 12:49:17 2026"},
            )

    def test_profile_and_os_identity_are_separate_at_handoff(self):
        with patch.object(
            identity.subprocess, "run", side_effect=self.commands([(os.getuid(), 123)])
        ):
            current = identity.snapshot(self.config)
            env = identity.launch_environment({**self.config, "profile": "Profile 3"}, current)
        self.assertEqual(env["EP_BROWSER_PROFILE"], "Profile 3")
        self.assertEqual(json.loads(env["EP_BROWSER_SELECTION"])["user"], self.selected["user"])
        connector = "chrome-extension://mmlmfjhmonkocbjadbfplnigmagldckm/connect.html"
        with (
            patch.object(chrome_job_window, "selected_snapshot", return_value=current),
            patch.object(chrome_job_window, "existing_signed_in_profile") as profile,
        ):
            self.assertEqual(
                chrome_job_window.main(["--profile-directory=Default", connector], env), 2
            )
        profile.assert_not_called()

    def test_pinned_handoff_rechecks_restart_and_exact_process_age(self):
        executable = self.root / "Fake Chrome"
        executable.write_text("#!/bin/sh\nexit 0\n")
        executable.chmod(0o700)
        selected = {**self.selected, "executable": str(executable)}
        current = {
            **selected,
            "pid": 123,
            "started": "Thu Dec 17 12:49:17 2026",
            "process_session": "0",
        }
        env = {
            "EP_BROWSER_SELECTION": json.dumps(selected),
            "EP_BROWSER_INSTANCE": json.dumps(current),
            "EP_BROWSER_PROFILE": "Profile 3",
            "EP_BROWSER_EXPECTED_ACCOUNT": "worker@example.test",
            "EP_BROWSER_EXECUTABLE": str(executable),
        }
        connector = "chrome-extension://mmlmfjhmonkocbjadbfplnigmagldckm/connect.html"
        for restart in (False, True):
            executed = []
            answers = [current, current, {**current, "pid": 456} if restart else current]
            with (
                patch.object(chrome_job_window, "selected_snapshot", side_effect=answers),
                patch.object(chrome_job_window, "existing_signed_in_profile"),
                patch.object(
                    chrome_job_window.subprocess,
                    "run",
                    return_value=SimpleNamespace(stdout="01:00\n"),
                ) as age,
            ):
                status = chrome_job_window.main(
                    ["--profile-directory=Profile 3", connector],
                    env,
                    lambda *args: executed.append(args),
                )
            age.assert_called_once()
            self.assertEqual(age.call_args.args[0], ["/bin/ps", "-p", "123", "-o", "etime="])
            self.assertEqual(status, 2 if restart else 0)
            self.assertEqual(len(executed), 0 if restart else 1)
            if executed:
                self.assertIn("--user-data-dir=" + str(self.root), executed[0][1])

    def test_transport_refuses_restart_before_any_subprocess(self):
        route = browser_jobs.Route.__new__(browser_jobs.Route)
        route.preflight = lambda: {"pid": 456, "started": "new"}
        with patch.object(browser_jobs, "StdioClient") as transport:
            with self.assertRaisesRegex(browser_jobs.Refusal, "browser_instance_changed"):
                route.client("fixture", expected_generation={"pid": 123, "started": "old"})
        transport.assert_not_called()

    def test_single_digit_day_preserves_existing_receipt_stamp(self):
        stamp = "Thu Nov  5 16:16:24 2026"
        with patch.object(
            identity.subprocess, "run", side_effect=self.commands([(os.getuid(), 123)], stamp)
        ):
            self.assertEqual(identity.generation(self.config)["started"], stamp)


if __name__ == "__main__":
    unittest.main()
