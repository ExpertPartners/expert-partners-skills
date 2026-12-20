"""Synthetic links, locked provider reads and same-owner capture. No network."""

import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from datetime import timedelta
from unittest.mock import patch

from test_decision_retention import Adapter, DAY, EVENT, NEW, TITLE, native
from test_decision_recovery import submit
import decision_log as dl

BOUNDARY = (DAY - timedelta(days=30)).isoformat()
OLDER = (DAY - timedelta(days=31)).isoformat()
BODY = (
    TITLE
    + NEW
    + BOUNDARY
    + ". Exception survives\nSupersedes part only 🧭\n"
    + OLDER
    + ". Historical\n"
)
DOC = "preserved"
BASE = "https://docs.google.com/document/d/preserved/edit?tab=t.0#heading="
LINK = BASE + "h.one"
SECOND = BASE + "h.two"
ROW = DAY.isoformat() + ". Study costs\n"
NEXT = BOUNDARY + ". Keep exception\n"


def exported(text):
    return text[:-1].replace("\n", "\r\n")


def styled(fid, text, headings=None, links=None):
    doc = native(fid, text, "v1")
    rows = doc["tabs"][0]["documentTab"]["body"]["content"][1:]
    for i, h in (headings or {}).items():
        rows[i]["paragraph"]["paragraphStyle"] = {"headingId": h}
    for i, url in (links or {}).items():
        rows[i]["paragraph"]["elements"][0]["textRun"]["textStyle"] = {"link": {"url": url}}
    return doc


class Job(Adapter):
    def __init__(self):
        super().__init__(BODY)
        self.body.update(preserved=BODY, review="Sibling tab\n")
        self.original = styled(DOC, BODY, {1: "h.one", 5: "h.two"})
        self.draft = styled("review", ROW + NEXT, links={0: LINK, 1: SECOND})
        self.pin = [DOC, "1", dl.sha(exported(BODY))]
        self.requests = []
        self.move = False
        self.pinreads = 0

    def __call__(self, q):
        self.requests.append(q)
        assert q["method"] == "GET"
        url = q["url"]
        if url.startswith(dl.DRIVE):
            r = super().__call__(q)
            if "/export?" not in url and DOC + "?" in url:
                self.pinreads += 1
                if self.move and self.pinreads > 1:
                    r["response"] = json.dumps(dict(json.loads(r["response"]), version="2"))
            return r
        if DOC + "?" in url:
            return dict(status=200, response=json.dumps(self.original))
        if "review?" in url:
            d = native("review", "Sibling tab\n", "r2")
            self.draft["tabs"][0]["tabProperties"]["tabId"] = "t.review"
            d["tabs"] += self.draft["tabs"]
            return dict(status=200, response=json.dumps(d))
        return super().__call__(q)

    def check(self, **kw):
        return dl.weekly(
            self,
            "frozen",
            dl.sha(exported(BODY)),
            DAY,
            "active",
            "rules",
            "review",
            index_pin=self.pin,
            index_tab="t.review",
            **kw,
        )


class IndexTests(unittest.TestCase):
    def test_rolling_boundary_and_stable_read_only_plan(self):
        api = Job()
        first = api.check(index_details=True)
        r = first["index"]
        self.assertEqual(
            (r["matched_once"], r["older_review"], r["supersession_review"]), (2, 1, 1)
        )
        self.assertEqual(r["candidates"][0]["digest"], dl.sha(NEW))
        self.assertEqual(r["candidates"][0]["url"], LINK)
        self.assertEqual(
            r["candidates"][0]["native_range"], [1 + dl.units(TITLE), 1 + dl.units(TITLE + NEW)]
        )
        self.assertEqual(r["index_export_estimate"], dl.units(exported(ROW + NEXT)))
        self.assertEqual(api.check(index_details=True), first)
        self.assertFalse(r["cutover_authorized"])
        self.assertNotIn("Study costs", json.dumps(first))
        self.assertNotIn("candidates", api.check()["index"])
        for mode in ["preview", "retire"]:
            with self.assertRaises(ValueError):
                api.check(**{mode: True})

    def test_anchor_loss_wrong_date_wrong_tab_and_duplicates(self):
        for url in [
            LINK + "-missing",
            LINK.replace("t.0", "t.1"),
            LINK.replace(DOC, "other"),
            SECOND,
            LINK.replace("docs.google.com", "elsewhere.example"),
        ]:
            api = Job()
            api.draft = styled("review", ROW + NEXT, links={0: url, 1: SECOND})
            r = api.check()["index"]
            self.assertEqual((r["missing"], r["row_exceptions"]), (1, 1))
        api = Job()
        api.draft = styled("review", ROW + ROW + NEXT, links={0: LINK, 1: LINK, 2: SECOND})
        r = api.check()["index"]
        self.assertEqual((r["duplicate_targets"], r["matched_once"]), (1, 1))
        api.draft = styled("review", ROW + NEXT)
        self.assertEqual(api.check()["index"]["missing"], 2)

    def test_stale_lock_pin_tab_and_incomplete_original(self):
        for failure in ("lock", "digest", "move", "tab", "body", "duplicate"):
            api = Job()
            if failure == "lock":
                api.locked = False
            if failure == "digest":
                api.pin[2] = "0" * 64
            if failure == "move":
                api.move = True
            if failure == "tab":
                api.draft["tabs"][0]["childTabs"] = [{"tabProperties": {"tabId": "child"}}]
            if failure == "body":
                api.original = styled(DOC, BODY + "more\n")
            if failure == "duplicate":
                api.original = styled(DOC, BODY, {1: "h.one", 5: "h.one"})
            result = api.check()
            self.assertFalse(result["complete"], failure)
            self.assertEqual(result["index"]["error"], "verify_locked_source_and_index_tab")
            self.assertIn("capacity", result)
        api = Job()
        api.changed = True
        with self.assertRaisesRegex(ValueError, "changed_during_read"):
            api.check()

    def test_interleaved_delta_and_superseding_clause_preserved(self):
        api = Job()
        api.body["active"] = BODY.replace("Decision. ", "Other author\nDecision. ").replace(
            "Historical", "Revised"
        )
        r = api.check()["index"]
        self.assertEqual(r["source_delta_count"], 2)
        self.assertEqual(r["next_action"], "review_delta_with_source_owner")
        self.assertFalse(r["cutover_authorized"])
        self.assertIn("Other author", api.body["active"])

    def test_nonstandard_dated_passage_and_missing_anchor(self):
        api = Job()
        text = BODY + DAY.isoformat() + " planning clarification\n"
        api.original = styled(DOC, text, {1: "h.one", 5: "h.two"})
        api.body[DOC] = text
        api.pin[2] = dl.sha(exported(text))
        r = api.check(index_details=True)["index"]
        self.assertEqual((r["boundary_review"], r["missing"]), (1, 1))
        self.assertEqual(r["candidates"][-1]["action"], "restore_anchor")

    def test_index_mode_keeps_existing_receipt_and_never_writes(self):
        api = Job()
        api.body["active"] = TITLE + NEXT
        api.recovery.index_pin = api.pin
        result = submit(api)
        self.assertEqual(result["index"]["url"], LINK)
        self.assertEqual(result["index"]["action"], "review_link")
        self.assertEqual(submit(api, check_only=True), result)
        held = api.recovery.read(dl.sha(dl.normalize(EVENT["source"])))
        self.assertEqual(held["state"], "needs_reconciliation")
        self.assertEqual(held["entry"], NEW)
        self.assertEqual(held["index"]["source_sha256"], dl.sha(NEW))
        self.assertEqual(
            submit(api, {**EVENT, "source": "elsewhere"})["index"]["action"],
            "preserve_original_with_owner",
        )
        self.assertEqual(len(api.recovery.items), 2)
        api.locked = False
        with self.assertRaises(ValueError):
            submit(api)
        self.assertEqual(api.recovery.read(dl.sha(dl.normalize(EVENT["source"]))), held)

    def test_weekly_cli_index_and_failed_lock(self):
        api = Job()
        args = [
            "weekly",
            "--archive-id",
            "frozen",
            "--archive-sha256",
            api.pin[2],
            "--log-id",
            "active",
            "--rulebook-id",
            "rules",
            "--review-id",
            "review",
            "--index-source",
            *api.pin,
            "--index-tab",
            "t.review",
        ]
        for locked in [True, False]:
            api.locked = locked
            stream = io.StringIO()
            with (
                patch.object(sys, "argv", args),
                patch.object(dl, "workspace_api", return_value=api),
                patch.object(dl, "datetime") as time,
                redirect_stdout(stream),
            ):
                time.now.return_value.date.return_value = DAY
                self.assertEqual(dl.main(), 0 if locked else 1)
            report = json.loads(stream.getvalue())
            self.assertFalse(report["index"]["cutover_authorized"])
            self.assertEqual(report["live_mutations"], 0)

    def test_changed_link_span_and_unchanged_words(self):
        api = Job()
        api.original = styled(
            DOC, BODY, {1: "h.one", 5: "h.two"}, {2: "https://example.test/reference"}
        )
        report = api.check()["index"]
        self.assertEqual(report["source_delta_count"], 0)
        self.assertFalse(report["original_links_match"])
        self.assertEqual(report["next_action"], "review_original_link_changes")

    def test_hold_vanilla_writer_on_linked_live_entries(self):
        class Linked(Job):
            def __call__(self, q):
                if "/documents/active?" in q["url"]:
                    return dict(
                        status=200,
                        response=json.dumps(styled("active", TITLE + ROW, links={1: LINK})),
                    )
                return super().__call__(q)

        api = Linked()
        api.body["active"] = TITLE + ROW
        with self.assertRaisesRegex(ValueError, "index binding"):
            submit(api)
        api.recovery.index_pin = api.pin
        proposal = submit(api)["index"]
        self.assertEqual((proposal["action"], proposal["link_count"]), ("reconcile_existing", 1))
        self.assertFalse(api.writes)

    def test_changed_sections_are_flagged_at_exact_locations(self):
        api = Job()
        api.body["active"] = BODY.replace("part only", "part A only").replace(
            "Historical", "Historical original"
        )
        r = api.check(index_details=True)["index"]
        self.assertEqual(r["changed_recent"], 1)
        self.assertEqual(len(r["older_changes"]), 1)
        self.assertEqual(
            [s["action"] for s in r["candidates"]], ["keep_link", "review_changed_source"]
        )

    def test_changed_summary_changes_only_its_own_receipt(self):
        api = Job()
        a = api.check(index_details=True)["index"]
        api.draft = styled(
            "review", ROW.replace("costs", "pricing") + NEXT, links={0: LINK, 1: SECOND}
        )
        b = api.check(index_details=True)["index"]
        self.assertNotEqual(a["coverage_sha256"], b["coverage_sha256"])
        self.assertEqual(a["candidates"][1], b["candidates"][1])
        self.assertEqual(a["candidates"][0]["digest"], b["candidates"][0]["digest"])

    def test_stale_read_discloses_only_which_source_changed(self):
        api = Job()
        api.changed = True
        with self.assertRaises(dl.VersionDrift) as conflict:
            api.check()
        self.assertIn("live", conflict.exception.labels)
        self.assertNotIn("preserved", conflict.exception.labels)

    def test_embedded_source_and_same_day_clarification_are_additional_pointers(self):
        api = Job()
        text = (
            TITLE + "December 14, 2026. Preserve all clauses\n"
            "December 14 clarification. Preserve this, too\n"
            "A reference to December 14, 2026. Background only\n"
            "Before 🧭insertionDecember 14, 2026. An independent decision\n"
            "Keep the original continuation.\n"
        )
        api.original = styled(DOC, text, {1: "h.one", 2: "h.two", 3: "h.ref", 4: "h.three"})
        api.body[DOC] = api.body["active"] = text
        api.pin[2] = dl.sha(exported(text))
        api.draft = styled(
            "review",
            "December 14, 2026  •  Review copy  •  3 linked entries\nOriginal\nMonday, December 14\n"
            + ROW * 3,
            {2: "h.group"},
            {1: BASE.split("#")[0], 3: LINK, 4: SECOND, 5: BASE + "h.three"},
        )
        r = api.check(index_details=True)["index"]
        self.assertEqual((r["matched_once"], r["row_exceptions"]), (3, 0))
        self.assertEqual(r["interleaved_review"], 2)
        parent, short, embedded = r["candidates"]
        self.assertEqual(parent["digest"], dl.sha(text[len(TITLE) :]))
        self.assertEqual(short["context_range"], parent["native_range"])
        self.assertEqual(
            embedded["marker_index"], 1 + dl.units(text[: text.index("December 14, 2026. An")])
        )
        self.assertEqual(embedded["action"], "review_boundary")
        api.draft = styled("review", ROW, links={0: LINK})
        self.assertEqual(api.check()["index"]["missing"], 2)

    def test_live_receipt_without_frozen_original_is_never_reproposed(self):
        api = Job()
        api.recovery.index_pin = api.pin
        event = {**EVENT, "source": "Another team item"}
        api.body["active"] = TITLE + dl.entry_text(event, DAY, EVENT["founder"])
        result = submit(api, event)
        self.assertEqual(result["index"], {"action": "reconcile_existing"})
        self.assertEqual(result["live_mutations"], 0)
        self.assertFalse(api.writes)

    def test_multiline_policy_citation_does_not_block_capture(self):
        class Policy(Adapter):
            def __call__(self, q):
                reply = super().__call__(q)
                if "/documents/active?" in q["url"]:
                    d = json.loads(reply["response"])
                    rows = d["tabs"][0]["documentTab"]["body"]["content"]
                    rows[-2]["paragraph"]["elements"][0]["textRun"]["textStyle"] = {
                        "link": {"url": LINK}
                    }
                    reply["response"] = json.dumps(d)
                return reply

        api = Policy(TITLE + NEXT + "Supporting policy text.\n")
        self.assertEqual(submit(api)["outcome"], "readback")
        self.assertEqual(len(api.writes), 1)

    def test_link_projection_survives_front_insert_but_detects_a_changed_target(self):
        before = styled(DOC, BODY, links={2: LINK})["tabs"][0]
        after = styled("active", TITLE + ROW + BODY[len(TITLE) :], links={3: LINK})["tabs"][0]
        self.assertEqual(dl._compare_links(before, after), (1, True))
        after["documentTab"]["body"]["content"][4]["paragraph"]["elements"][0]["textRun"][
            "textStyle"
        ]["link"]["url"] = SECOND
        self.assertEqual(dl._compare_links(before, after), (1, False))

    def test_malformed_owner_binding_holds_original(self):
        for pin in ([], (), "", ["x", "2", None], "abc"):
            api = Job()
            api.recovery.index_pin = pin
            with self.assertRaisesRegex(ValueError, "owner index pin"):
                submit(api)
            item = api.recovery.read(dl.sha(dl.normalize(EVENT["source"])))
            self.assertEqual((item["entry"], item["state"]), (NEW, "local_hold"))
            self.assertFalse(api.writes)
