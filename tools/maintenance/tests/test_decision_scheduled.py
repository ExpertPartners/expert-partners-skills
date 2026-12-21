"""Scheduled caller and provenance checks with synthetic inputs and no live transport."""

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_decision_index import BODY, DOC, Job, exported
import decision_log as dl

SUNDAY = date(2026, 12, 13)
DAY = SUNDAY.isoformat()
LOCATION = ("folder", "parent", "drive")


class Located(Job):
    moved = False
    visits = 0

    def __call__(self, q):
        if "parents,driveId" not in q["url"]:
            return super().__call__(q)
        self.assert_read(q)
        key = q["url"].split("?")[0].split("/")[-1]
        parent = dict(zip((DOC, *LOCATION), LOCATION))[key]
        self.visits += 1
        data = dict(
            id=key,
            parents=[parent],
            driveId="drive",
            trashed=False,
            version="2" if self.moved and self.visits > 3 else "1",
            mimeType="application/vnd.google-apps." + ("document" if key == DOC else "folder"),
        )
        return dict(status=200, response=json.dumps(data))

    @staticmethod
    def assert_read(q):
        assert q["method"] == "GET"


class Evidence(unittest.TestCase):
    def test_mismatch_is_specific_without_reading_unpinned_text(self):
        api = Job()
        api.pin[1] = "2"
        r = api.check()
        i = r["index"]
        self.assertEqual(
            (i["reason"], i["expected_version"], i["observed_version"]),
            ("archive_file_version_changed", "2", "1"),
        )
        self.assertFalse(i["cutover_authorized"])
        self.assertFalse(r["complete"])
        self.assertFalse(any(DOC + "/export" in q["url"] for q in api.requests))
        api.locked = False
        self.assertEqual(api.check()["index"]["reason"], "archive_identity_or_lock_changed")

    def test_both_paragraphs_stay_held_even_after_matching(self):
        api = Located()
        before = BODY.splitlines()[2]
        after = "A replacement with another exception"
        api.body["active"] = BODY.replace(before, after)
        pins = ("3", dl.sha(before), dl.sha(after))
        report = api.check(held_paragraph=pins, snapshot_location=LOCATION)
        index = report["index"]
        self.assertTrue(index["snapshot_location_verified"])
        self.assertFalse(index["continuing_custody_verified"])
        self.assertFalse(report["complete"])
        self.assertEqual(index["error"], "unresolved_replacement")
        self.assertTrue(index["replacement"]["locked_matches"])
        self.assertTrue(index["replacement"]["live_matches"])
        self.assertNotIn(after, json.dumps(report))
        api.body["active"] = BODY
        self.assertEqual(
            api.check(held_paragraph=pins)["index"]["reason"], "held_paragraph_changed"
        )
        api.pin[1] = "9"
        r = api.check(held_paragraph=pins)["index"]
        self.assertIsNone(r["replacement"]["locked_matches"])
        self.assertFalse(r["replacement"]["live_matches"])

    def test_new_capture_moves_the_replacement_and_duplicates_remain_ambiguous(self):
        api = Job()
        before = BODY.splitlines()[2]
        after = "Replacement with an exception"
        pins = ("3", dl.sha(before), dl.sha(after))
        prefix = "2026-12-13. Separate decision\nNew information\n"
        api.body["active"] = BODY.replace(before, after).replace("\n", "\n" + prefix, 1)
        r = api.check(held_paragraph=pins)["index"]
        self.assertTrue(r["replacement"]["live_matches"])
        self.assertEqual(r["replacement"]["live_paragraph"], 5)
        self.assertEqual(r["error"], "unresolved_replacement")
        api.body["active"] += after + "\n"
        r = api.check(held_paragraph=pins)["index"]
        self.assertFalse(r["replacement"]["live_matches"])
        self.assertEqual(r["replacement"]["live_occurrences"], 2)
        self.assertIsNone(r["replacement"]["live_paragraph"])
        self.assertEqual(r["reason"], "held_paragraph_changed")
        self.assertIn("coverage_sha256", r)
        self.assertFalse(r["cutover_authorized"])

    def test_changed_ancestry_never_confers_authority(self):
        api = Located()
        api.moved = True
        report = api.check(snapshot_location=LOCATION)
        self.assertEqual(report["index"]["reason"], "snapshot_location_changed")
        self.assertFalse(report["complete"])
        self.assertFalse(report["index"]["snapshot_location_verified"])

    def test_cli_scheduled_held_without_binding(self):
        api = Job()
        api.pin[1] = "2"
        args = [
            "script",
            "--archive-id",
            "frozen",
            "--archive-sha256",
            dl.sha(exported(BODY)),
            "--log-id",
            "active",
            "--review-id",
            "review",
            "--rulebook-id",
            "rules",
            "--index-source",
            *api.pin,
            "--index-tab",
            "t.review",
            "--scheduled-date",
            DAY,
        ]
        out = io.StringIO()
        with (
            patch.object(sys, "argv", args),
            patch.object(dl, "workspace_api", return_value=api),
            patch.object(dl, "datetime") as clock,
            redirect_stdout(out),
        ):
            clock.now.return_value.date.return_value = SUNDAY
            self.assertEqual(dl.main(), 1)
        report = json.loads(out.getvalue())
        self.assertFalse(report["notification"]["attempted"])
        self.assertEqual(report["notification"]["state"], "unbound")
        self.assertEqual(report["maintenance_status"], "unresolved")
        self.assertEqual(report["live_mutations"], 0)

    def test_success_silent_and_manual_failures_never_submit(self):
        with patch.object(dl, "_notice") as notify, redirect_stdout(io.StringIO()):
            self.assertEqual(
                dl._finish(
                    dict(
                        versions=dict.fromkeys(("live", "archive", "rulebook", "review"), "1"),
                        review_mentions_live_digest=True,
                        live_mutations=0,
                        capacity=dict(export_matches_body=True),
                        index=dict(original_links_match=True, matched_once=1, recent_candidates=1),
                    ),
                    DAY,
                    None,
                    SUNDAY,
                ),
                0,
            )
            self.assertEqual(dl._finish(dict(complete=False), None, None, SUNDAY), 1)
            notify.assert_not_called()


class Notice(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        f = Path(tmp.name).resolve() / "factory_hook.py"
        f.write_text("synthetic")
        self.client = (f, dl.sha("synthetic"))
        self.calls = []

    def invoke(self, *responses):
        replies = iter(responses)

        def run(args, **kw):
            self.calls.append(args[4:])
            step = next(replies)
            if isinstance(step, Exception):
                raise step
            state, handle, incident = step
            return SimpleNamespace(
                returncode=int(state not in ("accepted", "delivered")),
                stdout=json.dumps(
                    dict(
                        incident=incident or "weekly-maintenance:" + DAY,
                        state=state,
                        provider_id=handle,
                    )
                ),
            )

        return dl._notice(DAY, SUNDAY, self.client, run=run)

    def test_real_subprocess_with_offline_private_fixture(self):
        fixture = """import sys, json
mode, day, *extra = sys.argv[1:]
assert mode in ('--maintenance-status','--maintenance-result')
assert extra == (['1'] if mode == '--maintenance-result' else [])
state = "rejected" if mode == '--maintenance-status' else "submitted"
print(json.dumps(dict(incident='weekly-maintenance:'+day,state=state,provider_id=None)))
sys.exit(1)
"""
        path = self.client[0]
        path.write_text(fixture)
        r = dl._notice(DAY, SUNDAY, (path, dl.sha(fixture)))
        self.assertTrue(r["attempted"])
        self.assertEqual(r["state"], "submitted")
        self.assertFalse(r["confirmed"])

    def test_status_first_and_confirmed_receipt_only(self):
        r = self.invoke(
            ("unknown", None, None), ("accepted", "sample", None), ("delivered", "sample", None)
        )
        self.assertTrue(r["confirmed"])
        self.assertEqual(
            self.calls,
            [
                ["--maintenance-status", DAY],
                ["--maintenance-result", DAY, "1"],
                ["--maintenance-status", DAY],
            ],
        )
        self.assertNotIn("sample", json.dumps(r))

    def test_lost_effect_does_not_resubmit_on_restart(self):
        r = self.invoke(("unknown", None, None), TimeoutError("sensitive"))
        self.assertEqual(r["state"], "uncertain")
        for state in ("submitted", "uncertain", "accepted", "delivered"):
            r = self.invoke((state, "sample" if state in ("accepted", "delivered") else None, None))
            self.assertFalse(r["attempted"])
        self.assertEqual(sum(c[0] == "--maintenance-result" for c in self.calls), 1)

    def test_same_incident_retry_only_after_rejection(self):
        r = self.invoke(
            ("rejected", None, None), ("accepted", "sample", None), ("delivered", "other", None)
        )
        self.assertEqual(r["state"], "accepted")
        self.assertFalse(r["confirmed"])
        self.assertEqual(self.calls[1], ["--maintenance-result", DAY, "1"])

    def test_stale_wrong_incident_wrong_client_and_bad_receipts_are_silent(self):
        self.assertFalse(dl._notice("2026-12-06", SUNDAY, self.client)["attempted"])
        for response in (("unknown", None, "other"), ("delivered", None, None), TimeoutError()):
            self.assertEqual(self.invoke(response)["state"], "unavailable")
        self.client[0].write_text("unverified")
        self.assertEqual(self.invoke()["state"], "unavailable")
        self.assertEqual(len(self.calls), 3)
