"""Real ownership and opener relationships, without mandatory browser jobs."""

import importlib.util
import io
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

SCRIPTS = Path(
    os.environ.get(
        "EP_NATIVE_TABS_SCRIPTS",
        Path(__file__).resolve().parents[2]
        / "plugins/operating-doctrine/skills/browser-automation/scripts",
    )
)
sys.path.insert(0, str(SCRIPTS))


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


native = load("native_tab_ownership")
host = load("native_tab_host")
hook = load("browser_window_cleanup")
GEN = {"pid": 44, "started": "known Chrome generation"}


class Browser:
    def __init__(self, rows):
        self.rows = rows
        self.closed = []

    def inventory(self):
        return [dict(row) for row in self.rows]

    def close(self, window, tab, kind):
        row = next(row for row in self.rows if row["tabId"] == tab)
        assert row["windowId"] == window and row["urlClass"] == kind
        self.rows.remove(row)
        self.closed.append(tab)
        return "closed"


def tab(identity, window, opener=None):
    return {"tabId": identity, "windowId": window, "urlClass": "https", "openerTabId": opener}


class NativeTabTests(unittest.TestCase):
    def test_native_host_uses_verified_browser_parent_without_process_scan(self):
        from subprocess import CompletedProcess

        with (
            patch.object(host.os, "getppid", return_value=44),
            patch.object(
                host.subprocess,
                "run",
                side_effect=[
                    CompletedProcess(
                        [], 0, "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome\n"
                    ),
                    CompletedProcess([], 0, "known Chrome generation\n"),
                ],
            ),
        ):
            self.assertEqual(host.observer_generation(), GEN)
        with patch.object(
            host.subprocess, "run", return_value=CompletedProcess([], 0, "/bin/sh\n")
        ):
            with self.assertRaisesRegex(ValueError, "parent_not_chrome"):
                host.observer_generation()

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.config = {"state_dir": self.temporary.name, "relay_v2": {"present": True}}

    def test_unregistered_ai_tab_closes_without_touching_human_tab_in_same_window(self):
        browser = Browser([tab(100, 10), tab(101, 10)])
        native.enroll(self.config, "session", "native task", "Profile 2", 10, [100], GEN)
        result = native.finish(self.config, "session", browser, GEN)
        self.assertEqual(browser.closed, [100])
        self.assertEqual([row["tabId"] for row in browser.rows], [101])
        self.assertEqual(result[0]["remaining_tabs"], [])

    def test_immediately_moved_child_uses_observed_creation_window(self):
        browser = Browser([tab(100, 10), tab(200, 20), tab(300, 30)])
        native.enroll(self.config, "session", "native task", "Default", 10, [100], GEN, True)
        host.ingest(
            self.config,
            {
                "profile": "a" * 32,
                "tabs": [
                    tab(100, 10),
                    {**tab(200, 20), "birthWindowId": 10},
                    {**tab(300, 30), "birthWindowId": 30},
                ],
            },
            GEN,
        )
        native.finish(self.config, "session", browser, GEN)
        self.assertEqual(set(browser.closed), {100, 200})
        self.assertEqual([row["tabId"] for row in browser.rows], [300])

    def test_profile_native_close_waits_for_actual_absence_and_preserves_other_profiles(self):
        native.enroll(self.config, "session", "task", "Default", 10, [100], GEN)
        native.enroll(self.config, "peer", "peer task", "Profile 2", 20, [200], GEN)
        host.ingest(
            self.config,
            {"profile": "a" * 32, "protocol": 2, "tabs": [tab(100, 10), tab(300, 30)]},
            GEN,
        )
        host.ingest(self.config, {"profile": "b" * 32, "tabs": [tab(200, 20)]}, GEN)
        api = host.ObserverBackend(self.config, "a" * 32, GEN)
        result = native.finish(self.config, "session", api, GEN, api.handles)
        self.assertEqual(api.commands, [{"windowId": 10, "tabId": 100, "urlClass": "https"}])
        self.assertEqual(result[0]["closed_tabs"], [])
        self.assertEqual(result[0]["remaining_tabs"], [100])
        host.ingest(self.config, {"profile": "a" * 32, "protocol": 2, "tabs": [tab(300, 30)]}, GEN)
        api = host.ObserverBackend(self.config, "a" * 32, GEN)
        result = native.finish(self.config, api=api, current=GEN, scope=api.handles)
        self.assertEqual(result[0]["remaining_tabs"], [])
        self.assertEqual(api.commands, [])
        with native.ledger(self.config) as value:
            self.assertEqual([v["state"] for v in value["windows"].values()], ["closed", "active"])

    def test_end_is_durable_even_if_native_desktop_census_fails(self):
        native.enroll(self.config, "session", "task", "Default", 10, [100], GEN)
        browser = Browser([])
        with patch.object(browser, "inventory", side_effect=RuntimeError("desktop unavailable")):
            with self.assertRaises(RuntimeError):
                native.finish(self.config, "session", browser, GEN)
        with native.ledger(self.config) as value:
            self.assertEqual(next(iter(value["windows"].values()))["state"], "terminal")

    def test_no_job_finish_does_not_inspect_or_close_peer_windows(self):
        native.enroll(self.config, "peer", "peer task", "Default", 10, [100], GEN)
        with native.ledger(self.config) as value:
            next(iter(value["windows"].values()))["state"] = "terminal"
        with patch.object(native, "backend", side_effect=AssertionError("no browser access")):
            self.assertEqual(native.finish(self.config, "no-jobs"), [])
        with native.ledger(self.config) as value:
            self.assertEqual(next(iter(value["windows"].values()))["state"], "terminal")

    def test_pending_open_or_job_owner_still_requires_browser_reconciliation(self):
        root = Path(self.temporary.name)
        for kind in ("pending", "job"):
            with self.subTest(kind=kind):
                if kind == "pending":
                    with native.ledger(self.config) as value:
                        value["pending_opens"] = {"anchor": {"session_id": "session"}}
                else:
                    with native.ledger(self.config) as value:
                        value["pending_opens"] = {}
                    (root / "owners").mkdir()
                    (root / "owners" / ("a" * 32 + ".json")).write_text(
                        json.dumps({"session_id": "session"})
                    )
                with patch.object(native, "backend", side_effect=RuntimeError("unavailable")):
                    with self.assertRaisesRegex(RuntimeError, "unavailable"):
                        native.finish(self.config, "session")

    def test_tool_failure_preserves_another_active_registered_job_in_same_chat(self):
        browser = Browser([tab(100, 10), tab(200, 20), tab(300, 30)])
        for identity in (100, 200, 300):
            native.enroll(
                self.config, "session", "task", "Default", identity // 10, [identity], GEN
            )
        with native.ledger(self.config) as value:
            for item in value["windows"].values():
                if item["tab_ids"] == [200]:
                    item["job_id"] = "a" * 32
                if item["tab_ids"] == [300]:
                    item.update(job_id="b" * 32, state="terminal")
        native.finish(self.config, "session", browser, GEN, native_only=True)
        self.assertEqual(set(browser.closed), {100, 300})
        self.assertEqual([row["tabId"] for row in browser.rows], [200])

    def test_restart_defers_only_new_unready_connector_and_never_active_work(self):
        root = Path(self.temporary.name)
        old = "EP old [aaaaaaaa]"
        new = "EP new [bbbbbbbb]"
        reservation = root / "restart-reservation.json"
        reservation.write_text(
            json.dumps({"expires_at": time.time() + 60, "allowed_clients": [old]})
        )
        receipt = root / ("b" * 32 + ".json")
        original = {"status": "starting", "client_name": new}
        receipt.write_text(json.dumps(original))
        message = {
            "protocol": 2,
            "tabs": [
                {**tab(100, 10), "aiClient": old},
                {**tab(200, 20), "aiClient": new},
                tab(300, 30),
            ],
        }
        self.assertEqual(
            host.deferred_open_commands(self.config, message),
            [{"tabId": 200, "windowId": 20, "urlClass": "https"}],
        )
        self.assertEqual(json.loads(receipt.read_text()), original)
        receipt.write_text(json.dumps({**original, "status": "ready"}))
        self.assertEqual(host.deferred_open_commands(self.config, message), [])
        reservation.write_text(json.dumps({"expires_at": time.time() - 1, "allowed_clients": []}))
        receipt.write_text(json.dumps(original))
        self.assertEqual(host.deferred_open_commands(self.config, message), [])

    def test_popup_moved_to_new_window_inherits_owner_across_profiles(self):
        for profile in ("Default", "Profile 2", "Profile 3"):
            with self.subTest(profile=profile):
                with tempfile.TemporaryDirectory() as root:
                    config = {**self.config, "state_dir": root}
                    browser = Browser([tab(100, 10), tab(200, 20), tab(300, 30)])
                    native.enroll(config, "session", "native task", profile, 10, [100], GEN)
                    host.ingest(
                        config,
                        {
                            "profile": "a" * 32,
                            "tabs": [tab(100, 10), tab(200, 20, 100), tab(300, 30)],
                        },
                        GEN,
                    )
                    native.finish(config, "session", browser, GEN)
                    self.assertEqual(set(browser.closed), {100, 200})
                    self.assertEqual(browser.rows[0]["tabId"], 300)

    def test_failed_registered_window_closes_uncheckpointed_tabs_and_preserves_failure(self):
        path = Path(self.temporary.name) / ("a" * 32 + ".json")
        path.write_text(
            json.dumps(
                {
                    "job_id": "a" * 32,
                    "label": "failed task",
                    "status": "failed",
                    "generation": GEN,
                    "initial_connector": {"connectorId": 100, "windowId": 10},
                }
            )
        )
        before = path.read_bytes()
        browser = Browser([tab(100, 10), tab(101, 10), tab(200, 20)])
        native.finish(self.config, api=browser, current=GEN)
        self.assertEqual(set(browser.closed), {100, 101})
        self.assertEqual(path.read_bytes(), before)

    def test_peer_active_tab_and_unknown_root_are_preserved(self):
        browser = Browser([tab(100, 10), tab(200, 20), tab(300, 30)])
        native.enroll(self.config, "first", "first task", "Default", 10, [100], GEN)
        native.enroll(self.config, "peer", "peer task", "Profile 3", 20, [200], GEN)
        native.finish(self.config, "first", browser, GEN)
        self.assertEqual(browser.closed, [100])
        self.assertEqual({row["tabId"] for row in browser.rows}, {200, 300})

    def test_old_generation_never_closes_a_reused_tab_id(self):
        native.enroll(self.config, "session", "old task", "Default", 10, [100], GEN)
        browser = Browser([tab(100, 10)])
        native.finish(self.config, "session", browser, {"pid": 45, "started": "new generation"})
        self.assertEqual(browser.closed, [])

    def test_dead_owner_lease_closes_tabs_without_a_stop_hook(self):
        native.enroll(self.config, "session", "crashed task", "Default", 10, [100], GEN)
        with native.ledger(self.config) as value:
            next(iter(value["windows"].values()))["lease_until"] = 0
        browser = Browser([tab(100, 10)])
        native.finish(self.config, api=browser, current=GEN)
        self.assertEqual(browser.closed, [100])

    def test_observer_rejects_unbounded_or_untrusted_metadata(self):
        with self.assertRaises(ValueError):
            host.ingest(self.config, {"profile": "../wrong", "tabs": []}, GEN)
        with self.assertRaises(ValueError):
            host.ingest(self.config, {"profile": "a" * 32, "tabs": [tab("not an id", 10)]}, GEN)

    def test_native_frames_fail_closed(self):
        self.assertIsNone(host.read_message(io.BytesIO()))
        for value in (b"x", struct.pack("<I", 100) + b"{}", struct.pack("<I", 2_000_000)):
            with self.assertRaises(ValueError):
                host.read_message(io.BytesIO(value))

    def test_restart_reservation_expires_and_exempts_its_owner(self):
        path = Path(self.temporary.name) / "restart-reservation.json"
        path.write_text(json.dumps({"session_id": "maintenance", "expires_at": time.time() + 30}))
        self.assertTrue(native.maintenance(self.config, "other"))
        self.assertFalse(native.maintenance(self.config, "maintenance"))
        path.write_text(json.dumps({"session_id": "maintenance", "expires_at": 0}))
        self.assertFalse(native.maintenance(self.config, "other"))

    def test_raw_opener_is_denied_before_it_creates_a_tab(self):
        with patch.dict(
            os.environ,
            {"EP_NATIVE_TAB_TRACKING": "1", "EP_BROWSER_LIFECYCLE_SESSIONS": self.temporary.name},
        ):
            result = hook.handle(
                {
                    "session_id": "session",
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Bash",
                    "tool_input": {"cmd": "ssh ember open -a 'Google Chrome'"},
                },
                lambda request: None,
            )
        self.assertEqual(result["decision"], "block")

    def test_wrapped_mcp_start_is_gated_but_its_text_output_cannot_claim_ownership(self):
        calls = []
        args = {"code": "text(await tools.mcp__playwright__browser_job_start({name:'task'}))"}
        with patch.dict(
            os.environ,
            {"EP_NATIVE_TAB_TRACKING": "1", "EP_BROWSER_LIFECYCLE_SESSIONS": self.temporary.name},
        ):
            denied = hook.handle(
                {
                    "session_id": "session",
                    "hook_event_name": "PreToolUse",
                    "tool_name": "functions.exec",
                    "tool_input": args,
                },
                lambda request: {"maintenance": True},
            )
            self.assertEqual(denied["decision"], "block")
            hook.handle(
                {
                    "session_id": "session",
                    "hook_event_name": "PostToolUse",
                    "tool_name": "functions.exec",
                    "tool_input": args,
                    "tool_response": {"output": json.dumps({"job_id": "b" * 32})},
                },
                calls.append,
            )
        self.assertNotIn("bind", [call["action"] for call in calls])

    def test_jobless_open_requires_session_and_purpose(self):
        self.assertIsNotNone(
            hook.opening_guard("Bash", {"cmd": "chrome_profile_state.py --open Default"}, "session")
        )
        self.assertIsNone(
            hook.opening_guard(
                "Bash",
                {"cmd": "chrome_profile_state.py --open Default --session session --purpose task"},
                "session",
            )
        )

    def test_observer_recovers_an_opening_before_the_native_checkpoint(self):
        anchor = "about:blank#ep-native-" + "b" * 32
        with native.ledger(self.config) as value:
            value["pending_opens"] = {
                anchor: {
                    "session_id": "session",
                    "purpose": "opening task",
                    "profile": "Profile 3",
                    "lease_until": time.time() + 30,
                    "state": "terminal",
                }
            }
        row = {**tab(100, 10), "anchor": anchor}
        host.ingest(self.config, {"profile": "a" * 32, "tabs": [row]}, GEN)
        browser = Browser([tab(100, 10)])
        native.finish(self.config, api=browser, current=GEN)
        self.assertEqual(browser.closed, [100])

    def test_failed_allocation_without_saved_ids_closes_only_its_proved_connector(self):
        client = "EP allocation [aaaaaaaa]"
        path = Path(self.temporary.name) / ("a" * 32 + ".json")
        path.write_text(
            json.dumps(
                {
                    "job_id": "a" * 32,
                    "client_name": client,
                    "label": "allocation",
                    "status": "failed",
                }
            )
        )
        host.ingest(
            self.config,
            {"profile": "a" * 32, "tabs": [{**tab(100, 10), "aiClient": client}, tab(101, 10)]},
            GEN,
        )
        browser = Browser([tab(100, 10), tab(101, 10)])
        native.finish(self.config, api=browser, current=GEN)
        self.assertEqual(browser.closed, [100])
        self.assertEqual(browser.rows[0]["tabId"], 101)


if __name__ == "__main__":
    unittest.main()
