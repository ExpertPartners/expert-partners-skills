"""Synthetic existing-owner recovery through the normal and weekly entry points."""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from test_decision_log import Drive, ARCHIVE, BASE, HEAD, LOG, RULES, REVIEW
from test_decision_retention import Adapter, ACTOR, EVENT, DAY, NEW, OLD, TITLE, Receipts
import decision_log as dl


class Owner(Receipts):
    """Synthetic, already existing task record, reopened after process loss."""

    def __init__(self, path):
        self.path = path

    def read(self, key):
        return json.loads(self.path.read_text()).get(key)

    def replace(self, key, old, new):
        items = json.loads(self.path.read_text())
        assert items.get(key) == old
        items[key] = new
        self.path.write_text(json.dumps(items))


def submit(api, event=EVENT, **kwargs):
    return dl.capture(api, "active", api.revision, event, DAY, ACTOR, **kwargs)


class Recovery(unittest.TestCase):
    def test_existing_owner_required_and_checked_before_post(self):
        api = Adapter(TITLE + OLD)
        api.recovery = None
        with self.assertRaisesRegex(ValueError, "existing owner"):
            submit(api)
        api.recovery = Receipts()
        api.recovery.replace = lambda *_: None
        with self.assertRaisesRegex(RuntimeError, "receipt"):
            submit(api)
        self.assertFalse(api.writes)

    def test_backlog_high_water_and_retry_after_owner_resolution(self):
        api = Adapter(TITLE + OLD + "x" * (dl.OBSERVED_END - 34 - dl.units(TITLE + OLD)) + "\n")
        other = {**EVENT, "source": "Another receipt", "decision": "Another choice"}
        for event in [EVENT, other, EVENT]:
            with self.assertRaisesRegex(ValueError, "archive before capture"):
                submit(api, event)
        self.assertFalse(api.writes)
        self.assertEqual(len(api.recovery.items), 2)
        for item in api.recovery.items.values():
            self.assertEqual(item["state"], "local_hold")
            measure = item["capacity"]
            self.assertEqual(measure["native_end_index"], dl.OBSERVED_END - 32)
            self.assertTrue(measure["high_water"])
            self.assertGreater(measure["projected_end_index"], dl.OBSERVED_END)
            self.assertGreater(measure["export_units"], measure["native_units"])
        api.body["active"] = TITLE + OLD
        api.revision = "later"
        self.assertEqual(submit(api, check_only=True)["outcome"], "held_for_owner")
        self.assertFalse(api.writes)
        self.assertEqual(submit(api)["outcome"], "readback")
        self.assertEqual(submit(api)["outcome"], "verified_existing")
        self.assertEqual(len(api.writes), 1)
        self.assertEqual(
            sorted(i["state"] for i in api.recovery.items.values()), ["local_hold", "verified"]
        )

    def test_restart_after_commit_has_no_second_post(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "original"
            path.write_text(json.dumps({"peer": "preserve"}))

            class Interrupt(Adapter):
                def __call__(self, q):
                    reply = super().__call__(q)
                    if q["method"] == "POST":
                        raise SystemExit
                    return reply

            api = Interrupt(TITLE + OLD)
            with self.assertRaises(SystemExit):
                submit(api, recovery=Owner(path))
            key = dl.sha(dl.normalize(EVENT["source"]))
            self.assertEqual(Owner(path).read(key)["state"], "attempting")
            resumed = Adapter(api.body["active"])
            resumed.revision = api.revision
            self.assertEqual(submit(resumed, recovery=Owner(path))["outcome"], "verified_existing")
            self.assertFalse(resumed.writes)
            self.assertEqual(Owner(path).read(key)["state"], "verified")
            self.assertEqual(Owner(path).read("peer"), "preserve")

    def test_provider_failure_is_not_local_capacity_or_permission_to_retry(self):
        class Refuse(Adapter):
            def __call__(self, q):
                if q["method"] == "POST":
                    self.writes.append(q)
                    return {"status": 400, "response": "sensitive"}
                return super().__call__(q)

        api = Refuse(TITLE + OLD)
        with self.assertRaises(dl.Unconfirmed) as err:
            submit(api)
        self.assertEqual(err.exception.status, 400)
        receipt = next(iter(api.recovery.items.values()))
        self.assertEqual(receipt["provider_status"], 400)
        self.assertFalse(receipt["capacity"]["capacity_hold"])
        self.assertNotIn("sensitive", str(receipt))
        self.assertEqual(submit(api)["outcome"], "held_for_owner")
        self.assertEqual(len(api.writes), 1)

    def test_same_source_race_rechecks_complete_body(self):
        class Race(Adapter):
            def __call__(self, q):
                if q["method"] == "POST":
                    self.writes.append(q)
                    self.body["active"] = TITLE + NEW + OLD + "another author\n"
                    self.revision = "race"
                    return dict(status=409)
                return super().__call__(q)

        api = Race(TITLE + OLD)
        with self.assertRaises(dl.Unconfirmed):
            submit(api)
        self.assertEqual(submit(api)["outcome"], "verified_existing")
        self.assertEqual(len(api.writes), 1)
        with self.assertRaisesRegex(ValueError, "existing source"):
            submit(api, {**EVENT, "title": "Different"})

    def test_wrong_tab_stale_partial_duplicate_and_interleaving(self):
        api = Adapter()
        api.recovery.tab_id = "other"
        with self.assertRaisesRegex(ValueError, "changed tab"):
            submit(api)
        for body in [TITLE + NEW + NEW + OLD, TITLE + NEW + "interleaved\n" + OLD]:
            api = Adapter(body)
            self.assertEqual(submit(api)["outcome"], "needs_reconciliation")
            self.assertFalse(api.writes)
        api = Adapter(TITLE + OLD)
        with self.assertRaisesRegex(ValueError, "changed_during_read"):
            dl.capture(api, "active", "stale", EVENT, DAY, ACTOR)
        self.assertFalse(api.writes)
        self.assertEqual(next(iter(api.recovery.items.values()))["state"], "local_hold")

    def test_unsearchable_postimage_stays_pending(self):
        class Lag(Adapter):
            def __call__(self, q):
                if self.writes and "/export?" in q["url"] and self.unavailable:
                    return dict(status=200, response="comment only")
                return super().__call__(q)

        api = Lag(TITLE + OLD)
        api.unavailable = True
        with self.assertRaises(dl.Unconfirmed):
            submit(api)
        api.unavailable = False
        self.assertEqual(submit(api)["outcome"], "verified_existing")
        self.assertEqual(len(api.writes), 1)

    def test_weekly_cli_reports_capacity_through_displaced_title_and_edit(self):
        api = Drive()
        api.data[LOG] = HEAD + BASE.replace("Unchanged", "Edited") + "x" * dl.OBSERVED_END
        args = [
            "weekly",
            "--archive-id",
            ARCHIVE,
            "--archive-sha256",
            dl.sha(BASE),
            "--log-id",
            LOG,
            "--rulebook-id",
            RULES,
            "--review-id",
            REVIEW,
        ]
        stream = io.StringIO()
        with (
            patch.object(sys, "argv", args),
            patch.object(dl, "workspace_api", return_value=api),
            redirect_stdout(stream),
        ):
            self.assertEqual(dl.main(), 1)
        report = json.loads(stream.getvalue())
        self.assertFalse(report["complete"])
        self.assertEqual(report["live_mutations"], 0)
        self.assertTrue(report["capacity"]["high_water"])
        self.assertTrue(report["capacity"]["capacity_hold"])
        self.assertIn("preserve_source", report["next_action"])
        self.assertNotIn("Edited", stream.getvalue())
        self.assertEqual(len(report["versions"]), 4)
        self.assertTrue(all(q["method"] == "GET" for q in api.calls))

    def test_weekly_legacy_references_never_trigger_replay(self):
        api = Drive()
        refs = ["First", "Absent", "First"]
        args = (api, ARCHIVE, dl.sha(BASE), DAY, LOG, RULES, REVIEW)
        report = dl.weekly(*args, held_sources=refs)
        self.assertEqual(len(report["held_sources"]), 2)
        self.assertEqual(report["held_sources"][dl.sha("first")]["native_mentions"], 1)
        self.assertNotIn("Absent", json.dumps(report))
        with self.assertRaisesRegex(ValueError, "read-only"):
            dl.weekly(*args, retire=True, held_sources=refs)
        self.assertTrue(all(q["method"] == "GET" for q in api.calls))

    def test_unavailable_native_retains_only_pinned_export_signal(self):
        api = Drive()
        api.data[LOG] += "x" * dl.ACTIVE_LIMIT
        with patch.object(dl, "_native", side_effect=ValueError("private reason")):
            with self.assertRaises(dl.UnsafeInspection) as held:
                api.check()
            report = held.exception.report
            self.assertTrue(report["capacity"]["high_water"])
            self.assertIsNone(report["capacity"]["native_end_index"])
            self.assertEqual(report["capacity"]["export_units"], dl.units(api.data[LOG]))
            self.assertNotIn("private reason", json.dumps(report))
            api.calls.clear()
            api.changed = LOG
            with self.assertRaisesRegex(ValueError, "changed_during_read"):
                api.check()

    def test_source_prefixes_are_distinct(self):
        api = Adapter(TITLE + OLD.replace("item 2", "item 12"))
        self.assertEqual(
            submit(api, {**EVENT, "source": "Example meeting, item 1"})["outcome"], "readback"
        )
        self.assertEqual(len(api.writes), 1)

    def test_native_list_is_an_explicit_hold(self):
        class Lists(Adapter):
            def __call__(self, q):
                reply = super().__call__(q)
                d = json.loads(reply["response"])
                d["tabs"][0]["documentTab"]["body"]["content"][-1]["paragraph"]["bullet"] = {}
                return dict(status=200, response=json.dumps(d))

        api = Lists(TITLE + OLD)
        with self.assertRaisesRegex(dl.UnsupportedList, "list paragraph"):
            submit(api)
        self.assertFalse(api.writes)
        self.assertEqual(next(iter(api.recovery.items.values()))["reason"], "list_paragraph")

    def test_delayed_export_retries_reads_only(self):
        class Delayed(Adapter):
            refresh = 0

            def __call__(self, q):
                if self.writes and "/export?" in q["url"]:
                    self.refresh += 1
                    if self.refresh == 1:
                        return dict(status=200, response="old")
                return super().__call__(q)

        api = Delayed(TITLE + OLD)
        self.assertEqual(submit(api)["outcome"], "readback")
        self.assertEqual((api.refresh, len(api.writes)), (2, 1))
