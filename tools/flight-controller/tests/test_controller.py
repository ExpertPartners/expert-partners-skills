#!/usr/bin/env python3
"""Controlled fixtures for the flight controller's decisions, dedup and durability."""

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import pwd
import subprocess
import sys
import tempfile
import unittest
import urllib.error

SPEC = importlib.util.spec_from_file_location(
    "controller", Path(__file__).parents[1] / "controller.py"
)
controller = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(controller)

SID = "07242268-2d4d-490c-8e4f-21ea2bc81597"
CHILD = "aa3b50e0-1743-4938-8b3d-be3ed4bb10ec"
MINUTE = 60_000
NOW = 1_700_000_000_000


def session(status="idle", updated=NOW, count=100, attention=None, title="Cal Week Builder"):
    return {
        "sessionId": SID,
        "title": title,
        "status": status,
        "updatedAt": updated,
        "messageCount": count,
        "attention": attention,
    }


def child(status="running", attention=None, updated=NOW, child_id=CHILD):
    return {
        "sessionId": child_id,
        "title": "worker",
        "status": status,
        "attention": attention,
        "updatedAt": updated,
    }


def says(text, role="assistant"):
    return [{"id": "m1", "role": role, "content": text, "createdAt": str(NOW)}]


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def read(self):
        return json.dumps(self.payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeApi:
    def __init__(self, *, parent=None, kids=(), messages=(), fail=None, post=None):
        self.parent = parent or session()
        self.kids = list(kids)
        self.msgs = list(messages)
        self.fail = fail
        self.posts = []
        self.post_error = post

    def session(self, session_id):
        if self.fail:
            raise controller.ApiError(self.fail, 503)
        return self.parent

    def children(self, session_id):
        if self.fail:
            raise controller.ApiError(self.fail, 503)
        return self.kids

    def messages(self, session_id, limit):
        if self.fail:
            raise controller.ApiError(self.fail, 503)
        return self.msgs

    def post_message(self, session_id, text):
        self.posts.append((session_id, text))
        if self.post_error:
            raise self.post_error
        return {"messageId": "msg-" + str(len(self.posts)), "status": "pending"}


class FakeAlerts:
    def __init__(self, fail=False):
        self.sent = []
        self.fail = fail

    def send(self, text):
        if self.fail:
            raise controller.ControllerError("Alert outcome unknown; content withheld.")
        self.sent.append(text)
        return {"handle": "h" + str(len(self.sent)), "status": "QUEUED"}


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.now = NOW
        self.config = controller.with_defaults(
            {
                "sessions": [SID],
                "state_dir": self.dir.name,
                "alerts": {"op": "/bin/false", "item": "x", "vault": "y", "recipient": "+1"},
                "summary_hour": 23,
            }
        )
        self.addCleanup(self.dir.cleanup)

    def clock(self):
        return self.now

    def make(self, api, alerts=None):
        return controller.Controller(self.config, api, alerts or FakeAlerts(), clock=self.clock)


class Recovery(Base):
    def setUp(self):
        super().setUp()
        self.root = Path(self.dir.name)
        self.output = self.root / "delivery"
        self.proof = self.root / "trigger"
        self.source = self.root / "checkpoint"
        self.config_file = self.root / "config"
        self.data = {
            "assignment": "stable",
            "owner": "workstream",
            "incident": "incident-1",
            "outcome": "deliver once",
            "program": "https://example.org/program",
            "sources": ["https://example.org/source"],
            "dependency_owner": "service",
            "trigger": "ready",
        }
        self.source.write_text(json.dumps(self.data))
        self.source.chmod(0o600)
        with subprocess.Popen([sys.executable, "-c", "pass"]) as original:
            original.wait()
        self.binding = {
            "host": platform.node(),
            "account": pwd.getpwuid(os.geteuid()).pw_name,
            "origin_pid": original.pid,
            "checkpoint": str(self.source),
            "checkpoint_sha256": hashlib.sha256(self.source.read_bytes()).hexdigest(),
            "trigger": str(self.proof),
            "event": "service-1",
            "runner": [
                sys.executable,
                "-c",
                """import sys, json, os, hashlib, pathlib
output = pathlib.Path(sys.argv[1])
payload = sys.stdin.read()
if os.environ["EP_RECOVERY_MODE"] == "run":
    with output.open("x") as f:
        f.write(payload)
record = json.loads((output.parent / "trigger").read_text())
record.update(outcome=json.loads(payload)["outcome"], verified=True,
              observed_recovery="service responded", claim=os.environ["EP_RECOVERY_CLAIM"],
              artifact_sha256=hashlib.sha256(output.read_bytes()).hexdigest())
receipt = output.parent / "receipt"
receipt.write_text(json.dumps(record))
receipt.chmod(0o600)
""",
                str(self.output),
            ],
            "delivery": str(self.root / "receipt"),
            "artifact": str(self.output),
        }
        self.config["recovery"] = self.binding

    def ready(self):
        event = dict(
            schema=1,
            assignment="stable",
            owner="workstream",
            event="service-1",
            checkpoint_sha256=self.binding["checkpoint_sha256"],
        )
        self.proof.write_text(json.dumps(event))
        self.proof.chmod(0o600)

    def check_cli(self, expected, code=0):
        self.config_file.write_text(json.dumps(self.config))
        self.config_file.chmod(0o600)
        run = subprocess.run(
            [
                sys.executable,
                controller.__file__,
                "--config",
                str(self.config_file),
                "--recovery-only",
            ],
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(run.returncode, code, run.stderr + run.stdout)
        self.assertEqual(json.loads(run.stdout), {"recovery": expected})

    def test_fresh_process_to_tick_and_reconcile(self):
        self.check_cli("waiting")
        self.proof.write_text("wrong")
        self.check_cli("trigger_mismatch", 1)
        self.assertFalse(self.output.exists())
        self.ready()
        report = self.make(FakeApi()).tick()
        self.assertEqual(report["recovery"], "verified")
        self.assertNotIn("incident-1", json.dumps(report))
        self.check_cli("verified")
        self.assertEqual(json.loads(self.output.read_text()), self.data)
        self.output.unlink()
        self.check_cli("delivery_changed", 1)
        self.assertFalse(self.output.exists())

    def test_binding_hold_and_denial(self):
        self.ready()
        self.binding["origin_pid"] = os.getpid()
        self.check_cli("origin_running")
        self.binding["account"] += "-different"
        self.check_cli("wrong_environment", 1)
        self.binding["account"] = pwd.getpwuid(os.geteuid()).pw_name
        self.binding["trigger"] += "-changed"
        self.check_cli("binding_changed", 1)
        self.source.write_text("{}")
        self.check_cli("invalid_binding", 1)
        self.assertFalse(self.output.exists())

    def test_dry_stop_preexisting_and_failure(self):
        self.ready()
        self.assertEqual(self.make(FakeApi()).tick(dry_run=True)["recovery"], "dry_run")
        stop = self.root / "STOP"
        stop.touch()
        self.check_cli("stopped")
        stop.unlink()
        self.output.write_text("old")
        self.binding["runner"] = [sys.executable, "-c", "raise SystemExit(1)"]
        self.check_cli("preexisting_delivery", 1)
        self.output.unlink()
        self.check_cli("runner_failed", 1)
        for _ in range(3):
            self.check_cli("runner_failed", 1)
        self.check_cli("reconcile_exhausted", 1)

    def test_missing_receipt_reconciles_without_repeating_write(self):
        self.ready()
        self.binding["runner"][2] = self.binding["runner"][2].replace(
            "f.write(payload)", "f.write(payload); sys.exit(0)"
        )
        self.check_cli("delivery_missing", 1)
        self.check_cli("verified")
        ledger = self.make(FakeApi()).state["ledger"]
        entry = next(iter(ledger.values()))
        self.assertEqual((entry["runs"], entry["checks"]), (1, 1))

    def test_mismatch_never_verifies(self):
        self.ready()
        self.binding["runner"][2] = self.binding["runner"][2].replace(
            'observed_recovery="service responded"', 'observed_recovery=""'
        )
        self.check_cli("delivery_mismatch", 1)

    def test_reused_pid_does_not_block(self):
        self.binding.update(origin_pid=os.getpid(), origin_started_at="Thu Jan  1 00:00:01 1970")
        self.ready()
        self.check_cli("verified")

    def test_missing_executable_does_not_claim(self):
        self.ready()
        link = self.root / "python"
        self.binding["runner"][0] = str(link)
        self.check_cli("runner_unavailable", 1)
        entry = next(iter(self.make(FakeApi()).state["ledger"].values()))
        self.assertNotIn("claim", entry)
        link.symlink_to(sys.executable)
        self.check_cli("verified")

    def test_denial_persists(self):
        self.ready()
        self.binding["runner"] = [sys.executable, "-c", "raise SystemExit(77)"]
        self.check_cli("denied", 1)
        self.check_cli("denied", 1)
        self.assertEqual(next(iter(self.make(FakeApi()).state["ledger"].values()))["runs"], 1)

    def test_bounded_safe_retry(self):
        self.ready()
        self.binding["runner"] = [sys.executable, "-c", "raise SystemExit(75)"]
        for _ in range(3):
            self.check_cli("safe_retry", 1)
        self.check_cli("retry_exhausted", 1)


class PromptContinuity(Base):
    def test_running_and_pending_native_prompts_override_status_without_disclosing_content(self):
        api = FakeApi(
            parent=session(
                status="running",
                attention={"kind": "permission", "since": NOW, "text": "PRIVATE"},
                title="PRIVATE",
            ),
            kids=[child("pending", attention={"kind": "ask-user", "since": NOW})],
        )
        alerts = FakeAlerts()
        first = self.make(api, alerts).tick()
        self.assertEqual(first["sessions"][SID]["state"], "blocked_attention")
        self.assertEqual(len(alerts.sent), 2)
        self.assertIn("permission", alerts.sent[0])
        self.assertIn(SID, alerts.sent[0])
        self.assertIn(CHILD, alerts.sent[1])
        self.assertNotIn("PRIVATE", "".join(alerts.sent))
        self.assertNotIn("PRIVATE", json.dumps(first["sessions"][SID]))
        self.make(api, alerts).tick()
        self.assertEqual(len(alerts.sent), 2)
        self.now += MINUTE
        api.kids[0]["attention"] = {"kind": "permission", "since": self.now}
        self.make(api, alerts).tick()
        self.assertEqual(len(alerts.sent), 3)
        self.assertEqual(api.posts, [])

    def test_child_permission_beats_open_parent_tool_and_only_child_reply_counts(self):
        prompt = {"kind": "permission", "since": NOW}
        api = FakeApi(
            parent=session("running"),
            kids=[child("running", attention=prompt)],
            messages=[{"role": "assistant", "content": [{"type": "tool_use", "name": "Read"}]}],
        )
        alerts = FakeAlerts()
        first = self.make(api, alerts).tick()
        self.assertEqual(first["sessions"][SID]["state"], "child_blocked")
        self.assertIn(CHILD, alerts.sent[0])
        api.kids[0]["attention"] = None
        self.now += MINUTE
        api.msgs = [dict(says("Parent replied")[0], createdAt=self.now)]
        replies = []
        api.messages = lambda target, limit: api.msgs if target == SID else replies
        second = self.make(api, alerts).tick()
        self.assertEqual(second["sessions"][SID]["pending_prompt_followup"], [CHILD])
        replies.append(dict(says("Child resumed")[0], createdAt=self.now))
        third = self.make(api, alerts).tick()
        self.assertEqual(third["prompt_progress"], {CHILD: "reply_observed"})
        self.assertNotIn("pending_prompt_followup", third["sessions"][SID])
        self.assertEqual(api.posts, [])

    def test_clear_without_progress_preserves_original_and_escalates_once_across_restarts(self):
        api = FakeApi(parent=session("pending", attention={"kind": "permission", "since": NOW}))
        alerts = FakeAlerts()
        self.make(api, alerts).tick()
        api.parent = session(updated=NOW - 300 * MINUTE)
        self.now += MINUTE
        self.make(api, alerts).tick()
        self.now += (self.config["progress_grace_minutes"] + 1) * MINUTE
        self.make(api, alerts).tick()
        self.make(api, alerts).tick()
        self.assertEqual(len(alerts.sent), 2)
        self.assertIn("no later reply", alerts.sent[-1])
        self.assertEqual(api.posts, [])
        api.msgs = [dict(says("Completed work")[0], createdAt=self.now)]
        api.parent = session(updated=self.now)
        last = self.make(api, alerts).tick()
        self.assertEqual(last["prompt_progress"], {SID: "reply_observed"})
        self.assertEqual(api.posts, [])

    def test_missing_child_is_unverified_and_never_replayed(self):
        api = FakeApi(kids=[child(attention={"kind": "permission", "since": NOW})])
        alerts = FakeAlerts()
        self.make(api, alerts).tick()
        api.kids = []
        self.now += (self.config["progress_grace_minutes"] + 2) * MINUTE
        report = self.make(api, alerts).tick()
        self.assertIn("no longer visible", alerts.sent[-1])
        self.assertIn(CHILD, alerts.sent[-1])
        self.assertIn(CHILD, report["sessions"][SID]["pending_prompt_followup"])
        self.assertEqual(api.posts, [])

    def test_unsent_dry_check_and_later_distinct_prompts(self):
        api = FakeApi(parent=session("running", attention={"kind": "permission", "since": NOW}))
        alerts = FakeAlerts()
        self.make(api, alerts).tick(dry_run=True)
        self.assertEqual(alerts.sent, [])
        self.make(api, alerts).tick()
        self.now += MINUTE
        api.parent["attention"]["since"] = self.now
        self.make(api, alerts).tick()
        self.assertEqual(len(alerts.sent), 2)
        self.assertEqual(api.posts, [])


class Decisions(Base):
    def test_running_session_is_never_touched(self):
        api = FakeApi(parent=session(status="running"))
        report = self.make(api).tick()
        self.assertEqual(report["sessions"][SID]["state"], "running")
        self.assertEqual(api.posts, [])

    def test_idle_orchestrator_waiting_for_working_children_is_healthy(self):
        api = FakeApi(parent=session(updated=NOW - 300 * MINUTE), kids=[child("running")])
        report = self.make(api).tick()
        self.assertEqual(report["sessions"][SID]["state"], "waiting_on_children")
        self.assertEqual(api.posts, [])

    def test_recent_idle_is_not_a_stall(self):
        api = FakeApi(parent=session(updated=NOW - 5 * MINUTE))
        self.assertEqual(self.make(api).tick()["sessions"][SID]["state"], "idle_recent")
        self.assertEqual(api.posts, [])

    def test_stale_idle_with_no_live_children_gets_exactly_one_nudge(self):
        api = FakeApi(parent=session(updated=NOW - 90 * MINUTE), kids=[child("idle")])
        hand = self.make(api)
        first = hand.tick()
        self.assertEqual(first["sessions"][SID]["state"], "stalled")
        self.assertEqual(
            [item["result"] for item in first["actions"] if item.get("action") == "nudge"],
            ["message_accepted"],
        )
        self.assertEqual(len(api.posts), 1)
        self.assertIn(controller.MARKER, api.posts[0][1])
        self.now += 20 * MINUTE
        second = hand.tick()
        self.assertEqual(
            [item["result"] for item in second["actions"] if item.get("action") == "nudge"],
            ["suppressed_duplicate"],
        )
        self.assertEqual(len(api.posts), 1)

    def test_finished_session_is_reported_not_restarted(self):
        api = FakeApi(
            parent=session(updated=NOW - 300 * MINUTE),
            messages=says("Work is complete. Ready to archive."),
        )
        alerts = FakeAlerts()
        report = self.make(api, alerts).tick()
        self.assertEqual(report["sessions"][SID]["state"], "finished")
        self.assertEqual(api.posts, [])
        self.assertTrue(any("finished" in text for text in alerts.sent))

    def test_manual_hold_is_never_restarted(self):
        api = FakeApi(
            parent=session(updated=NOW - 600 * MINUTE),
            messages=says("Parked on manual hold until Allison returns."),
        )
        report = self.make(api).tick()
        self.assertEqual(report["sessions"][SID]["state"], "held")
        self.assertEqual(api.posts, [])

    def test_pending_founder_decision_alerts_without_sending_an_answer(self):
        api = FakeApi(
            parent=session(updated=NOW - 600 * MINUTE),
            messages=says("This is a genuine founder decision for Allison."),
        )
        alerts = FakeAlerts()
        report = self.make(api, alerts).tick()
        self.assertEqual(report["sessions"][SID]["state"], "founder_decision")
        self.assertEqual(api.posts, [])
        self.assertTrue(any("Nothing was answered on your behalf" in t for t in alerts.sent))

    def test_native_ask_user_prompt_is_not_treated_as_answerable(self):
        api = FakeApi(parent=session(attention={"kind": "ask-user", "since": NOW - MINUTE}))
        alerts = FakeAlerts()
        report = self.make(api, alerts).tick()
        self.assertEqual(report["sessions"][SID]["state"], "blocked_attention")
        self.assertEqual(api.posts, [])
        self.assertEqual(len(alerts.sent), 1)

    def test_child_waiting_on_a_prompt_holds_the_orchestrator_still(self):
        api = FakeApi(
            parent=session(updated=NOW - 600 * MINUTE),
            kids=[child("idle", attention={"kind": "permission", "since": NOW})],
        )
        report = self.make(api).tick()
        self.assertEqual(report["sessions"][SID]["state"], "child_blocked")
        self.assertEqual(api.posts, [])

    def test_unknown_status_is_not_assumed_idle(self):
        api = FakeApi(parent=session(status="archived", updated=NOW - 600 * MINUTE))
        self.assertEqual(self.make(api).tick()["sessions"][SID]["state"], "unknown")
        self.assertEqual(api.posts, [])


class Usage(Base):
    def test_provider_reported_reset_is_awaited_then_tried_once(self):
        api = FakeApi(
            parent=session(updated=NOW - 60 * MINUTE),
            messages=says("Request failed: usage limit reached. Resets at 2023-11-14T22:40:00Z"),
        )
        hand = self.make(api)
        waiting = [item for item in hand.tick()["actions"] if item.get("action") == "resume"]
        self.assertEqual(waiting[0]["result"], "waiting_for_reset")
        self.assertEqual(waiting[0]["basis"], "provider_reset")
        self.assertEqual(api.posts, [])
        self.now = controller.parse_reset("Resets at 2023-11-14T22:40:00Z", NOW) + 11 * MINUTE
        api.parent = session(updated=self.now - 60 * MINUTE)
        done = [item for item in hand.tick()["actions"] if item.get("action") == "resume"]
        self.assertEqual(done[0]["result"], "message_accepted")
        self.assertEqual(len(api.posts), 1)

    def test_old_exhaustion_without_a_reset_waits_conservatively(self):
        api = FakeApi(
            parent=session(updated=NOW - 600 * MINUTE),
            messages=says("Error: credit balance exhausted."),
        )
        hand = self.make(api)
        first = [item for item in hand.tick()["actions"] if item.get("action") == "resume"]
        self.assertEqual(first[0]["result"], "waiting_for_reset")
        self.assertEqual(first[0]["basis"], "conservative_wait")
        self.now += 60 * MINUTE
        still = [item for item in hand.tick()["actions"] if item.get("action") == "resume"]
        self.assertEqual(still[0]["result"], "waiting_for_reset")
        self.assertEqual(api.posts, [])
        self.now += self.config["unknown_reset_wait_minutes"] * MINUTE
        after = [item for item in hand.tick()["actions"] if item.get("action") == "resume"]
        self.assertEqual(after[0]["result"], "message_accepted")

    def test_relative_reset_is_read_from_the_provider_text(self):
        self.assertEqual(
            controller.parse_reset("rate limit; try again in 30 minutes", NOW),
            NOW + 30 * MINUTE,
        )
        self.assertIsNone(controller.parse_reset("usage limit reached", NOW))


class Durability(Base):
    def test_api_outage_takes_no_action_and_alerts_after_the_threshold(self):
        api = FakeApi(fail="transport")
        alerts = FakeAlerts()
        hand = self.make(api, alerts)
        for _ in range(self.config["failure_alert_after"]):
            report = hand.tick()
            self.now += 15 * MINUTE
        self.assertEqual(report["sessions"][SID]["state"], "api_unavailable")
        self.assertFalse(report["api"]["ok"])
        self.assertEqual(report["consecutive_failures"], self.config["failure_alert_after"])
        self.assertEqual(len(alerts.sent), 1)
        self.assertEqual(api.posts, [])

    def test_ambiguous_send_is_reconciled_instead_of_sent_twice(self):
        error = controller.ApiError("transport", None, sent_unknown=True)
        api = FakeApi(parent=session(updated=NOW - 90 * MINUTE), post=error)
        hand = self.make(api)
        first = hand.tick()
        self.assertIn("ambiguous", [item.get("result") for item in first["actions"]])
        nonce = [
            entry["pending_nonce"]
            for entry in hand.state["ledger"].values()
            if entry.get("pending_nonce")
        ][0]
        api.post_error = None
        api.msgs = says(f"continue please [{controller.MARKER} {nonce}]", role="user")
        self.now += 120 * MINUTE
        second = hand.tick()
        self.assertIn("reconciled_pending", [item.get("result") for item in second["actions"]])
        self.assertEqual(len(api.posts), 1)

    def test_accepted_message_and_verified_progress_are_recorded_separately(self):
        api = FakeApi(parent=session(updated=NOW - 90 * MINUTE))
        hand = self.make(api)
        hand.tick()
        entry = [item for item in hand.state["ledger"].values() if item.get("accepted_at")][0]
        self.assertIsNone(entry.get("progress_verified_at"))
        self.now += 5 * MINUTE
        api.parent = session(status="running", updated=self.now, count=140)
        report = hand.tick()
        self.assertNotIn("verified", [item.get("progress") for item in report["actions"]])
        self.now += 11 * MINUTE
        api.msgs = [
            {
                "id": "r1",
                "seq": 101,
                "role": "assistant",
                "createdAt": self.now - MINUTE,
                "content": [{"type": "tool_use", "id": "t1", "name": "Execute"}],
            }
        ]
        report = hand.tick()
        key = f"{SID}|nudge|stale_since:{NOW - 90 * MINUTE}"
        self.assertIn({"key": key, "progress": "verified"}, report["actions"])
        self.assertEqual(hand.state["ledger"][key]["progress_evidence"]["tool_calls"], 1)

    def test_progress_that_never_arrives_is_marked_unverified(self):
        api = FakeApi(parent=session(updated=NOW - 90 * MINUTE))
        hand = self.make(api)
        hand.tick()
        self.now += (self.config["progress_grace_minutes"] + 5) * MINUTE
        report = hand.tick()
        self.assertIn("unverified", [item.get("progress") for item in report["actions"]])

    def test_heartbeat_is_durable_world_readable_and_carries_the_tick(self):
        hand = self.make(FakeApi(parent=session(status="running")))
        hand.tick()
        path = Path(self.dir.name) / "heartbeat.json"
        beat = json.loads(path.read_text())
        self.assertEqual(oct(os.stat(path).st_mode)[-3:], "644")
        self.assertEqual(beat["tick_seq"], 1)
        self.assertEqual(beat["last_tick_at"], NOW)
        self.assertEqual(beat["interval_seconds"], 900)
        self.assertFalse(beat["stopped"])

    def test_operator_stop_switch_blocks_every_action(self):
        api = FakeApi(parent=session(updated=NOW - 600 * MINUTE))
        hand = self.make(api)
        (Path(self.dir.name) / "STOP").write_text("{}")
        report = hand.tick()
        self.assertTrue(report["stopped"])
        self.assertEqual(report["actions"], [])
        self.assertEqual(api.posts, [])

    def test_a_missed_window_is_recorded_as_a_recovered_gap(self):
        api = FakeApi(parent=session(status="running"))
        hand = self.make(api)
        hand.tick()
        self.now += 120 * MINUTE
        report = hand.tick()
        self.assertEqual(report["gap_recovered"]["minutes"], 120.0)
        self.assertEqual(len(hand.state["gaps"]), 1)

    def test_state_survives_a_restart_of_the_process(self):
        api = FakeApi(parent=session(updated=NOW - 90 * MINUTE))
        self.make(api).tick()
        fresh = self.make(api)
        self.assertEqual(fresh.state["tick_seq"], 1)
        self.now += 20 * MINUTE
        report = fresh.tick()
        self.assertEqual(report["tick_seq"], 2)
        self.assertEqual(len(api.posts), 1)

    def test_morning_summary_is_sent_once_a_day(self):
        api = FakeApi(parent=session(status="running"))
        alerts = FakeAlerts()
        self.config["summary_hour"] = 0
        hand = self.make(api, alerts)
        hand.tick()
        summaries = [text for text in alerts.sent if "morning summary" in text]
        self.assertEqual(len(summaries), 1)
        self.now += 60 * MINUTE
        hand.tick()
        self.assertEqual(len([t for t in alerts.sent if "morning summary" in t]), 1)

    def test_a_failed_alert_does_not_stop_the_check(self):
        api = FakeApi(parent=session(attention={"kind": "ask-user", "since": NOW}))
        report = self.make(api, FakeAlerts(fail=True)).tick()
        self.assertEqual([item["result"] for item in report["alerts"]], ["failed"])
        self.assertEqual(report["sessions"][SID]["state"], "blocked_attention")


class Evidence(Base):
    def test_a_child_report_saying_ready_to_archive_does_not_finish_the_parent(self):
        relayed = says("Child done. Ready to archive.", role="user")
        relayed[0]["sender"] = {"kind": "agent", "sessionId": CHILD}
        api = FakeApi(parent=session(updated=NOW - 90 * MINUTE), messages=relayed)
        self.assertEqual(self.make(api).tick()["sessions"][SID]["state"], "stalled")

    def test_tool_output_is_not_read_as_usage_exhaustion(self):
        messages = [
            {
                "role": "tool",
                "content": [
                    {"type": "tool_result", "toolUseId": "t1", "content": "rate limit reached"}
                ],
            },
            {"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "Read"}]},
        ]
        api = FakeApi(parent=session(updated=NOW - 90 * MINUTE), messages=messages)
        self.assertEqual(self.make(api).tick()["sessions"][SID]["state"], "stalled")

    def test_an_unanswered_ask_user_call_blocks_without_a_nudge(self):
        messages = [
            {"role": "assistant", "content": [{"type": "tool_use", "id": "q1", "name": "AskUser"}]}
        ]
        api = FakeApi(parent=session(updated=NOW - 600 * MINUTE), messages=messages)
        alerts = FakeAlerts()
        report = self.make(api, alerts).tick()
        self.assertEqual(report["sessions"][SID]["state"], "blocked_attention")
        self.assertEqual(api.posts, [])
        self.assertEqual(len(alerts.sent), 1)

    def test_an_unanswered_tool_call_is_left_alone(self):
        messages = [
            {"role": "assistant", "content": [{"type": "tool_use", "id": "x1", "name": "Execute"}]}
        ]
        api = FakeApi(parent=session(updated=NOW - 600 * MINUTE), messages=messages)
        report = self.make(api).tick()
        self.assertEqual(report["sessions"][SID]["state"], "tool_pending")
        self.assertEqual(api.posts, [])

    def test_the_controllers_own_message_is_never_evidence(self):
        api = FakeApi(parent=session(updated=NOW - 90 * MINUTE))
        hand = self.make(api)
        hand.tick()
        api.msgs = says(api.posts[0][1], role="user")
        self.assertIn("founder decision", api.posts[0][1])
        self.now += 10 * MINUTE
        self.assertEqual(hand.tick()["sessions"][SID]["state"], "stalled")

    def test_exhaustion_that_later_work_moved_past_is_not_current(self):
        messages = says("Continuing with step four now.") + says("usage limit reached")
        api = FakeApi(parent=session(updated=NOW - 90 * MINUTE), messages=messages)
        self.assertEqual(self.make(api).tick()["sessions"][SID]["state"], "stalled")

    def test_a_nudge_without_a_reply_is_not_repeated(self):
        api = FakeApi(parent=session(updated=NOW - 90 * MINUTE))
        alerts = FakeAlerts()
        hand = self.make(api, alerts)
        hand.tick()
        self.now += (self.config["progress_grace_minutes"] + 1) * MINUTE
        hand.tick()
        self.now += 200 * MINUTE
        api.parent = session(updated=self.now - 60 * MINUTE)
        report = hand.tick()
        self.assertIn("held_unverified", [item.get("result") for item in report["actions"]])
        self.assertEqual(len(api.posts), 1)
        self.assertTrue(any("did not resume" in text for text in alerts.sent))


class UsageOnce(Base):
    def test_one_bounded_resume_per_exhaustion_then_a_person_is_told(self):
        api = FakeApi(
            parent=session(updated=NOW - 60 * MINUTE),
            messages=says("usage limit reached; try again in 30 minutes"),
        )
        alerts = FakeAlerts()
        hand = self.make(api, alerts)
        self.now = NOW + 45 * MINUTE
        hand.tick()
        self.assertEqual(len(api.posts), 1)
        self.now += 200 * MINUTE
        report = hand.tick()
        self.assertIn(
            "suppressed_duplicate",
            [item.get("result") for item in report["actions"] if item.get("action") == "resume"],
        )
        self.assertEqual(len(api.posts), 1)
        self.assertTrue(any("still reports a usage limit" in text for text in alerts.sent))


class Contract(unittest.TestCase):
    """The documented Sessions API contract, driven through the real Api class.

    The decision fixtures stub post_message, so they cannot see the request body. A wrong
    field name here refused every recovery message for a day while every fixture passed.
    """

    def api(self, opener, **kw):
        return controller.Api(
            "https://api.example/v0", "k", sleep=lambda _: None, opener=opener, **kw
        )

    def test_a_posted_message_uses_the_documented_text_field(self):
        seen = {}

        def opener(request, timeout=None):
            seen["method"] = request.get_method()
            seen["url"] = request.full_url
            seen["body"] = json.loads(request.data.decode())
            return FakeResponse({"messageId": "m1", "status": "pending"})

        answer = self.api(opener).post_message(SID, "hello")
        self.assertEqual(seen["method"], "POST")
        self.assertTrue(seen["url"].endswith(f"/sessions/{SID}/messages"))
        self.assertEqual(seen["body"], {"text": "hello"})
        self.assertNotIn("content", seen["body"])
        self.assertEqual(answer["messageId"], "m1")

    def test_a_refused_body_is_a_failure_not_a_silent_success(self):
        def opener(request, timeout=None):
            raise urllib.error.HTTPError(request.full_url, 400, "Bad Request", {}, None)

        with self.assertRaises(controller.ApiError) as caught:
            self.api(opener).post_message(SID, "hello")
        self.assertEqual((caught.exception.kind, caught.exception.status), ("http", 400))
        self.assertFalse(caught.exception.sent_unknown)

    def test_a_post_is_never_retried_but_a_read_is(self):
        calls = []

        def opener(request, timeout=None):
            calls.append(request.get_method())
            raise urllib.error.HTTPError(request.full_url, 503, "busy", {}, None)

        with self.assertRaises(controller.ApiError):
            self.api(opener).post_message(SID, "hello")
        self.assertEqual(calls, ["POST"])
        calls.clear()
        with self.assertRaises(controller.ApiError):
            self.api(opener).session(SID)
        self.assertEqual(calls, ["GET", "GET", "GET"])


class Escalation(Base):
    def test_a_refused_recovery_message_tells_a_person(self):
        error = controller.ApiError("http", 400)
        api = FakeApi(parent=session(updated=NOW - 90 * MINUTE), post=error)
        alerts = FakeAlerts()
        report = self.make(api, alerts).tick()
        self.assertIn("failed", [item.get("result") for item in report["actions"]])
        self.assertTrue(any("was refused by the API" in text for text in alerts.sent))

    def test_waiting_for_a_reset_with_no_live_children_is_announced_once(self):
        api = FakeApi(
            parent=session(updated=NOW - 90 * MINUTE),
            messages=says("Request failed: usage limit reached. Resets at 2023-11-14T22:40:00Z"),
        )
        alerts = FakeAlerts()
        hand = self.make(api, alerts)
        first = hand.tick()
        self.assertEqual(
            [i["result"] for i in first["actions"] if i.get("action") == "resume"],
            ["waiting_for_reset"],
        )
        parked = [text for text in alerts.sent if "no running children" in text]
        self.assertEqual(len(parked), 1)
        self.assertIn("before one bounded resume", parked[0])
        self.assertEqual(api.posts, [])
        self.now += 15 * MINUTE
        hand.tick()
        self.assertEqual(len([t for t in alerts.sent if "no running children" in t]), 1)

    def test_an_idle_orchestrator_waiting_on_children_is_not_announced(self):
        api = FakeApi(
            parent=session(updated=NOW - 90 * MINUTE),
            kids=[child("running")],
            messages=says("Request failed: usage limit reached. Resets at 2023-11-14T22:40:00Z"),
        )
        alerts = FakeAlerts()
        self.make(api, alerts).tick()
        self.assertEqual([t for t in alerts.sent if "no running children" in t], [])


class ExhaustionEvidence(Base):
    def test_prose_mentioning_a_usage_limit_is_not_a_refusal(self):
        # The live misclassification of 2026-11-10: the session discussed a usage limit
        # while actually blocked by a browser failure, and was parked for four hours.
        api = FakeApi(
            parent=session(updated=NOW - 90 * MINUTE),
            messages=says(
                "The browser call closed the target. No usage limit is involved here, so I am "
                "routing it to the existing recovery owners."
            ),
        )
        report = self.make(api).tick()
        self.assertEqual(report["sessions"][SID]["state"], "stalled")
        self.assertEqual(
            [i["result"] for i in report["actions"] if i.get("action") == "resume"], []
        )

    def test_a_provider_refusal_beside_the_phrase_still_counts(self):
        api = FakeApi(
            parent=session(updated=NOW - 90 * MINUTE),
            messages=says("Error: usage limit reached for this window."),
        )
        verdict = self.make(api).tick()["sessions"][SID]
        self.assertEqual(verdict["state"], "usage_exhausted")
        self.assertEqual(verdict["evidence"], "usage limit")

    def test_a_reported_reset_alone_still_counts(self):
        api = FakeApi(
            parent=session(updated=NOW - 90 * MINUTE),
            messages=says("Quota exceeded. Resets at 2023-11-14T22:40:00Z"),
        )
        self.assertEqual(self.make(api).tick()["sessions"][SID]["state"], "usage_exhausted")


class StaleRunningChildren(Base):
    """The live failure of 2026-11-10: two children kept the label "running" for almost two
    hours after their sessions closed, and the watcher read them as work in progress."""

    def test_a_child_labelled_running_but_untouched_is_not_work_in_progress(self):
        api = FakeApi(
            parent=session(updated=NOW - 110 * MINUTE),
            kids=[child("running", updated=NOW - 110 * MINUTE)],
        )
        verdict = self.make(api).tick()["sessions"][SID]
        self.assertEqual(verdict["state"], "stalled")
        self.assertEqual(verdict["reason"], "idle_children_stale_running")
        self.assertEqual(verdict["children_live"], 0)
        self.assertEqual(verdict["children_stale_running"], 1)

    def test_a_child_that_is_actually_working_still_keeps_the_parent_healthy(self):
        api = FakeApi(
            parent=session(updated=NOW - 110 * MINUTE),
            kids=[child("running", updated=NOW - 2 * MINUTE)],
        )
        verdict = self.make(api).tick()["sessions"][SID]
        self.assertEqual(verdict["state"], "waiting_on_children")
        self.assertEqual((verdict["children_live"], verdict["children_stale_running"]), (1, 0))

    def test_one_working_child_among_stale_ones_still_counts_as_progress(self):
        api = FakeApi(
            parent=session(updated=NOW - 110 * MINUTE),
            kids=[
                child("running", updated=NOW - 110 * MINUTE),
                child("running", updated=NOW - MINUTE),
            ],
        )
        verdict = self.make(api).tick()["sessions"][SID]
        self.assertEqual(verdict["state"], "waiting_on_children")
        self.assertEqual((verdict["children_live"], verdict["children_stale_running"]), (1, 1))

    def test_a_stale_running_child_does_not_suppress_the_stall_forever(self):
        api = FakeApi(
            parent=session(updated=NOW - 110 * MINUTE),
            kids=[child("running", updated=NOW - 110 * MINUTE)],
        )
        alerts = FakeAlerts()
        hand = self.make(api, alerts)
        for _ in range(3):
            hand.tick()
            self.now += 15 * MINUTE
        self.assertEqual(len(api.posts), 1, "one bounded nudge, not one per tick")


class PlatformRefusal(Base):
    """A platform denial is not something a message to the session can clear."""

    def test_the_workstreams_denial_is_classified_and_alerted_not_nudged(self):
        api = FakeApi(
            parent=session(updated=NOW - 110 * MINUTE),
            messages=says("Workstreams are not available for this organization", role="system"),
        )
        alerts = FakeAlerts()
        verdict = self.make(api, alerts).tick()["sessions"][SID]
        self.assertEqual(verdict["state"], "platform_blocked")
        self.assertEqual(verdict["evidence"], "Workstreams are not available for this organization")
        self.assertEqual(api.posts, [], "a denied platform cannot be nudged")
        self.assertTrue(any("refused by the platform" in text for text in alerts.sent))

    def test_a_platform_denial_beats_a_stale_running_child(self):
        # Both faults were present at once on 2026-11-10, and the denial is the actionable one.
        api = FakeApi(
            parent=session(updated=NOW - 110 * MINUTE),
            kids=[child("running", updated=NOW - 110 * MINUTE)],
            messages=says("Workstreams are not available for this organization", role="system"),
        )
        self.assertEqual(
            self.make(api).tick()["sessions"][SID]["state"],
            "platform_blocked",
        )

    def test_the_denial_alerts_once_not_every_tick(self):
        api = FakeApi(
            parent=session(updated=NOW - 110 * MINUTE),
            messages=says("Workstreams are not available for this organization", role="system"),
        )
        alerts = FakeAlerts()
        hand = self.make(api, alerts)
        for _ in range(3):
            hand.tick()
            self.now += 15 * MINUTE
        self.assertEqual(len([t for t in alerts.sent if "refused by the platform" in t]), 1)

    def test_ordinary_prose_about_availability_is_not_a_platform_denial(self):
        api = FakeApi(
            parent=session(updated=NOW - 110 * MINUTE),
            messages=says("I checked whether workstreams are available and they are."),
        )
        self.assertEqual(self.make(api).tick()["sessions"][SID]["state"], "stalled")


if __name__ == "__main__":
    unittest.main()
