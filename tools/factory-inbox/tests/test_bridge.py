import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import time
import types
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location("bridge", Path(__file__).parents[1] / "bridge.py")
bridge = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bridge)
SID = "11111111-2222-3333-4444-555555555555"
REF = "0f8fad5b-d9cb-469f-a165-70867728950e"
RECORD = "https://github.com/ExpertPartners/expert-partners-skills/pull/600"


class FakeAPI:
    def __init__(self):
        self.calls = []
        self.published = []
        self.moved = []
        self.fail = None
        self.files_list = []
        self.texts = {}
        self.thread = []
        self.lose_post = False
        self.missing = set()
        self.replaced = []
        self.elsewhere = False

    def factory(self, method, path, body=None):
        self.calls.append((method, path, body))
        if self.fail == path or (self.fail == "messages" and "/messages" in path):
            raise bridge.BridgeError("transport")
        if method == "GET" and "/messages" in path:
            return {"messages": [{"content": [{"type": "text", "text": t}]} for t in self.thread]}
        if method == "GET":
            if any(sid in path for sid in self.missing):
                raise bridge.TargetRejected("HTTP 404; response body withheld.")
            return {"sessionId": SID, "computerId": "m2" if self.elsewhere else "m4"}
        if path == "/sessions":
            return {"sessionId": SID}
        self.thread.append(body["text"])
        if self.lose_post:
            raise bridge.BridgeError("response lost after the message was stored")
        return {"messageId": "message", "status": "pending"}

    def receipt_id(self):
        return "receipt"

    def publish(self, receipt, folder, file_id, name):
        if self.fail == "publish":
            raise bridge.BridgeError("offline")
        self.published.append(name)

    def replace(self, receipt, file_id):
        self.replaced.append((file_id, receipt["status"]))

    def move_done(self, file_id, config):
        if self.fail == "move":
            raise bridge.BridgeError("offline")
        self.moved.append(file_id)

    def files(self, folder):
        return self.files_list

    def text(self, file):
        return self.texts[file["id"]]


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.config = {
            "state_path": str(self.root / "state"),
            "inbox_path": str(self.root),
            "inbox_id": "inbox",
            "done_id": "done",
            "receipts_id": "receipts",
            "machines": {"M4": {"computer_id": "m4", "cwd": "/workspace"}},
        }
        self.api = FakeAPI()
        self.worker = bridge.Worker(self.config, self.api, self.root / "config.json")
        self.file = {"id": "source", "name": "test.txt", "mimeType": "text/plain"}
        self.home = patch.object(bridge.Path, "home", return_value=self.root / "home")
        self.home.start()
        self.addCleanup(self.home.stop)

    def settings(self, session=SID):
        return bridge.settings_path(session, cwd=self.root)

    def request(self, rid="test", session="new", prompt="Do this\nand this."):
        return f"Request: {rid}\nSession: {session}\nMac: M4\nPrompt:\n{prompt}\n"

    def journal(self):
        return self.root / "state/journal/test.json"

    def handoff(self, rid="test", session=SID, prompt="Repair the parser."):
        return (
            f"Request: {rid}\nSession: {session}\nMac: M4\nHandoff: operational\n"
            f"Reference: {REF}\nRecord: {RECORD}\nNext-Action: Fix and reply in this thread.\n"
            f"Prompt:\n{prompt}\n"
        )

    def posts(self):
        return [body for method, path, body in self.api.calls if method == "POST"]

    def test_new_session_and_same_session_message(self):
        first = self.worker.process(self.file, self.request())
        self.assertEqual(first["status"], "accepted")
        self.assertEqual(first["session_id"], SID)
        self.assertTrue(first["session_link"].endswith(SID))
        self.assertEqual(self.api.calls[0][2]["sessionSettings"]["model"], "auto")
        self.worker.process(self.file, self.request("follow", SID))
        self.assertEqual(sum(path == "/sessions" for _, path, _ in self.api.calls), 1)
        self.assertEqual(
            sum(
                method == "POST" and path.endswith("/messages")
                for method, path, _ in self.api.calls
            ),
            2,
        )
        self.assertEqual(self.api.moved, ["source", "source"])

    def test_exact_duplicate_moves_without_resending(self):
        self.worker.process(self.file, self.request())
        self.worker.process({**self.file, "id": "duplicate"}, self.request())
        self.assertEqual(len(self.api.calls), 2)
        self.assertEqual(len(self.api.published), 1)
        self.assertEqual(self.api.moved, ["source", "duplicate"])

    def test_unknown_session_gets_one_rejection_and_corrected_file_proceeds(self):
        unknown = "99999999-8888-7777-6666-555555555555"
        self.api.missing.add(unknown)
        receipt = self.worker.process(self.file, self.handoff(session=unknown))
        self.assertEqual(receipt["status"], "rejected")
        self.assertEqual(receipt["requested_session_id"], unknown)
        self.assertEqual(receipt["reference"], REF)
        self.assertEqual(self.posts(), [])
        self.assertEqual(self.api.published, ["test-rejected.json"])
        self.assertEqual(self.api.moved, [])
        self.assertIsNone(self.worker.process(self.file, self.handoff(session=unknown)))
        self.assertEqual(self.api.published, ["test-rejected.json"])
        self.assertEqual(self.posts(), [])
        corrected = self.worker.process(self.file, self.handoff())
        self.assertEqual(corrected["status"], "accepted")
        self.assertEqual(len(self.posts()), 1)
        self.assertEqual(self.api.published, ["test-rejected.json", "test.json"])
        self.assertEqual(self.api.moved, ["source"])
        state = json.loads(self.journal().read_text())
        self.assertEqual(len(state["rejections"]), 1)

    def test_session_on_another_mac_is_rejected_without_post(self):
        self.api.elsewhere = True
        receipt = self.worker.process(self.file, self.request(session=SID))
        self.assertEqual(receipt["status"], "rejected")
        self.assertIn("not on the requested Mac", receipt["reason"])
        self.assertEqual(self.posts(), [])

    def test_rejected_archived_session_keeps_its_archive_flag(self):
        bridge.save(self.settings(), {"archivedAt": "2026-12-01T00:00:00.000Z"})
        self.api.missing.add(SID)
        receipt = self.worker.process(self.file, self.request(session=SID))
        self.assertEqual(receipt["status"], "rejected")
        settings = json.loads(self.settings().read_text())
        self.assertEqual(settings["archivedAt"], "2026-12-01T00:00:00.000Z")

    def test_transient_session_read_failure_still_defers(self):
        self.api.fail = f"/sessions/{SID}?computerId=m4"
        with self.assertRaises(bridge.BridgeError):
            self.worker.process(self.file, self.request(session=SID))
        self.assertEqual(self.api.published, [])

    def test_conflicting_revision_does_not_dispatch(self):
        self.worker.process(self.file, self.request())
        with self.assertRaises(bridge.BridgeError):
            self.worker.process(self.file, self.request(prompt="Changed"))
        self.assertEqual(len(self.api.calls), 2)
        self.worker.process(self.file, self.request("revision", prompt="Changed"))
        self.assertEqual(len(self.api.calls), 4)

    def test_three_submission_formats_and_partial_request(self):
        for rid, suffix, mime, line_ending in (
            ("local", ".txt", "text/plain", "\n"),
            ("drive", ".txt", "text/plain", "\n"),
            ("renamed", ".txt", "text/markdown", "\n"),
            ("north", ".gdoc", bridge.DOC, "\r\n"),
        ):
            file = {"id": rid, "name": rid if suffix == ".gdoc" else rid + suffix, "mimeType": mime}
            path = self.root / (rid + suffix)
            path.write_text(json.dumps({"doc_id": rid}) if suffix == ".gdoc" else self.request(rid))
            self.api.files_list.append(file)
            self.api.texts[rid] = self.request(rid).replace("\n", line_ending)
        with patch.object(bridge.time, "time", return_value=time.time() + 10):
            self.worker.scan()
        self.assertEqual(len(self.api.moved), 4)
        self.assertEqual(len(self.api.calls), 8)
        path = self.root / "partial.txt"
        path.write_text("Request: partial")
        self.api.files_list = [{"id": "partial", "name": "partial.txt", "mimeType": "text/plain"}]
        self.api.texts["partial"] = "Request: partial"
        with patch.object(bridge.time, "time", return_value=time.time() + 10):
            self.worker.scan()
        self.assertEqual(len(self.api.calls), 8)
        self.api.texts["partial"] = self.request("partial")
        with patch.object(bridge.time, "time", return_value=time.time() + 10):
            self.worker.scan()
        self.assertEqual(len(self.api.calls), 10)

    def test_missing_headers_unknown_fields_and_directory(self):
        for text in (
            "",
            "Prompt:\nHello",
            self.request().replace("Mac: M4", "Mac: M9"),
            self.request().replace("Mac: M4", "Mac: M4\nMac: M4"),
            self.request().replace("Prompt:", "Unknown: x\nPrompt:"),
            self.request().replace("Prompt:", "Directory: relative\nPrompt:"),
            self.request(session=SID).replace("Prompt:", "Directory: /tmp\nPrompt:"),
        ):
            with self.assertRaises(bridge.BridgeError):
                bridge.parse_request(text, self.config["machines"])
        parsed = bridge.parse_request(
            self.request().replace("Prompt:", "Directory: /tmp\nPrompt:"), self.config["machines"]
        )
        self.assertEqual(parsed["Directory"], "/tmp")
        self.assertEqual(self.api.calls, [])

    def test_wrong_machine_never_sends(self):
        with patch.object(self.api, "factory", return_value={"computerId": "other"}) as factory:
            receipt = self.worker.process(self.file, self.request(session=SID))
        self.assertEqual(receipt["status"], "rejected")
        self.assertEqual([c.args[0] for c in factory.call_args_list], ["GET"])
        self.assertEqual(json.loads(self.journal().read_text())["phase"], "rejected")

    def test_interrupted_posts_never_replay(self):
        for phase in ("creating", "sending"):
            with self.subTest(phase=phase):
                text = self.request()
                request = bridge.parse_request(text, self.config["machines"])
                digest = bridge.hashlib.sha256(
                    json.dumps(request, sort_keys=True).encode()
                ).hexdigest()
                bridge.save(self.journal(), {"digest": digest, "phase": phase})
                receipt = self.worker.process(self.file, text)
                self.assertEqual(receipt["status"], "uncertain")
                self.assertEqual(self.api.calls, [])

    def test_transport_uncertain_and_no_resend(self):
        self.api.fail = "/sessions"
        receipt = self.worker.process(self.file, self.request())
        self.assertEqual(receipt["status"], "uncertain")
        self.worker.process(self.file, self.request())
        self.assertEqual(len(self.api.calls), 1)

    def test_publish_and_move_recover_without_resending(self):
        for failure in ("publish", "move"):
            with self.subTest(failure=failure):
                text = self.request(rid=failure)
                self.api.fail = failure
                before = len(self.api.calls)
                with self.assertRaises(bridge.BridgeError):
                    self.worker.process(self.file, text)
                self.api.fail = None
                self.worker.process(self.file, text)
                self.assertEqual(len(self.api.calls), before + 2)

    def test_created_checkpoint_reuses_session(self):
        request = bridge.parse_request(self.request(), self.config["machines"])
        digest = bridge.hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
        bridge.save(self.journal(), {"digest": digest, "phase": "created", "session_id": SID})
        receipt = self.worker.process(self.file, self.request())
        self.assertEqual(receipt["status"], "accepted")
        self.assertEqual(len(self.api.calls), 1)
        self.assertTrue(self.api.calls[0][1].endswith("/messages"))

    def test_symlink_and_unsynced_file_do_not_dispatch(self):
        (self.root / "unsynced.txt").write_text(self.request())
        (self.root / "linked.txt").symlink_to(self.root / "unsynced.txt")
        with patch.object(bridge.time, "time", return_value=time.time() + 10):
            self.worker.scan()
        self.assertEqual(self.api.calls, [])

    def test_close_out_rides_with_every_prompt_without_changing_the_digest(self):
        self.worker.process(self.file, self.request())
        sent = self.api.calls[1][2]["text"]
        self.assertTrue(sent.startswith("Do this\nand this."))
        for part in ("--finish", "test", "--session", SID, "Factory Inbox close-out"):
            self.assertIn(part, sent)
        first = json.loads(self.journal().read_text())["digest"]
        self.worker.process({**self.file, "id": "duplicate"}, self.request())
        self.assertEqual(json.loads(self.journal().read_text())["digest"], first)
        self.assertEqual(len(self.api.calls), 2)

    def test_acceptance_receipt_never_archives(self):
        receipt = self.worker.process(self.file, self.request())
        self.assertEqual(receipt["status"], "accepted")
        self.assertIn("archives itself once the work is done", receipt["meaning"])
        self.assertFalse(self.settings().exists())
        self.assertEqual(self.api.published, ["test.json"])

    def test_finish_publishes_completion_receipt_then_archives(self):
        self.worker.process(self.file, self.request())
        receipt = self.worker.finish("test", SID, "Wrote the file.")
        self.assertEqual(receipt["status"], "completed")
        self.assertEqual(receipt["note"], "Wrote the file.")
        self.assertEqual(self.api.published, ["test.json", "test-completion.json"])
        stamp = json.loads(self.settings().read_text())["archivedAt"]
        state = json.loads(self.journal().read_text())
        self.assertEqual(state["phase"], "completed")
        self.assertEqual(state["archived_at"], stamp)
        self.assertEqual(
            json.loads((self.root / "state/receipts/test-completion.json").read_text())["status"],
            "completed",
        )

    def test_finish_withholds_the_archive_until_the_receipt_is_published(self):
        self.worker.process(self.file, self.request())
        self.api.fail = "publish"
        with self.assertRaises(bridge.BridgeError):
            self.worker.finish("test", SID, "note")
        self.assertFalse(self.settings().exists())
        self.api.fail = None
        self.worker.finish("test", SID, "note")
        self.assertTrue(json.loads(self.settings().read_text())["archivedAt"])

    def test_finish_is_idempotent_and_keeps_the_first_archive_time(self):
        self.worker.process(self.file, self.request())
        self.worker.finish("test", SID, "note")
        stamp = json.loads(self.settings().read_text())["archivedAt"]
        self.worker.finish("test", SID, "note again")
        self.assertEqual(json.loads(self.settings().read_text())["archivedAt"], stamp)
        self.assertEqual(self.api.published.count("test-completion.json"), 2)
        self.assertEqual(len(self.api.calls), 2)

    def test_finish_refuses_an_unknown_request_or_another_session(self):
        with self.assertRaises(bridge.BridgeError):
            self.worker.finish("test", SID, "note")
        self.worker.process(self.file, self.request())
        with self.assertRaises(bridge.BridgeError):
            self.worker.finish("test", "99999999-2222-3333-4444-555555555555", "note")
        self.assertFalse(self.settings().exists())

    def test_follow_up_reopens_an_archived_session_and_records_the_stamp(self):
        bridge.save(self.settings(), {"archivedAt": "2026-11-09T00:00:00.000Z", "model": "auto"})
        receipt = self.worker.process(self.file, self.request("follow", SID))
        self.assertEqual(receipt["status"], "accepted")
        self.assertEqual(receipt["reopened_from_archive"], "2026-11-09T00:00:00.000Z")
        self.assertTrue(self.api.calls[1][1].endswith("/messages"))
        kept = json.loads(self.settings().read_text())
        self.assertNotIn("archivedAt", kept)
        self.assertEqual(kept["model"], "auto")
        self.worker.finish("follow", SID, "done")
        self.assertNotIn("archivedAt", json.loads(self.settings().read_text()))

    def test_existing_session_gets_a_non_archiving_close_out_and_is_never_archived(self):
        receipt = self.worker.process(self.file, self.request("test", SID))
        sent = self.posts()[0]["text"]
        self.assertTrue(sent.startswith("Do this\nand this.\n\n---\nFactory Inbox close-out."))
        self.assertIn("--finish test --session " + SID, sent)
        self.assertIn("leaves this session open", sent)
        self.assertNotIn("archives this session", sent)
        self.assertNotIn("archives itself", receipt["meaning"])
        self.assertEqual(receipt["classification"], "unclassified")
        completion = self.worker.finish("test", SID, "done")
        self.assertIn("Existing sessions stay open", completion["meaning"])
        self.assertFalse(self.settings().exists())

    def test_legacy_journal_without_origin_is_not_archived(self):
        request = bridge.parse_request(self.request(), self.config["machines"])
        digest = bridge.hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
        bridge.save(self.journal(), {"digest": digest, "phase": "accepted", "session_id": SID})
        self.worker.finish("test", SID, "done")
        self.assertFalse(self.settings().exists())

    def test_legacy_requests_keep_their_digest(self):
        parsed = bridge.parse_request(self.request(), self.config["machines"])
        self.assertEqual(sorted(parsed), ["Mac", "Prompt", "Request", "Session"])

    def test_handoff_headers_are_validated(self):
        good = self.handoff()
        for broken in (
            good.replace("Handoff: operational", "Handoff: urgent"),
            good.replace("Handoff: operational\n", ""),
            good.replace(f"Reference: {REF}\n", ""),
            good.replace(REF, "not-a-uuid"),
            good.replace(RECORD, "http://github.com/x/y"),
            good.replace(RECORD, "https://example.com/record"),
            good.replace(RECORD, "https://user@github.com/x/y"),
            good.replace(RECORD, "https://github.com/"),
            good.replace("Fix and reply in this thread.", "x" * 1001),
            self.handoff(session="new"),
        ):
            with self.assertRaises(bridge.BridgeError):
                bridge.parse_request(broken, self.config["machines"])
        parsed = bridge.parse_request(good, self.config["machines"])
        self.assertEqual(parsed["Reference"], REF)

    def test_operational_handoff_reaches_owner_with_contract_and_verified_delivery(self):
        receipt = self.worker.process(self.file, self.handoff())
        sent = self.posts()[0]["text"]
        self.assertTrue(sent.startswith(f"Operational handoff {REF}\nExisting record: {RECORD}\n"))
        self.assertIn("Next action: Fix and reply in this thread.", sent)
        self.assertIn("Repair the parser.\n\n---\nFactory Inbox close-out.", sent)
        self.assertIn("leaves this session open", sent)
        self.assertEqual(receipt["status"], "accepted")
        self.assertEqual(receipt["delivery"], "verified")
        self.assertEqual(receipt["acknowledgement"], "unverified")
        self.assertEqual(receipt["outcome"], "unverified")
        self.assertEqual((receipt["reference"], receipt["record"]), (REF, RECORD))

    def test_missing_reference_in_thread_is_reported_not_resent(self):
        with patch.object(self.worker, "delivered", return_value="not_found"):
            receipt = self.worker.process(self.file, self.handoff())
        self.assertEqual(receipt["delivery"], "not_found")
        self.assertEqual(len(self.posts()), 1)
        self.api.fail = "messages"
        self.assertEqual(self.worker.delivered(SID, "m4", REF), "unverified")

    def test_uncertain_handoff_is_reconciled_from_the_thread_without_resend(self):
        self.api.lose_post = True
        receipt = self.worker.process(self.file, self.handoff())
        self.assertEqual(receipt["status"], "accepted")
        self.assertEqual(receipt["delivery"], "verified")
        self.worker.process({**self.file, "id": "duplicate"}, self.handoff())
        self.assertEqual(len(self.posts()), 1)

    def test_uncertain_handoff_without_thread_evidence_stays_uncertain(self):
        self.api.lose_post = True
        with patch.object(self.worker, "delivered", return_value="not_found"):
            receipt = self.worker.process(self.file, self.handoff())
            self.worker.process({**self.file, "id": "duplicate"}, self.handoff())
        self.assertEqual(receipt["status"], "uncertain")
        self.assertEqual(len(self.posts()), 1)

    def test_reconciled_outcome_replaces_the_published_receipt(self):
        self.api.lose_post = True
        with patch.object(self.worker, "delivered", return_value="not_found"):
            self.worker.process(self.file, self.handoff())
        self.assertEqual(self.api.replaced, [])
        receipt = self.worker.process({**self.file, "id": "duplicate"}, self.handoff())
        self.assertEqual((receipt["status"], receipt["delivery"]), ("accepted", "verified"))
        self.assertEqual(self.api.published, ["test.json"])
        self.assertEqual(self.api.replaced, [("receipt", "accepted")])
        self.worker.process({**self.file, "id": "third"}, self.handoff())
        self.assertEqual(len(self.api.replaced), 1)
        self.assertEqual(len(self.posts()), 1)

    def test_operational_handoff_to_founder_facing_session_is_not_sent_and_says_where_to_go(self):
        self.config["founder_facing_sessions"] = [SID]
        bridge.save(self.settings(), {"archivedAt": "2026-11-09T00:00:00.000Z"})
        receipt = self.worker.process(self.file, self.handoff())
        self.assertEqual(self.api.calls, [])
        self.assertEqual(receipt["status"], "not_sent")
        self.assertEqual(receipt["requested_session_id"], SID)
        self.assertEqual(
            (receipt["reference"], receipt["record"], receipt["next_action"]),
            (REF, RECORD, "Fix and reply in this thread."),
        )
        self.assertIn("accountable owner", receipt["meaning"])
        self.assertEqual(self.api.published, ["test.json"])
        self.assertEqual(self.api.moved, ["source"])
        self.assertIn("archivedAt", json.loads(self.settings().read_text()))
        self.worker.process({**self.file, "id": "duplicate"}, self.handoff())
        self.assertEqual(self.api.calls, [])

    def test_unclassified_traffic_to_founder_facing_session_still_arrives_with_limitation(self):
        self.config["founder_facing_sessions"] = [SID]
        receipt = self.worker.process(self.file, self.request("test", SID))
        self.assertEqual(receipt["status"], "accepted")
        self.assertTrue(receipt["founder_facing"])
        self.assertIn("compatibility", receipt["limitation"])
        self.assertTrue(self.posts()[0]["text"].startswith("Do this\nand this.\n\n---\n"))

    def test_follow_up_to_a_live_session_touches_no_archive_state(self):
        bridge.save(self.settings(), {"model": "auto"})
        receipt = self.worker.process(self.file, self.request("follow", SID))
        self.assertIsNone(receipt["reopened_from_archive"])
        self.assertEqual(json.loads(self.settings().read_text()), {"model": "auto"})
        self.assertIsNone(bridge.reopen_session("77777777-8888-9999-aaaa-bbbbbbbbbbbb"))

    def test_archive_preserves_other_settings_and_creates_a_missing_file(self):
        bridge.save(self.settings(), {"model": "auto"})
        stamp = bridge.archive_session(SID, cwd=self.root)
        kept = json.loads(self.settings().read_text())
        self.assertEqual(kept["model"], "auto")
        self.assertEqual(kept["archivedAt"], stamp)
        fresh = "22222222-3333-4444-5555-666666666666"
        bridge.archive_session(fresh, cwd=self.root)
        self.assertTrue(json.loads(self.settings(fresh).read_text())["archivedAt"])


class ReadOnlyRetryTests(unittest.TestCase):
    def setUp(self):
        self.sleep = patch.object(bridge.time, "sleep")
        self.sleep.start()
        self.addCleanup(self.sleep.stop)

    def flaky(self, failures, error):
        calls = []

        def step():
            calls.append(1)
            if len(calls) <= failures:
                raise error
            return "listed"

        return step, calls

    def test_a_transient_read_is_repeated_within_the_bound(self):
        step, calls = self.flaky(2, bridge.Transient("HTTP 503; response body withheld."))
        self.assertEqual("listed", bridge.read_only_retry(step))
        self.assertEqual(3, len(calls))
        step, calls = self.flaky(5, bridge.Transient("HTTP 503; response body withheld."))
        with self.assertRaises(bridge.Transient):
            bridge.read_only_retry(step)
        self.assertEqual(len(bridge.RETRY_DELAYS) + 1, len(calls))

    def test_deterministic_failures_are_not_repeated(self):
        for error in [
            bridge.BridgeError("HTTP 403; response body withheld."),
            bridge.BridgeError("1Password runtime read failed; no credential output recorded."),
            bridge.TargetRejected("HTTP 404; response body withheld."),
            ValueError("bad JSON"),
        ]:
            with self.subTest(error=error):
                step, calls = self.flaky(1, error)
                with self.assertRaises(type(error)):
                    bridge.read_only_retry(step)
                self.assertEqual(1, len(calls))

    def test_http_classifies_only_transport_rate_limit_and_server_errors(self):
        # CI has neither requests nor google-auth installed; stand in for both.
        requests = types.ModuleType("requests")
        requests.RequestException = type("RequestException", (OSError,), {})
        requests.ConnectionError = type("ConnectionError", (requests.RequestException,), {})
        transport = types.ModuleType("google.auth.transport.requests")
        transport.Request = object
        modules = {
            "requests": requests,
            "google": types.ModuleType("google"),
            "google.auth": types.ModuleType("google.auth"),
            "google.auth.transport": types.ModuleType("google.auth.transport"),
            "google.auth.transport.requests": transport,
        }
        with patch.dict(sys.modules, modules):
            self.classify_http(requests)

    def classify_http(self, requests):
        class Response:
            def __init__(self, code):
                self.status_code = code

        http = object.__new__(bridge.Http)
        http.key = "k"
        for code, kind in [
            (500, bridge.Transient),
            (503, bridge.Transient),
            (429, bridge.Transient),
            (401, bridge.BridgeError),
            (403, bridge.BridgeError),
            (400, bridge.BridgeError),
            (404, bridge.TargetRejected),
        ]:
            with self.subTest(code=code):
                http.http = type("S", (), {"request": lambda *a, c=code, **k: Response(c)})()
                with self.assertRaises(kind) as caught:
                    http.call("GET", "https://example.invalid/")
                self.assertIs(kind, type(caught.exception))

        def lost(*args, **kwargs):
            raise requests.ConnectionError("reset")

        http.http = type("S", (), {"request": staticmethod(lost)})()
        with self.assertRaises(bridge.Transient):
            http.call("GET", "https://example.invalid/")

    def test_scan_repeats_the_listing_but_never_a_send(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config = {
                "state_path": str(root / "state"),
                "inbox_path": str(root),
                "inbox_id": "inbox",
                "done_id": "done",
                "receipts_id": "receipts",
                "machines": {"M4": {"computer_id": "m4", "cwd": "/workspace"}},
            }
            api = FakeAPI()
            listings = []

            def files(folder_id):
                listings.append(folder_id)
                if len(listings) == 1:
                    raise bridge.Transient("HTTP 502; response body withheld.")
                return []

            api.files = files
            bridge.Worker(config, api, root / "config.json").scan()
            self.assertEqual(["inbox", "inbox"], listings)
            self.assertEqual([], api.calls)

    def test_read_secret_timeout_is_transient_and_other_failures_are_not(self):
        import subprocess

        with patch.object(
            bridge.subprocess, "run", side_effect=subprocess.TimeoutExpired("op", 25)
        ):
            with self.assertRaises(bridge.Transient):
                bridge.read_secret("op://vault/item/field", "op")
        with patch.object(
            bridge.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "op")
        ):
            with self.assertRaises(bridge.BridgeError) as caught:
                bridge.read_secret("op://vault/item/field", "op")
            self.assertIs(bridge.BridgeError, type(caught.exception))


class TargetedRunTests(unittest.TestCase):
    """--request/--file: one named request, decoys untouched, every doubt refused before a send."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.inbox = self.root / "inbox"
        self.inbox.mkdir()
        self.config = {
            "state_path": str(self.root / "state"),
            "inbox_path": str(self.inbox),
            "inbox_id": "inbox",
            "done_id": "done",
            "receipts_id": "receipts",
            "founder_facing_sessions": ["77777777-2222-3333-4444-555555555555"],
            "machines": {"M4": {"computer_id": "m4", "cwd": "/workspace"}},
        }
        self.api = FakeAPI()
        self.api.read = []
        self.api.queries = []
        self.api.duplicates = {}
        self.api.docs = {}
        text = self.api.text
        self.api.text = lambda file: (self.api.read.append(file["id"]), text(file))[1]
        self.api.files = lambda folder: self.fail("targeted run listed the inbox")

        def named(folder, name):
            self.api.queries.append((folder, name))
            return [f for f in self.api.files_list if f["name"] == name] + self.api.duplicates.get(
                name, []
            )

        self.api.named = named
        self.api.metadata = lambda file_id: self.api.docs[file_id]
        self.worker = bridge.Worker(self.config, self.api, self.root / "config.json")
        self.home = patch.object(bridge.Path, "home", return_value=self.root / "home")
        self.home.start()
        self.addCleanup(self.home.stop)
        self.add("selected", "selected.txt", self.handoff("selected"))
        for n in range(3):
            self.add(f"decoy{n}", f"decoy{n}.txt", self.handoff(f"decoy{n}"))

    def handoff(self, rid, session=SID):
        return (
            f"Request: {rid}\nSession: {session}\nMac: M4\nHandoff: operational\n"
            f"Reference: {REF}\nRecord: {RECORD}\nNext-Action: Run once.\nPrompt:\nDo it.\n"
        )

    def add(self, file_id, name, text, mime="text/plain"):
        (self.inbox / name).write_text(text)
        self.api.files_list.append({"id": file_id, "name": name, "mimeType": mime})
        self.api.texts[file_id] = text

    def sends(self):
        return [p for m, p, _ in self.api.calls if m == "POST" and p.endswith("/messages")]

    def journals(self):
        folder = self.root / "state/journal"
        return sorted(p.name for p in folder.iterdir()) if folder.exists() else []

    def assert_untouched(self):
        self.assertEqual(self.sends(), [])
        self.assertEqual(self.api.published, [])
        self.assertEqual(self.api.moved, [])

    def test_exactly_one_send_and_receipt_with_decoys_untouched(self):
        receipt = self.worker.run_one("selected", "selected.txt")
        self.assertEqual(receipt["status"], "accepted")
        self.assertEqual(receipt["reference"], REF)
        self.assertEqual(len(self.sends()), 1)
        self.assertEqual(self.api.published, ["selected.json"])
        self.assertEqual(self.api.moved, ["selected"])
        self.assertEqual(self.api.read, ["selected"])
        self.assertEqual(self.api.queries, [("inbox", "selected.txt")])
        self.assertEqual(self.journals(), ["selected.json"])
        self.assertIn("--finish selected", self.api.thread[0])

    def test_repeat_is_refused_without_a_second_send(self):
        self.worker.run_one("selected", "selected.txt")
        with self.assertRaises(bridge.Refused):
            self.worker.run_one("selected", "selected.txt")
        self.assertEqual(len(self.sends()), 1)
        self.assertEqual(self.api.published, ["selected.json"])
        self.assertEqual(self.api.read, ["selected"])

    def test_scan_after_targeted_run_does_not_resend(self):
        self.worker.run_one("selected", "selected.txt")
        self.worker.process(self.api.files_list[0], self.api.texts["selected"])
        self.assertEqual(len(self.sends()), 1)
        self.assertEqual(self.api.published, ["selected.json"])

    def test_missing_file_is_refused(self):
        with self.assertRaises(bridge.Refused):
            self.worker.run_one("absent", "absent.txt")
        self.assert_untouched()
        self.assertEqual(self.api.read, [])

    def test_local_file_without_drive_copy_is_refused(self):
        (self.inbox / "local.txt").write_text(self.handoff("local"))
        with self.assertRaises(bridge.Refused):
            self.worker.run_one("local", "local.txt")
        self.assert_untouched()

    def test_duplicate_drive_names_are_refused(self):
        self.api.duplicates["selected.txt"] = [
            {"id": "copy", "name": "selected.txt", "mimeType": "text/plain"}
        ]
        with self.assertRaises(bridge.Refused):
            self.worker.run_one("selected", "selected.txt")
        self.assert_untouched()
        self.assertEqual(self.api.read, [])

    def test_mismatched_request_header_is_refused_without_journal(self):
        with self.assertRaises(bridge.Refused):
            self.worker.run_one("decoy0", "selected.txt")
        self.assert_untouched()
        self.assertEqual(self.journals(), [])

    def test_invalid_names_are_refused_before_any_read(self):
        for rid, name in (
            ("../selected", "selected.txt"),
            ("selected", "../inbox/selected.txt"),
            ("selected", "selected.md"),
        ):
            with self.assertRaises(bridge.Refused):
                self.worker.run_one(rid, name)
        self.assert_untouched()
        self.assertEqual(self.api.queries, [])

    def test_symlinked_file_is_refused(self):
        (self.inbox / "link.txt").symlink_to(self.inbox / "selected.txt")
        with self.assertRaises(bridge.Refused):
            self.worker.run_one("selected", "link.txt")
        self.assert_untouched()

    def test_doc_outside_inbox_is_refused_and_doc_in_inbox_runs(self):
        (self.inbox / "north.gdoc").write_text(json.dumps({"doc_id": "doc1"}))
        self.api.docs["doc1"] = {
            "id": "doc1",
            "name": "north",
            "mimeType": bridge.DOC,
            "parents": ["other"],
        }
        self.api.texts["doc1"] = self.handoff("north")
        with self.assertRaises(bridge.Refused):
            self.worker.run_one("north", "north.gdoc")
        self.assert_untouched()
        self.api.docs["doc1"]["parents"] = ["inbox"]
        self.assertEqual(self.worker.run_one("north", "north.gdoc")["status"], "accepted")
        self.assertEqual(len(self.sends()), 1)

    def test_founder_guard_still_applies(self):
        founder = "77777777-2222-3333-4444-555555555555"
        self.add("guarded", "guarded.txt", self.handoff("guarded", founder))
        receipt = self.worker.run_one("guarded", "guarded.txt")
        self.assertEqual(receipt["status"], "not_sent")
        self.assertEqual(self.sends(), [])

    def test_cli_prints_refusal_and_exits_2_without_sending(self):
        config = self.root / "config.json"
        config.write_text(json.dumps(self.config))
        argv = ["bridge.py", "--config", str(config), "--request", "absent", "--file", "absent.txt"]
        with (
            patch.object(sys, "argv", argv),
            patch.object(bridge, "Http", lambda c: self.api),
            patch("builtins.print") as printed,
        ):
            with self.assertRaises(SystemExit) as stop:
                bridge.main()
        self.assertEqual(stop.exception.code, 2)
        self.assertEqual(json.loads(printed.call_args[0][0])["status"], "refused")
        self.assert_untouched()

    def test_cli_runs_the_selected_request_once(self):
        config = self.root / "config.json"
        config.write_text(json.dumps(self.config))
        argv = [
            "bridge.py",
            "--config",
            str(config),
            "--request",
            "selected",
            "--file",
            "selected.txt",
        ]
        with (
            patch.object(sys, "argv", argv),
            patch.object(bridge, "Http", lambda c: self.api),
            patch("builtins.print") as printed,
        ):
            bridge.main()
        self.assertEqual(
            json.loads(printed.call_args[0][0]), {"request_id": "selected", "status": "accepted"}
        )
        self.assertEqual(len(self.sends()), 1)

    def test_unreadable_or_invalid_targets_are_refused(self):
        def gone(file_id):
            raise bridge.TargetRejected("Drive returned 404.")

        (self.inbox / "gone.gdoc").write_text(json.dumps({"doc_id": "gone"}))
        (self.inbox / "list.gdoc").write_text(json.dumps(["doc1"]))
        self.add("bad", "bad.txt", "Request: bad\nPrompt:\nNo headers.\n")
        self.api.metadata = gone
        for rid, name in (("gone", "gone.gdoc"), ("list", "list.gdoc"), ("bad", "bad.txt")):
            with self.assertRaises(bridge.Refused):
                self.worker.run_one(rid, name)
        self.assert_untouched()
        self.assertEqual(self.journals(), [])

    def test_cli_rejects_partial_targeting_flags(self):
        for extra in (
            ["--request", "selected"],
            ["--file", "selected.txt"],
            ["--request", "", "--file", ""],
            ["--request", "selected", "--file", ""],
            ["--request", "", "--file", "selected.txt"],
        ):
            with patch.object(sys, "argv", ["bridge.py", "--config", "x", *extra]):
                with self.assertRaises(SystemExit):
                    bridge.main()


if __name__ == "__main__":
    unittest.main()
