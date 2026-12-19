"""Ownership and terminal evidence, not age, authorize entire-window cleanup."""

import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

SCRIPTS = (
    Path(__file__).resolve().parents[2]
    / "plugins/operating-doctrine/skills/browser-automation/scripts"
)
sys.path.insert(0, str(SCRIPTS))


def load(name):
    # Loaded by path: these scripts sit outside the dependency checker's local scope.
    found = importlib.util.spec_from_file_location(name, SCRIPTS / (name + ".py"))
    module = importlib.util.module_from_spec(found)
    sys.modules[name] = module
    found.loader.exec_module(module)
    return module


lifecycle = load("browser_lifecycle")
hook = load("browser_window_cleanup")
browser_jobs = load("browser_jobs")
installer = load("install_browser_lifecycle")


class LifecycleTests(unittest.TestCase):
    def test_unowned_sweep_cli_accepts_action_rows(self):
        import contextlib
        import io

        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "route.json"
            config.write_text(json.dumps({"state_dir": directory}))
            rows = [{"action": "held", "reason": "owner_job_running", "job": "a" * 32}]
            with (
                patch.object(
                    sys, "argv", ["browser_lifecycle", "--config", str(config), "--sweep-unowned"]
                ),
                patch.object(lifecycle, "sweep_unowned", return_value=rows),
                contextlib.redirect_stdout(io.StringIO()) as output,
            ):
                self.assertEqual(lifecycle.main(), 0)
            summary = json.loads(output.getvalue())
            self.assertEqual(summary["counts"], {"held:owner_job_running": 1})
            self.assertEqual(summary["changed"], rows)

    def test_unowned_sweep_cli_runs_every_pass_and_fails_loudly(self):
        import contextlib
        import io

        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "route.json"
            config.write_text(json.dumps({"state_dir": directory}))
            closed = [{"action": "closed", "reason": "orphan_isolation_tab", "tab": 3}]
            with (
                patch.object(
                    sys, "argv", ["browser_lifecycle", "--config", str(config), "--sweep-unowned"]
                ),
                patch.object(lifecycle, "sweep_unowned", side_effect=RuntimeError("boom")),
                patch.object(lifecycle, "reap_stale_facades", return_value=[]),
                patch.object(lifecycle, "reap_orphan_isolation_tabs", return_value=closed),
                contextlib.redirect_stdout(io.StringIO()) as output,
            ):
                self.assertEqual(lifecycle.main(), 1)
            summary = json.loads(output.getvalue())
            self.assertEqual(
                summary["counts"],
                {"failed:sweep_unowned": 1, "closed:orphan_isolation_tab": 1},
            )
            logged = (Path(directory) / lifecycle.SWEEP_LOG).read_text()
            self.assertIn('"reason": "sweep_unowned"', logged)

    def setUp(self):
        self.sessions = tempfile.TemporaryDirectory()
        self.addCleanup(self.sessions.cleanup)
        self.receipts = tempfile.TemporaryDirectory()
        self.addCleanup(self.receipts.cleanup)
        patcher = patch.dict(
            os.environ,
            {
                "EP_BROWSER_LIFECYCLE_SESSIONS": self.sessions.name,
                "EP_BROWSER_LIFECYCLE_RECEIPTS": self.receipts.name,
            },
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def receipt(self, root, job_id="a" * 32, **fields):
        row = {
            "job_id": job_id,
            "status": "ready",
            "control_socket": "control-0000000000000000.sock",
            **fields,
        }
        lifecycle.atomic_json(Path(root) / (job_id + ".json"), row)
        return row

    def test_hook_supplies_native_session_before_creation(self):
        tool_name = "mcp__playwright__browser_job_start"
        manifest = json.loads((SCRIPTS.parents[2] / "hooks/hooks.json").read_text())
        cleanup = next(
            group
            for group in manifest["hooks"]["PreToolUse"]
            if any("browser_window_cleanup.py" in handler["command"] for handler in group["hooks"])
        )
        matcher = cleanup["matcher"]
        # Codex interprets bare names and pipe-separated bare names as exact matches.
        if re.fullmatch(r"[A-Za-z0-9_|]+", matcher):
            self.assertIn(tool_name, matcher.split("|"))
        else:
            self.assertRegex(tool_name, matcher)
        calls = []
        output = hook.handle(
            {
                "session_id": "native-session",
                "hook_event_name": "PreToolUse",
                "tool_name": tool_name,
                "tool_input": {"name": "fixture", "owner_session_id": "wrong"},
            },
            calls.append,
        )
        self.assertEqual(
            output["hookSpecificOutput"]["updatedInput"],
            {"name": "fixture", "owner_session_id": "native-session"},
        )
        self.assertEqual(calls, [])

    def test_codex_owner_rewrite_includes_allow_decision(self):
        with patch.dict(os.environ, {"PLUGIN_ROOT": "/plugin", "PLUGIN_DATA": "/plugin-data"}):
            output = hook.handle(
                {
                    "session_id": "native-session",
                    "hook_event_name": "PreToolUse",
                    "tool_name": "mcp__playwright__browser_job_start",
                    "tool_input": {"name": "fixture"},
                },
                self.fail,
            )
        self.assertEqual(
            output["hookSpecificOutput"],
            {
                "hookEventName": "PreToolUse",
                "permissionDecision": "allow",
                "updatedInput": {"name": "fixture", "owner_session_id": "native-session"},
            },
        )

    def test_hook_binds_start_response_and_existing_job(self):
        calls = []
        payload = {
            "session_id": "native-session",
            "hook_event_name": "PostToolUse",
            "tool_name": "mcp__playwright__browser_job_start",
            "tool_response": {
                "content": [{"type": "text", "text": json.dumps({"job_id": "b" * 32})}]
            },
        }
        hook.handle(payload, calls.append)
        self.assertEqual(
            calls, [{"action": "bind", "session_id": "native-session", "job_id": "b" * 32}]
        )
        payload.update(
            hook_event_name="PreToolUse",
            tool_name="mcp__playwright__browser_tabs",
            tool_input={"job_id": "b" * 32},
        )
        hook.handle(payload, calls.append)
        self.assertEqual(len(calls), 1)

    def test_native_stop_and_session_end_not_idle_or_archiving(self):
        calls = []
        start = {
            "session_id": "native-session",
            "hook_event_name": "PreToolUse",
            "tool_name": "mcp__playwright__browser_job_start",
            "tool_input": {"name": "x"},
        }
        for event in ("Stop", "SessionEnd", "Notification", "SubagentStop"):
            hook.handle(start, calls.append)
            hook.handle({"session_id": "native-session", "hook_event_name": event}, calls.append)
        self.assertEqual([x["event"] for x in calls], ["Stop", "SessionEnd"])
        self.assertEqual([x["action"] for x in calls], ["finish_session", "finish_session"])

    def test_sessions_without_browser_jobs_never_reach_browser_host(self):
        calls = []
        hook.handle({"session_id": "plain-session", "hook_event_name": "Stop"}, calls.append)
        hook.handle({"session_id": "plain-session", "hook_event_name": "SessionEnd"}, calls.append)
        self.assertEqual(calls, [])

    def test_failed_stop_blocks_once_then_never_loops(self):
        env = {
            **os.environ,
            "EP_BROWSER_LIFECYCLE_SESSIONS": os.environ["EP_BROWSER_LIFECYCLE_SESSIONS"],
            "EP_BROWSER_LIFECYCLE_CONFIG": "/nonexistent/lifecycle.json",
        }
        (Path(env["EP_BROWSER_LIFECYCLE_SESSIONS"]) / "loop-session").touch()
        outputs = []
        for active in (False, True):
            run = subprocess.run(
                [sys.executable, str(SCRIPTS / "browser_window_cleanup.py")],
                text=True,
                capture_output=True,
                env=env,
                timeout=10,
                input=json.dumps(
                    {
                        "session_id": "loop-session",
                        "hook_event_name": "Stop",
                        "stop_hook_active": active,
                    }
                ),
            )
            outputs.append((run.returncode, json.loads(run.stdout)))
        self.assertEqual(outputs[0][0], 2)
        self.assertEqual(outputs[0][1]["decision"], "block")
        self.assertEqual(outputs[1][0], 0)
        self.assertNotIn("decision", outputs[1][1])

    def _run_hook_with_unreachable_host(self, payload):
        env = {
            **os.environ,
            "EP_NATIVE_TAB_TRACKING": "1",
            "EP_BROWSER_LIFECYCLE_CONFIG": "/nonexistent/lifecycle.json",
        }
        return subprocess.run(
            [sys.executable, str(SCRIPTS / "browser_window_cleanup.py")],
            text=True,
            capture_output=True,
            env=env,
            timeout=10,
            input=json.dumps(payload),
        )

    def test_large_drive_fetch_does_not_require_browser_cleanup(self):
        for tool in ("mcp__codex_apps__google_drive_fetch", "functions.exec"):
            with self.subTest(tool=tool):
                run = self._run_hook_with_unreachable_host(
                    {
                        "session_id": "drive-reader",
                        "hook_event_name": "PostToolUse",
                        "tool_name": tool,
                        "tool_input": {"url": "https://drive.google.com/example"},
                        "tool_response": {"content": "x" * 1100000},
                    }
                )
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertEqual(json.loads(run.stdout), {})
                self.assertFalse((hook.marker_dir() / "drive-reader").exists())

    def test_identity_preflight_never_enrolls_or_cleans_native_tabs(self):
        calls = []
        with patch.dict(os.environ, {"EP_NATIVE_TAB_TRACKING": "1"}):
            for name in (
                "browser_identity_check",
                "mcp__playwright-ember__browser_identity_check",
                "mcp__playwright-allison__browser_identity_check",
                "tools.mcp.playwright_ember.browser_identity_check",
            ):
                for existing_marker in (False, True):
                    marker = hook.marker_dir() / "identity-reader"
                    if existing_marker:
                        marker.touch()
                    for event in ("PreToolUse", "PostToolUse"):
                        reply = hook.handle(
                            {
                                "session_id": "identity-reader",
                                "hook_event_name": event,
                                "tool_name": name,
                                "tool_input": {
                                    "surface": "alexa_web",
                                    "expected": "browser_job_start",
                                },
                                "tool_response": {"isError": True},
                            },
                            calls.append,
                        )
                        self.assertEqual(reply, {})
                        self.assertEqual(marker.exists(), existing_marker)
                    marker.unlink(missing_ok=True)
        self.assertEqual(calls, [])

    def test_api_data_cannot_claim_a_browser_or_peer_job(self):
        calls = []
        with patch.dict(os.environ, {"EP_NATIVE_TAB_TRACKING": "1"}):
            for event in ("PreToolUse", "PostToolUse"):
                for name in (
                    "mcp__codex_apps__google_drive_fetch",
                    "mcp__google_workspace__google_api",
                ):
                    hook.handle(
                        {
                            "hook_event_name": event,
                            "tool_name": name,
                            "tool_input": {"query": "browser_job_start playwright"},
                            "tool_response": {"job_id": "a" * 32},
                            "session_id": "drive-reader",
                        },
                        calls.append,
                    )
            self.assertFalse((hook.marker_dir() / "drive-reader").exists())
        self.assertEqual(calls, [])

    def test_read_only_ids_never_enroll_or_bind_a_session(self):
        calls = []
        with patch.dict(os.environ, {"EP_NATIVE_TAB_TRACKING": "1"}):
            for name in ("Read", "Grep", "Glob", "LS", "SendMessage", "MessageUser"):
                for event in ("PreToolUse", "PostToolUse"):
                    with self.subTest(name=name, event=event):
                        hook.handle(
                            {
                                "session_id": "text-reader",
                                "hook_event_name": event,
                                "tool_name": name,
                                "tool_input": {"text": "browser_job_start playwright"},
                                "tool_response": {"job_id": "a" * 32},
                            },
                            calls.append,
                        )
        self.assertEqual(calls, [])
        self.assertFalse((hook.marker_dir() / "text-reader").exists())

    def test_no_job_stop_clears_only_its_marker_without_browser_generation(self):
        native = load("native_tab_ownership")

        with tempfile.TemporaryDirectory() as root:
            config = {"state_dir": root, "relay_v2": {"present": True}}
            marker = hook.marker_dir() / "text-reader"
            marker.touch()
            peer = hook.marker_dir() / "peer"
            peer.touch()

            def dispatch(request):
                lifecycle.terminal(root, request["session_id"], request["event"])
                return lifecycle.sweep(config, request["session_id"])

            with (
                patch.object(native, "backend", return_value=object()),
                patch.object(native, "generation", side_effect=RuntimeError("ambiguous")),
            ):
                hook.handle({"session_id": "text-reader", "hook_event_name": "Stop"}, dispatch)
            self.assertFalse(marker.exists())
            self.assertTrue(peer.exists())
            receipt = json.loads((hook.receipt_dir() / "text-reader.json").read_text())
            self.assertEqual(receipt["other"], [])
            self.assertFalse(receipt["queued"])
            self.assertEqual(hook.cleanup_line("text-reader"), "browser windows closed: 0")

    def test_no_job_terminal_requests_complete_without_queuing(self):
        import contextlib
        import io

        with tempfile.TemporaryDirectory() as root:
            config = Path(root) / "route.json"
            config.write_text(json.dumps({"state_dir": root, "relay_v2": {"present": True}}))
            for event in ("Stop", "SessionEnd", "Interrupt"):
                with (
                    self.subTest(event=event),
                    patch.object(sys, "argv", ["lifecycle", "--config", str(config), "--request"]),
                    patch.object(
                        sys,
                        "stdin",
                        io.StringIO(
                            json.dumps(
                                {
                                    "action": "finish_session",
                                    "session_id": "no-jobs",
                                    "event": event,
                                }
                            )
                        ),
                    ),
                    patch.object(
                        lifecycle.subprocess, "Popen", side_effect=AssertionError("queued")
                    ),
                    contextlib.redirect_stdout(io.StringIO()) as output,
                ):
                    self.assertEqual(lifecycle.main(), 0)
                    self.assertEqual(json.loads(output.getvalue()), [])

    def test_wrapped_read_output_and_status_ids_are_not_ownership(self):
        calls = []
        with patch.dict(os.environ, {"EP_NATIVE_TAB_TRACKING": "1"}):
            for name in ("Script", "functions.exec", "mcp__playwright__browser_job_status"):
                hook.handle(
                    {
                        "session_id": "reader",
                        "hook_event_name": "PostToolUse",
                        "tool_name": name,
                        "tool_input": {"script": "Read browser_job_start", "job_id": "a" * 32},
                        "tool_response": {"output": json.dumps({"job_id": "b" * 32})},
                    },
                    calls.append,
                )
        self.assertNotIn("bind", [call["action"] for call in calls])

    def test_unrelated_tool_needs_no_marker_storage(self):
        with patch.object(hook, "marker_dir", side_effect=OSError("unavailable")):
            self.assertEqual(
                hook.handle(
                    {
                        "hook_event_name": "PostToolUse",
                        "tool_name": "mcp__codex_apps__google_drive_fetch",
                        "session_id": "drive-reader",
                    },
                    self.fail,
                ),
                {},
            )

    def test_large_browser_result_still_requires_cleanup(self):
        run = self._run_hook_with_unreachable_host(
            {
                "hook_event_name": "PostToolUse",
                "tool_name": "mcp__playwright__browser_navigate",
                "session_id": "browser-owner",
                "tool_response": {"text": "x" * 1100000},
            }
        )
        self.assertEqual(run.returncode, 2)
        self.assertIn("cleanup incomplete", run.stderr)
        self.assertLess(len(run.stderr), 300)

    def test_words_in_a_command_or_file_never_block_when_the_browser_host_is_down(self):
        for tool, args in (
            ("Bash", {"command": "grep -n browser_window_cleanup hooks.json"}),
            ("Read", {"file_path": "/tmp/playwright-notes.md"}),
            ("Bash", {"command": "ls ~/.config/expert-partners/browser-jobs"}),
        ):
            with self.subTest(tool=tool, args=args):
                run = self._run_hook_with_unreachable_host(
                    {
                        "session_id": "reader-session",
                        "hook_event_name": "PostToolUse",
                        "tool_name": tool,
                        "tool_input": args,
                        "tool_response": {"stdout": "ok"},
                    }
                )
                self.assertEqual(run.returncode, 0)
                self.assertNotIn("incomplete", run.stdout + run.stderr)
                self.assertNotIn("decision", run.stdout)

    def test_a_real_browser_call_or_opener_still_reports_incomplete_cleanup(self):
        for tool, args in (
            ("mcp__playwright-ember__browser_navigate", {"url": "https://example.com"}),
            (
                "Bash",
                {"command": "chrome_profile_state.py --open --session s --purpose task"},
            ),
        ):
            with self.subTest(tool=tool):
                run = self._run_hook_with_unreachable_host(
                    {
                        "session_id": "owner-session",
                        "hook_event_name": "PostToolUse",
                        "tool_name": tool,
                        "tool_input": args,
                        "tool_response": {"stdout": "ok"},
                    }
                )
                self.assertEqual(run.returncode, 2)
                self.assertIn("cleanup incomplete", run.stderr)

    def test_bind_failure_never_blocks_browser_call_and_legacy_jobs_stay_manual(self):
        def refuse(_):
            raise RuntimeError("legacy_route_not_bound")

        payload = {
            "session_id": "s1",
            "hook_event_name": "PreToolUse",
            "tool_name": "mcp__playwright__browser_click",
            "tool_input": {"job_id": "d" * 32},
        }
        self.assertEqual(hook.handle(payload, refuse), {})
        self.assertFalse((Path(self.sessions.name) / "s1").exists())
        with tempfile.TemporaryDirectory() as root:
            lifecycle.atomic_json(
                Path(root) / ("e" * 32 + ".json"), {"job_id": "e" * 32, "status": "ready"}
            )
            with self.assertRaisesRegex(ValueError, "legacy_route_not_bound"):
                lifecycle.bind(root, "e" * 32, "s1")

    def test_owner_binding_is_private_immutable_and_missing_owner_is_preserved(self):
        with tempfile.TemporaryDirectory() as root:
            receipt = self.receipt(root)
            first = lifecycle.bind(root, receipt["job_id"], "session-one")
            self.assertEqual(lifecycle.bind(root, receipt["job_id"], "session-one"), first)
            with self.assertRaisesRegex(ValueError, "peer_session"):
                lifecycle.bind(root, receipt["job_id"], "session-two")
            self.assertEqual(
                lifecycle.owner_path(root, receipt["job_id"]).stat().st_mode & 0o777, 0o600
            )
            self.assertEqual(lifecycle.sweep({"state_dir": root}), [])
            with self.assertRaises(ValueError):
                lifecycle.bind(root, "../bad", "session-one")

    def test_nightly_sweep_only_terminal_owned_jobs_even_if_peer_old(self):
        with tempfile.TemporaryDirectory() as root:
            terminal = self.receipt(root, "a" * 32)
            self.receipt(root, "b" * 32, updated=1)
            unknown = self.receipt(root, "c" * 32, updated=1)
            lifecycle.bind(root, terminal["job_id"], "done-session")
            lifecycle.bind(root, "b" * 32, "active-session")
            lifecycle.terminal(root, "done-session", "Stop")
            with patch.object(lifecycle, "control", return_value={"ok": True}) as control:
                self.assertEqual(
                    lifecycle.sweep({"state_dir": root}),
                    [{"job_id": terminal["job_id"], "status": "finished"}],
                )
                self.assertEqual(control.call_count, 1)
                self.assertEqual(control.call_args.args[2]["session_id"], "done-session")
            self.assertEqual(
                json.loads((Path(root) / (unknown["job_id"] + ".json")).read_text()), unknown
            )
            with self.assertRaisesRegex(ValueError, "terminal"):
                lifecycle.terminal(root, "active-session", "idle")

    def test_finished_owner_rows_retire_without_touching_receipts(self):
        with tempfile.TemporaryDirectory() as root:
            row = self.receipt(root, status="finished")
            lifecycle.bind(root, row["job_id"], "done")
            lifecycle.terminal(root, "done", "Stop")
            self.assertEqual(lifecycle.sweep({"state_dir": root})[0]["status"], "already_finished")
            owner = lifecycle.owner_path(root, row["job_id"])
            aged = json.loads(owner.read_text())
            aged["terminal_at"] -= lifecycle.OWNER_RETENTION + 1
            lifecycle.atomic_json(owner, aged)
            self.assertEqual(
                lifecycle.sweep({"state_dir": root})[0]["status"], "owner_record_retired"
            )
            self.assertFalse(owner.exists())
            self.assertEqual(json.loads((Path(root) / (row["job_id"] + ".json")).read_text()), row)

    def test_failed_cleanup_preserves_receipt_instead_of_claiming_success(self):
        with tempfile.TemporaryDirectory() as root:
            row = self.receipt(root, ownership_pending=True)
            lifecycle.bind(root, row["job_id"], "done")
            lifecycle.terminal(root, "done", "SessionEnd")
            with patch.object(
                lifecycle, "control", side_effect=RuntimeError("live_cleanup_refused")
            ):
                report = lifecycle.sweep({"state_dir": root})
            self.assertEqual(report[0]["status"], "preserved_uncertain")
            self.assertEqual(json.loads((Path(root) / (row["job_id"] + ".json")).read_text()), row)

    def test_proved_preallocation_lock_failure_opens_nothing_and_keeps_failed_receipt(self):
        with tempfile.TemporaryDirectory() as root:
            row = self.receipt(
                root,
                status="failed",
                generation=None,
                metadata=None,
                ownership_pending=False,
                allocation_failure={
                    "stage": "bootstrap_lock",
                    "class": "bootstrap_busy_retry_not_replay",
                },
            )
            lifecycle.bind(root, row["job_id"], "done")
            lifecycle.terminal(root, "done", "Stop")
            with patch.object(lifecycle, "control") as control:
                report = lifecycle.sweep({"state_dir": root})
            control.assert_not_called()
            self.assertEqual(
                report,
                [
                    {
                        "job_id": row["job_id"],
                        "status": "allocation_not_started",
                        "original_status": "failed",
                    }
                ],
            )
            self.assertEqual(json.loads((Path(root) / (row["job_id"] + ".json")).read_text()), row)

    def null_id_failure(self, root, job_id="f" * 32, **fields):
        return self.receipt(
            root,
            job_id,
            status="failed",
            metadata=None,
            allocation_failure={
                "stage": "connector_identity",
                "class": "owned_operation_failed:not_fresh_connector",
            },
            connection_diagnostics={"first_failure": {"stage": "allocation", "at": 1000.0}},
            timings=[{"tool": "finish", "stages": [["failed:x", 5000.0]]}],
            **fields,
        )

    def test_null_id_failure_with_census_stops_blocking_but_stays_failed(self):
        with tempfile.TemporaryDirectory() as root:
            row = self.null_id_failure(root)
            lifecycle.bind(root, row["job_id"], "done")
            lifecycle.terminal(root, "done", "Stop")
            with patch.object(
                lifecycle, "control", side_effect=RuntimeError("live_cleanup_refused")
            ) as control:
                self.assertEqual(
                    lifecycle.sweep({"state_dir": root})[0]["status"], "preserved_uncertain"
                )
                # A finish refusal after the allocation must not count as allocation time.
                lifecycle.record_census(root, row["job_id"], 2000.0, 1, 1, "handoff note")
                report = lifecycle.sweep({"state_dir": root})
                self.assertEqual(control.call_count, 1)
            self.assertEqual(
                report,
                [
                    {
                        "job_id": row["job_id"],
                        "status": lifecycle.NO_ARTIFACTS,
                        "census_at": 2000.0,
                    }
                ],
            )
            self.assertEqual(json.loads((Path(root) / (row["job_id"] + ".json")).read_text()), row)

    def test_census_never_excuses_receipts_with_ids_or_older_census(self):
        with tempfile.TemporaryDirectory() as root:
            cases = {
                "1" * 32: {"metadata": {"windowId": 5, "tabIds": [6]}},
                "2" * 32: {"initial_connector": {"connectorId": 6, "windowId": 5}},
                "8" * 32: {"allocation_birth": "a" * 32},
                "3" * 32: {"ownership_pending": True},
                "4" * 32: {"relay_mode": True, "relay_pid": 99},
                "5" * 32: {"status": "ready"},
            }
            for job_id, fields in cases.items():
                row = self.null_id_failure(root, job_id)
                row.update(fields)
                lifecycle.atomic_json(Path(root) / (job_id + ".json"), row)
                with self.assertRaisesRegex(ValueError, "ownership_ids"):
                    lifecycle.record_census(root, job_id, 2000.0, 1, 1, "note")
                # A note written by hand still does not unblock it.
                lifecycle.atomic_json(
                    lifecycle.census_path(root, job_id),
                    {"job_id": job_id, "census_at": 2000.0, "orphans": 0},
                )
                lifecycle.bind(root, job_id, "done")
            old = self.null_id_failure(root, "6" * 32)
            with self.assertRaisesRegex(ValueError, "predates"):
                lifecycle.record_census(root, old["job_id"], 999.0, 1, 1, "note")
            lifecycle.atomic_json(
                lifecycle.census_path(root, old["job_id"]),
                {"job_id": old["job_id"], "census_at": 999.0, "orphans": 0},
            )
            lifecycle.bind(root, old["job_id"], "done")
            active = self.null_id_failure(root, "7" * 32)
            lifecycle.record_census(root, active["job_id"], 2000.0, 1, 1, "note")
            lifecycle.bind(root, active["job_id"], "still-running")
            lifecycle.terminal(root, "done", "Stop")
            with patch.object(lifecycle, "control", side_effect=RuntimeError("refused")):
                report = lifecycle.sweep({"state_dir": root})
            self.assertEqual(len(report), 7)
            self.assertEqual({x["status"] for x in report}, {"preserved_uncertain"})

    def test_stop_reports_census_failures_as_failed_not_clean(self):
        (Path(self.sessions.name) / "s9").touch()
        report = [
            {"job_id": "f" * 32, "status": "failed_no_artifacts_by_census", "census_at": 2.0},
            {"job_id": "a" * 32, "status": "already_finished"},
        ]
        output = hook.handle({"session_id": "s9", "hook_event_name": "Stop"}, lambda _: report)
        self.assertNotIn("decision", output)
        self.assertIn("f" * 32 + " failed, no artifacts by census", output["systemMessage"])
        self.assertIn("remain failed", output["systemMessage"])
        (Path(self.sessions.name) / "s9").touch()
        self.assertEqual(
            hook.handle({"session_id": "s9", "hook_event_name": "Stop"}, lambda _: [report[1]]), {}
        )
        (Path(self.sessions.name) / "s9").touch()
        report.append({"job_id": "b" * 32, "status": "failed_no_artifacts_by_generation"})
        mixed = hook.handle({"session_id": "s9", "hook_event_name": "Stop"}, lambda _: report)
        self.assertIn("no artifacts by census", mixed["systemMessage"])
        self.assertIn("old browser generation gone", mixed["systemMessage"])
        self.assertIn("No browser close issued", mixed["systemMessage"])

    def test_dead_generation_is_recorded_without_closing_or_rewriting_receipt(self):
        with tempfile.TemporaryDirectory() as root:
            old = {"pid": 8222, "started": "old process"}
            current = {"pid": 49559, "started": "new process"}
            row = self.receipt(
                root,
                status="failed",
                generation=old,
                ownership_pending=True,
                metadata={"windowId": 5, "tabIds": [6]},
            )
            lifecycle.bind(root, row["job_id"], "done")
            lifecycle.terminal(root, "done", "Stop")
            with patch.object(browser_jobs, "chrome_generation", return_value=current):
                note = lifecycle.record_generation(root, row["job_id"], "test evidence")
                with patch.object(lifecycle, "control") as control:
                    report = lifecycle.sweep({"state_dir": root})
                control.assert_not_called()
            self.assertEqual(report[0]["status"], "failed_no_artifacts_by_generation")
            self.assertFalse(note["browser_close_issued"])
            self.assertEqual(note["previous_generation"], old)
            self.assertEqual(note["observed_generation"], current)
            self.assertEqual(json.loads((Path(root) / (row["job_id"] + ".json")).read_text()), row)
            # A stale note never overrides a different live generation.
            for observed in (old, {"pid": 60000, "started": "third process"}):
                with patch.object(browser_jobs, "chrome_generation", return_value=observed):
                    with patch.object(lifecycle, "control") as control:
                        self.assertEqual(
                            lifecycle.sweep({"state_dir": root})[0]["status"], "preserved_uncertain"
                        )
                    control.assert_not_called()
            for contents in ("invalid json", "[]", "{}"):
                lifecycle.generation_path(root, row["job_id"]).write_text(contents)
                with patch.object(lifecycle, "control") as control:
                    self.assertEqual(
                        lifecycle.sweep({"state_dir": root})[0]["status"], "preserved_uncertain"
                    )
                control.assert_not_called()
            lifecycle.atomic_json(lifecycle.generation_path(root, row["job_id"]), note)
            with patch.object(
                browser_jobs, "chrome_generation", side_effect=RuntimeError("ambiguous")
            ):
                with patch.object(lifecycle, "control") as control:
                    self.assertEqual(
                        lifecycle.sweep({"state_dir": root})[0]["status"], "preserved_uncertain"
                    )
                control.assert_not_called()
            self.assertEqual(json.loads((Path(root) / (row["job_id"] + ".json")).read_text()), row)
            self.assertEqual(
                json.loads(lifecycle.generation_path(root, row["job_id"]).read_text()), note
            )

    def test_generation_reconciliation_refuses_live_active_missing_and_relay(self):
        with tempfile.TemporaryDirectory() as root:
            old = {"pid": 8222, "started": "old process"}
            current = {"pid": 49559, "started": "new process"}
            for i, fields in enumerate(
                (
                    {},
                    {"status": "ready"},
                    {"generation": None},
                    {"relay_mode": True},
                    {"generation": {"pid": "8222", "started": "old"}},
                )
            ):
                row = self.receipt(root, str(i) * 32, status="failed", generation=old)
                row.update(fields)
                lifecycle.atomic_json(Path(root) / (row["job_id"] + ".json"), row)
                lifecycle.bind(root, row["job_id"], "done")
            lifecycle.terminal(root, "done", "Stop")
            with patch.object(browser_jobs, "chrome_generation", return_value=old):
                with self.assertRaises(ValueError):
                    lifecycle.record_generation(root, "0" * 32, "note")
            with patch.object(browser_jobs, "chrome_generation", return_value=current):
                for i in range(1, 5):
                    with self.assertRaises(ValueError):
                        lifecycle.record_generation(root, str(i) * 32, "note")
                active = self.receipt(root, "a" * 32, status="failed", generation=old)
                lifecycle.bind(root, active["job_id"], "active")
                with self.assertRaises(ValueError):
                    lifecycle.record_generation(root, active["job_id"], "note")
                with self.assertRaises(ValueError):
                    lifecycle.record_generation(root, "0" * 32, "")

    def test_live_private_channel_checks_terminal_session_and_serializes_finish(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as root:
            guard = Path(root) / "policy.py"
            guard.write_text("def decide(payload): return None\n")
            route = browser_jobs.Route({"state_dir": root, "headless_hook": str(guard)})
            route.open_control()
            row = self.receipt(root, control_socket=route.control_socket)
            route.jobs[row["job_id"]] = {**row, "lock": threading.RLock()}
            lifecycle.bind(root, row["job_id"], "native-session")
            calls = []
            route.finish = lambda job: calls.append(job["job_id"])
            try:
                with self.assertRaises(RuntimeError):
                    lifecycle.control(
                        root,
                        row,
                        {
                            "action": "finish",
                            "job_id": row["job_id"],
                            "session_id": "native-session",
                        },
                    )
                lifecycle.terminal(root, "native-session", "Stop")
                with self.assertRaises(RuntimeError):
                    lifecycle.control(
                        root,
                        row,
                        {"action": "finish", "job_id": row["job_id"], "session_id": "peer-session"},
                    )
                self.assertEqual(calls, [])
                lifecycle.control(
                    root,
                    row,
                    {"action": "finish", "job_id": row["job_id"], "session_id": "native-session"},
                )
                self.assertEqual(calls, [row["job_id"]])
            finally:
                route.close_control()

    def test_whole_window_close_keeps_foreign_tab_and_rechecks_before_timer(self):
        source = (SCRIPTS / "owned_pages.js").read_text()
        fixture = r'''
const assert=require('node:assert/strict');
let tabs=[{id:1,windowId:5,groupId:7}];let timers=[];let removed=[];let closedTabs=[];
global.setTimeout=(fn)=>timers.push(fn);
global.chrome={tabs:{getCurrent:async()=>tabs[0],query:async()=>tabs,remove:async id=>closedTabs.push(id)},
 tabGroups:{get:async()=>({title:'fixture'})},windows:{remove:async id=>removed.push(id)}};
const connector={context:()=>({pages:()=>[connector]}),evaluate:async(fn,arg)=>fn(arg)};
(async()=>{
 const s=await newOwnedState(connector);
 tabs.push({id:999,windowId:5,groupId:-1});
 assert.equal((await s.closeWindow()).shared,true);await timers.pop()();
 assert.deepEqual(removed,[]);assert.deepEqual(closedTabs,[1]);closedTabs=[];
 tabs.pop();await s.closeWindow();
 tabs.push({id:999,windowId:5,groupId:-1});await timers.pop()();
 assert.deepEqual(removed,[]);assert.deepEqual(closedTabs,[1]);
 tabs.pop();await s.closeWindow();await timers.pop()();
 assert.deepEqual(removed,[5]);
})().catch(e=>{console.error(e);process.exitCode=1;});
'''
        result = subprocess.run(
            ["node", "-e", source + fixture], capture_output=True, text=True, timeout=10
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_connector_born_in_occupied_window_moves_to_its_own(self):
        source = (SCRIPTS / "owned_pages.js").read_text()
        fixture = r'''
const assert=require('node:assert/strict');
let tabs=[{id:1,windowId:5,groupId:7},{id:50,windowId:5,groupId:9}];const moves=[];
global.chrome={tabs:{getCurrent:async()=>tabs[0],query:async q=>tabs.filter(t=>
  (q.windowId===undefined||t.windowId===q.windowId)&&(q.groupId===undefined||t.groupId===q.groupId)),
  remove:async id=>{assert.equal(id,60);tabs=tabs.filter(t=>t.id!==id);}},
 tabGroups:{get:async()=>({title:'fixture',color:'blue'}),move:async(id,{windowId})=>{
   moves.push([id,windowId]);tabs.filter(t=>t.groupId===id).forEach(t=>t.windowId=windowId);}},
 windows:{create:async()=>{
   const seed={id:60,windowId:6,groupId:-1,url:'about:blank'};tabs.push(seed);return {id:6,tabs:[seed]};}}};
const connector={context:()=>({pages:()=>[connector]}),evaluate:async(fn,arg)=>fn(arg)};
(async()=>{
 const s=await newOwnedState(connector);
 assert.equal(s.initial.windowId,6);assert.equal(s.initial.groupId,7);
 assert.deepEqual(moves,[[7,6]]);
 assert.equal(tabs.some(t=>t.id===60),false);
 assert.equal(tabs[1].windowId,5);
})().catch(e=>{console.error(e);process.exitCode=1;});
'''
        result = subprocess.run(
            ["node", "-e", source + fixture], capture_output=True, text=True, timeout=10
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_stop_leaves_a_receipt_for_the_cleanup_line(self):
        session = "wrap-session"
        self.assertEqual(hook.cleanup_line(session), "browser windows closed: none opened")
        (Path(self.sessions.name) / session).touch()
        self.assertIn("NOT done", hook.cleanup_line(session))
        report = [
            {"job_id": "a" * 32, "status": "finished"},
            {"job_id": "b" * 32, "status": "preserved_uncertain"},
        ]
        hook.handle({"session_id": session, "hook_event_name": "Stop"}, lambda _: report)
        self.assertFalse((Path(self.sessions.name) / session).exists())
        line = hook.cleanup_line(session)
        self.assertTrue(line.startswith("browser windows closed: 1"), line)
        self.assertIn("b" * 32 + " preserved_uncertain", line)

    def test_failed_finish_keeps_marker_and_writes_no_receipt(self):
        session = "broken-session"
        (Path(self.sessions.name) / session).touch()

        def fail(_):
            raise RuntimeError("browser_cleanup_incomplete")

        with self.assertRaises(RuntimeError):
            hook.handle({"session_id": session, "hook_event_name": "Stop"}, fail)
        self.assertTrue((Path(self.sessions.name) / session).exists())
        self.assertFalse((Path(self.receipts.name) / (session + ".json")).exists())
        self.assertIn("NOT done", hook.cleanup_line(session))

    def unowned_fixture(self, root):
        meta = {"windowId": 5, "groupId": 7, "tabIds": [6]}
        jobs = {
            "1" * 32: ("ended", {"metadata": meta}),
            "2" * 32: ("running", {"metadata": {**meta, "windowId": 8}}),
            "3" * 32: ("failed-ended", {"metadata": meta, "status": "failed"}),
            "4" * 32: ("pending-ended", {"metadata": meta, "ownership_pending": True}),
            "5" * 32: ("nometa-ended", {"metadata": None}),
        }
        for job_id, (session, fields) in jobs.items():
            self.receipt(root, job_id, **fields)
            lifecycle.bind(root, job_id, session)
        self.receipt(root, "6" * 32, metadata=meta)
        for session in ("ended", "failed-ended", "pending-ended", "nometa-ended"):
            lifecycle.terminal(root, session, "Stop")
        (Path(self.sessions.name) / "running").touch()

    def test_unowned_sweep_closes_only_ended_owners_and_logs_every_hold(self):
        with tempfile.TemporaryDirectory() as root:
            self.unowned_fixture(root)
            with (
                patch.object(
                    lifecycle, "window_tabs", return_value=[{"windowId": 5, "groupId": 7}]
                ),
                patch.object(lifecycle, "control", return_value={"ok": True}) as control,
            ):
                report = lifecycle.sweep_unowned({"state_dir": root})
            self.assertEqual(control.call_count, 1)
            self.assertEqual(control.call_args.args[2]["job_id"], "1" * 32)
            by_job = {x["job"]: (x["action"], x["reason"]) for x in report}
            self.assertEqual(by_job["1" * 32], ("closed", "finished"))
            self.assertEqual(by_job["2" * 32], ("held", "owner_job_running"))
            self.assertEqual(by_job["3" * 32], ("held", "failed_receipt"))
            self.assertEqual(by_job["4" * 32], ("held", "ownership_pending"))
            self.assertEqual(by_job["5" * 32], ("held", "missing_metadata"))
            self.assertEqual(by_job["6" * 32], ("held", "no_ownership_receipt"))
            logged = [
                json.loads(x) for x in (Path(root) / lifecycle.SWEEP_LOG).read_text().splitlines()
            ]
            self.assertEqual(len(logged), len(report))
            for row in logged:
                self.assertTrue({"at", "action", "reason", "job", "session", "window"} <= set(row))
            self.assertEqual(
                logged[0]["session"] is None or isinstance(logged[0]["session"], str), True
            )

    def test_unowned_sweep_never_closes_grok_foreign_group_or_unreadable_window(self):
        tabs = (
            [{"windowId": 5, "groupId": 7, "url": "https://grok.com/c/1"}],
            [{"windowId": 5, "groupId": 7, "url": "https://accounts.x.ai/"}],
            [{"windowId": 5, "groupId": 99, "url": "about:blank"}],
            RuntimeError("census"),
        )
        reasons = []
        for census in tabs:
            with tempfile.TemporaryDirectory() as root:
                self.receipt(root, "1" * 32, metadata={"windowId": 5, "groupId": 7})
                lifecycle.bind(root, "1" * 32, "ended")
                lifecycle.terminal(root, "ended", "Stop")
                side = (
                    {"side_effect": census}
                    if isinstance(census, Exception)
                    else {"return_value": census}
                )
                with (
                    patch.object(lifecycle, "window_tabs", **side),
                    patch.object(lifecycle, "control") as control,
                ):
                    report = lifecycle.sweep_unowned({"state_dir": root})
                control.assert_not_called()
                reasons.append(report[0]["reason"])
        self.assertEqual(
            reasons,
            [
                "protected_signed_in_session",
                "protected_signed_in_session",
                "group_mismatch",
                "window_census_unavailable",
            ],
        )

    def test_unowned_sweep_logs_each_hold_once_until_it_changes(self):
        with tempfile.TemporaryDirectory() as root:
            self.unowned_fixture(root)
            log = Path(root) / lifecycle.SWEEP_LOG
            with (
                patch.object(
                    lifecycle, "window_tabs", return_value=[{"windowId": 5, "groupId": 7}]
                ),
                patch.object(lifecycle, "control", return_value={"ok": True}),
            ):
                lifecycle.sweep_unowned({"state_dir": root})
                first = len(log.read_text().splitlines())
                again = lifecycle.sweep_unowned({"state_dir": root})
                # The mocked close never finishes job 1, so only its close repeats.
                repeated = [json.loads(x) for x in log.read_text().splitlines()[first:]]
                self.assertEqual([x["action"] for x in repeated], ["closed"])
                first = len(log.read_text().splitlines())
                held = [x for x in again if x["action"] == "held"]
                self.assertTrue(held)
                self.assertTrue(all(x["repeated"] for x in held))
                (Path(self.sessions.name) / "running").unlink()
                changed = lifecycle.sweep_unowned({"state_dir": root})
            new_rows = [json.loads(x) for x in log.read_text().splitlines()[first:]]
            self.assertEqual(
                [(x["job"], x["reason"]) for x in new_rows if x["action"] == "held"],
                [("2" * 32, "owner_active_without_live_session")],
            )
            self.assertEqual(
                [x["job"] for x in changed if not x.get("repeated") and x["action"] == "held"],
                ["2" * 32],
            )

    def test_unowned_sweep_survives_a_refused_native_pass(self):
        aqua = load("aqua_cleanup")
        native = load("native_tab_ownership")
        with tempfile.TemporaryDirectory() as root:
            self.unowned_fixture(root)
            with (
                patch.object(
                    native,
                    "finish",
                    side_effect=[aqua.AquaRefusal("aqua_helper_refused"), []],
                ),
                patch.object(
                    lifecycle, "window_tabs", return_value=[{"windowId": 5, "groupId": 7}]
                ),
                patch.object(lifecycle, "control", return_value={"ok": True}) as control,
            ):
                report = lifecycle.sweep_unowned({"state_dir": root})
            self.assertEqual(control.call_args.args[2]["job_id"], "1" * 32)
            self.assertIn(
                ("deferred", "native_finish_unavailable", "aqua_helper_refused"),
                [(x["action"], x["reason"], x.get("detail")) for x in report],
            )

    def test_unowned_sweep_holds_a_session_whose_finish_is_refused(self):
        aqua = load("aqua_cleanup")
        native = load("native_tab_ownership")
        with tempfile.TemporaryDirectory() as root:
            self.unowned_fixture(root)
            with (
                patch.object(native, "finish", side_effect=aqua.AquaRefusal("aqua_helper_refused")),
                patch.object(
                    lifecycle, "window_tabs", return_value=[{"windowId": 5, "groupId": 7}]
                ),
                patch.object(lifecycle, "control") as control,
            ):
                report = lifecycle.sweep_unowned({"state_dir": root})
            control.assert_not_called()
            by_job = {x.get("job"): x["reason"] for x in report}
            self.assertEqual(by_job["1" * 32], "session_finish_unavailable")
            self.assertEqual(by_job["2" * 32], "owner_job_running")

    def test_trim_log_keeps_closures_and_bounds_an_open_appender(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "sweep.log"
            hold = json.dumps({"action": "held", "reason": "x", "job": "y" * 200}) + "\n"
            closed = json.dumps({"action": "closed", "reason": "finished", "job": "z"}) + "\n"
            path.write_text(hold * 50 + closed + hold * 50)
            appender = open(path, "a")
            self.addCleanup(appender.close)
            self.assertTrue(lifecycle.trim_log(path, limit=4096, keep=lifecycle.lasting_decision))
            appender.write("after\n")
            appender.flush()
            self.assertEqual(path.read_text(), closed + "after\n")
            self.assertFalse(lifecycle.trim_log(path, limit=4096))

    def test_unowned_sweep_logs_a_run_that_found_nothing(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(lifecycle.sweep_unowned({"state_dir": root}), [])
            row = json.loads((Path(root) / lifecycle.SWEEP_LOG).read_text())
            self.assertEqual(row["reason"], "nothing_to_close")

    def test_browser_host_sweep_and_observer_install_without_opening_a_window(self):
        with tempfile.TemporaryDirectory() as root:
            home = Path(root)
            runtime = home / "runtime"
            (runtime / "scripts").mkdir(parents=True)
            (runtime / "observer").mkdir()
            (runtime / "observer/manifest.json").write_bytes(
                (SCRIPTS.parent / "observer/manifest.json").read_bytes()
            )
            import hashlib

            assets = [
                "scripts/native_tab_ownership.py",
                "scripts/native_tab_host.py",
                "scripts/chrome_profile_state.py",
                "observer/manifest.json",
                "observer/background.js",
                "observer/proof.html",
                "observer/proof.js",
                "observer/refresh.html",
                "observer/refresh.js",
            ]
            manifest = []
            for name in assets:
                source = SCRIPTS.parent / name
                (runtime / name).write_bytes(source.read_bytes())
                manifest.append(hashlib.sha256(source.read_bytes()).hexdigest() + "  ./" + name)
            (runtime / "checksums.sha256").write_text("\n".join(manifest))
            route = home / "route.json"
            route.write_text(json.dumps({"state_dir": str(home / "state")}))
            with patch.object(installer, "verified_runtime", side_effect=lambda r: Path(r)):
                installer.install(runtime, sys.executable, home, route_config=route)
            plist = home / "Library/LaunchAgents/com.expertpartners.browser-window-sweep.plist"
            agent = installer.plistlib.loads(plist.read_bytes())
            self.assertEqual(agent["StartInterval"], 60)
            self.assertNotIn("StartCalendarInterval", agent)
            self.assertEqual(agent["ProgramArguments"][-1], "--sweep-unowned")
            manifest = (
                home
                / "Library/Application Support/Google/Chrome/NativeMessagingHosts/com.expertpartners.browser_tab_observer.json"
            )
            self.assertEqual(
                json.loads(manifest.read_text())["name"], "com.expertpartners.browser_tab_observer"
            )

    def test_user_hooks_survive_pins_preserve_existing_hooks_and_are_idempotent(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "hooks.json"
            lifecycle.atomic_json(
                path, {"Stop": [{"hooks": [{"type": "command", "command": "existing"}]}]}
            )
            command = "/Users/ember/.local/bin/ep-browser-window-cleanup"
            installer.merge_hooks(path, command, "factory")
            installer.merge_hooks(path, command, "factory")
            doc = json.loads(path.read_text())
            self.assertEqual(len(doc["Stop"]), 2)
            self.assertEqual(doc["Stop"][0]["hooks"][0]["command"], "existing")
            self.assertEqual(doc["Stop"][1]["hooks"][0]["command"], command)
            codex = Path(root) / "codex.json"
            installer.merge_hooks(codex, command, "codex")
            self.assertEqual(
                json.loads(codex.read_text())["hooks"]["SessionEnd"][0]["hooks"][0]["timeout"], 3
            )


class StaleFacadeTests(unittest.TestCase):
    def fixture(self, directory, entry_runtime, receipts):
        root = Path(directory)
        self.route = root / "route.json"
        self.route.write_text(json.dumps({"state_dir": directory}))
        entry = root / "entry.sh"
        entry.write_text(
            "#!/bin/sh\nexec python3 /m/browser-jobs-runtime-"
            + entry_runtime
            + "/browser-automation/scripts/browser_jobs.py --config "
            + str(self.route)
            + "\n"
        )
        for name, row in receipts.items():
            (root / (name + ".json")).write_text(json.dumps(row))
        return {"state_dir": directory, "current_entry_scripts": [str(entry)]}

    def runner(self, processes, sockets):
        def run(arguments, **kwargs):
            if arguments[0].endswith("ps"):
                text = "".join(
                    " %d 1 python3 /m/browser-jobs-runtime-%s/browser-automation/scripts/"
                    "browser_jobs.py --config %s\n" % (pid, runtime, route or self.route)
                    for pid, runtime, route in processes
                )
            else:
                text = "".join(
                    "python 1 u unix 0 0 0 /c/%s\n" % name for name in sockets[int(arguments[-1])]
                )
            return subprocess.CompletedProcess(arguments, 0, text, "")

        return run

    def test_idle_old_runtime_is_retired_and_current_active_and_foreign_survive(self):
        now = 1_000_000.0
        with tempfile.TemporaryDirectory() as directory:
            config = self.fixture(
                directory,
                "new",
                {
                    "a" * 32: {
                        "status": "ready",
                        "control_socket": "control-" + "1" * 16 + ".sock",
                        "updated": now - 60,
                    },
                    "b" * 32: {
                        "status": "failed",
                        "control_socket": "control-" + "2" * 16 + ".sock",
                        "updated": now - 99999,
                    },
                },
            )
            sockets = {
                11: {"control-" + "1" * 16 + ".sock"},
                12: {"control-" + "2" * 16 + ".sock"},
                13: set(),
                14: set(),
            }
            runner = self.runner(
                [
                    (11, "old", None),
                    (12, "old", None),
                    (13, "new", None),
                    (14, "old", "/other/route.json"),
                ],
                sockets,
            )
            with patch.object(lifecycle.os, "kill") as kill:
                report = lifecycle.reap_stale_facades(config, runner, now)
            kill.assert_called_once_with(12, lifecycle.signal.SIGTERM)
            self.assertEqual(
                sorted((r["action"], r["pid"]) for r in report), [("closed", 12), ("held", 11)]
            )

    def test_unprovable_current_runtime_reaps_nothing(self):
        with tempfile.TemporaryDirectory() as directory:
            config = {"state_dir": directory, "current_entry_scripts": [directory + "/missing.sh"]}
            runner = self.runner([(5, "old", "/x/route.json")], {5: set()})
            with patch.object(lifecycle.os, "kill") as kill:
                self.assertEqual(lifecycle.reap_stale_facades(config, runner), [])
                self.assertEqual(lifecycle.reap_stale_facades({"state_dir": directory}, runner), [])
            kill.assert_not_called()


class OrphanIsolationTabTests(unittest.TestCase):
    def test_only_journaled_old_idle_births_are_closed(self):
        now = 1_000_000.0
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "births").mkdir()
            token = "c" * 32
            job = "d" * 32
            birth = {"token": token, "job_id": job, "windowId": 7, "seedId": 70}
            (root / "births" / (token + ".json")).write_text(json.dumps(birth))
            os.utime(root / "births" / (token + ".json"), (now - 900, now - 900))
            (root / (job + ".json")).write_text(json.dumps({"status": "failed"}))
            listing = (
                "7|70|about:blank\n7|71|about:blank#ep-isolation-" + token + "\n7|73|about:blank\n"
                "7|72|https://claude.ai/project/x\n8|80|about:blank\n"
            )
            calls = []

            def run(arguments, **kwargs):
                calls.append(arguments[-1])
                return subprocess.CompletedProcess(arguments, 0, listing, "")

            report = lifecycle.reap_orphan_isolation_tabs({"state_dir": directory}, run, now)
            closes = [c for c in calls if "close" in c]
            self.assertEqual(sorted(r["tab"] for r in report), [70, 71, 73])
            self.assertEqual(len(closes), 3)
            self.assertFalse(any("tab id 72" in c or "tab id 80" in c for c in closes))

    def test_young_or_active_births_are_kept(self):
        now = 1_000_000.0
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "births").mkdir()
            for token, age, status in (("a" * 32, 10, "failed"), ("b" * 32, 900, "ready")):
                job = token[::-1]
                (root / "births" / (token + ".json")).write_text(
                    json.dumps({"token": token, "job_id": job, "windowId": 7, "seedId": 70})
                )
                os.utime(root / "births" / (token + ".json"), (now - age, now - age))
                (root / (job + ".json")).write_text(json.dumps({"status": status}))

            def run(arguments, **kwargs):
                raise AssertionError("no census when nothing is eligible")

            self.assertEqual(
                lifecycle.reap_orphan_isolation_tabs({"state_dir": directory}, run, now), []
            )


class CensusLimitTests(unittest.TestCase):
    def test_one_census_serves_every_job_in_a_sweep(self):
        with tempfile.TemporaryDirectory() as directory:
            config = {"state_dir": directory}
            tabs = [{"windowId": 1, "groupId": 9, "url": "https://example.com"}]
            cache = {}
            with patch.object(lifecycle, "window_tabs", return_value=tabs) as census:
                for window in (1, 2, 3):
                    lifecycle.window_hold(config, {"windowId": window, "groupId": 9}, (), cache)
            census.assert_called_once_with(config, None)

    def test_failed_census_backs_off_for_later_sweeps(self):
        with tempfile.TemporaryDirectory() as directory:
            config = {"state_dir": directory}
            with patch.object(lifecycle, "window_tabs", side_effect=RuntimeError("down")) as census:
                with self.assertRaises(RuntimeError):
                    lifecycle.window_hold(config, {"windowId": 1}, (), {})
                with self.assertRaises(RuntimeError):
                    lifecycle.window_hold(config, {"windowId": 2}, (), {})
            census.assert_called_once()
            self.assertGreater(
                json.loads((Path(directory) / "census-backoff.json").read_text())["until"],
                __import__("time").time(),
            )


if __name__ == "__main__":
    unittest.main()
