"""Isolated tests for the existing Decision Log maintenance adapter."""

import sys
import json
from datetime import date, timedelta
from pathlib import Path
import unittest
from copy import deepcopy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import decision_log as dl

DAY = date(2026, 12, 14)
TITLE = "Decision Log\n"
ACTOR = "Example Founder"
EVENT = dict(
    kind="founder_decision",
    consequential=True,
    visibility="company",
    founder=ACTOR,
    date=DAY.isoformat(),
    title="Planning assumptions",
    decision="Study the costs 🧭",
    scope="Planning only",
    source="Example meeting, item 8",
)
NEW = dl.entry_text(EVENT, DAY, ACTOR)
OLD_EVENT = {
    **EVENT,
    "date": (DAY - timedelta(days=31)).isoformat(),
    "source": "Example meeting, item 2",
    "decision": "Preserve originals",
}
OLD = dl.entry_text(OLD_EVENT, DAY - timedelta(days=31), ACTOR)
RULE = " ".join(OLD.splitlines()) + " https://docs.google.com/document/d/frozen/edit\n"


def native(fid, text, rev):
    parts = [{"endIndex": 1, "sectionBreak": {}}]
    n = 1
    for row in text.splitlines(keepends=True):
        end = n + dl.units(row)
        parts.append(
            dict(
                startIndex=n, endIndex=end, paragraph={"elements": [{"textRun": {"content": row}}]}
            )
        )
        n = end
    return dict(
        documentId=fid,
        revisionId=rev,
        tabs=[dict(tabProperties=dict(tabId="t.0"), documentTab=dict(body=dict(content=parts)))],
    )


class Receipts:
    document_id = "active"
    tab_id = "t.0"

    def __init__(self):
        self.items = {}

    def read(self, key):
        return deepcopy(self.items.get(key))

    def replace(self, key, old, new):
        assert self.read(key) == old
        self.items[key] = deepcopy(new)


class Adapter:
    def __init__(self, body=TITLE + NEW + OLD, rule=RULE):
        self.body = {"active": body, "frozen": body, "rules": rule}
        self.pins = {k: dict(version="1", native_sha256=dl.sha(v)) for k, v in self.body.items()}
        self.recovery = Receipts()
        self.locked = True
        self.revision = "v1"
        self.writes = []
        self.lost = False
        self.refuse = False
        self.unreadable = False
        self.changed = False
        self.count = 0

    def __call__(self, q):
        url = q["url"]
        fid = url.split("?")[0].split("/")[-1].split(":")[0]
        if "/export?" in url:
            assert q["method"] == "GET"
            text = self.body[url.split("/export")[0].split("/")[-1]]
            return dict(status=200, response=text[:-1].replace("\n", "\r\n"))
        if q["method"] == "POST":
            assert fid == "active" and url.endswith(":batchUpdate")
            self.writes.append(q)
            body = q["body"]
            assert body["writeControl"] == dict(requiredRevisionId=self.revision)
            if self.refuse:
                return dict(status=409)
            for op in body["requests"]:
                raw = self.body[fid].encode("utf-16-le")
                if "deleteContentRange" in op:
                    r = op["deleteContentRange"]["range"]
                    assert r["tabId"] == "t.0"
                    a, b = r["startIndex"] - 1, r["endIndex"] - 1
                    assert b < dl.units(self.body[fid])
                    raw = raw[: 2 * a] + raw[2 * b :]
                else:
                    v = op["insertText"]
                    assert v["location"]["tabId"] == "t.0"
                    a = v["location"]["index"] - 1
                    raw = raw[: 2 * a] + v["text"].encode("utf-16-le") + raw[2 * a :]
                self.body[fid] = raw.decode("utf-16-le")
            self.revision = "v2"
            if self.lost:
                raise TimeoutError()
            data = dict(writeControl={"requiredRevisionId": "v2"})
        elif url.startswith(dl.DRIVE):
            self.count += 1
            version = "2" if self.changed and self.count > 3 else "1"
            data = dict(
                id=fid,
                trashed=False,
                mimeType="application/vnd.google-apps.document",
                version=version,
                contentRestrictions=[{"readOnly": self.locked}],
            )
        else:
            if self.unreadable and self.writes:
                return dict(status=503)
            data = native(fid, self.body[fid], self.revision)
            if fid == "frozen":
                del data["revisionId"]
        return dict(status=200, response=json.dumps(data))

    def rotate(self, apply=True):
        return dl.retire_preserved(self, "active", "frozen", "rules", self.pins, DAY, apply=apply)


class Safety(unittest.TestCase):
    def test_ordinary_capture_and_duplicate(self):
        api = Adapter(TITLE + OLD)
        self.assertEqual(dl.capture(api, "active", "v1", EVENT, DAY, ACTOR)["outcome"], "readback")
        self.assertEqual(api.body["active"], TITLE + NEW + OLD)
        variant = {**EVENT, "source": "Another mention", "decision": "study   the costs 🧭"}
        self.assertEqual(dl.capture(api, "active", "v2", variant, DAY, ACTOR)["live_mutations"], 0)
        self.assertEqual(len(api.writes), 1)

    def test_displaced_title_cannot_be_used_for_capture_or_retirement(self):
        api = Adapter(NEW + TITLE + OLD)
        with self.assertRaisesRegex(ValueError, "invalid body"):
            dl.capture(api, "active", "v1", EVENT, DAY, ACTOR)
        with self.assertRaisesRegex(ValueError, "invalid body"):
            api.rotate()
        self.assertEqual(api.body["active"], NEW + TITLE + OLD)
        self.assertFalse(api.writes)

    def test_capture_preserves_intro_and_keeps_entry_separate(self):
        intro = TITLE + "Read related decisions. 🧭\nReference to the archive.\n"
        api = Adapter(intro + OLD)
        dl.capture(api, "active", "v1", EVENT, DAY, ACTOR)
        self.assertEqual(api.body["active"], intro + NEW + OLD)
        self.assertEqual(dl.frames(api.body["active"])[0][1:], (len(intro), len(intro + NEW)))
        self.assertEqual(dl.capture(api, "active", "v2", EVENT, DAY, ACTOR)["live_mutations"], 0)
        self.assertEqual(len(api.writes), 1)

    def test_capture_limits_actual_export_at_exact_boundary(self):
        def exported(text):
            return dl.units(text[:-1].replace("\n", "\r\n"))

        size = dl.ACTIVE_LIMIT - exported(TITLE + NEW + OLD + "\n")
        at_limit = TITLE + OLD + "a" * size + "\n"
        api = Adapter(at_limit)
        dl.capture(api, "active", "v1", EVENT, DAY, ACTOR)
        self.assertEqual(exported(api.body["active"]), dl.ACTIVE_LIMIT)
        api = Adapter(at_limit[:-1] + "a\n")
        with self.assertRaisesRegex(ValueError, "archive before capture"):
            dl.capture(api, "active", "v1", EVENT, DAY, ACTOR)
        self.assertFalse(api.writes)

    def test_non_decisions_do_not_write(self):
        for changes in [
            dict(visibility="private"),
            dict(kind="receipt"),
            dict(consequential=False),
            dict(founder="Different"),
            dict(title="Status update"),
            dict(decision="Test results passed"),
            dict(source="bad\ninjection"),
            dict(date="2026-12-15"),
            dict(date="2026-11-13"),
            dict(scope=""),
            dict(title="Receipt from build"),
        ]:
            api = Adapter(TITLE + OLD)
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                dl.capture(api, "active", "v1", {**EVENT, **changes}, DAY, ACTOR)
            self.assertFalse(api.writes)

    def test_conflicts_and_size(self):
        api = Adapter()
        for event in [
            {**EVENT, "decision": "Different choice"},
            {**EVENT, "supersedes": "Unrelated scope"},
        ]:
            with self.assertRaises(ValueError):
                dl.capture(api, "active", "v1", event, DAY, ACTOR)
        with self.assertRaises(ValueError):
            dl.capture(api, "active", "old", EVENT, DAY, ACTOR)
        api = Adapter(TITLE + OLD + "x" * 150000 + "\n")
        with self.assertRaisesRegex(ValueError, "archive before capture"):
            dl.capture(api, "active", "v1", EVENT, DAY, ACTOR)
        self.assertFalse(api.writes)

    def test_unknown_write_never_replayed(self):
        for disposition in ("lost", "refuse", "unreadable"):
            api = Adapter(TITLE + OLD)
            setattr(api, disposition, True)
            if disposition == "lost":
                self.assertEqual(
                    dl.capture(api, "active", "v1", EVENT, DAY, ACTOR)["outcome"], "reconciled"
                )
            else:
                with self.assertRaisesRegex(RuntimeError, "reconcile"):
                    dl.capture(api, "active", "v1", EVENT, DAY, ACTOR)
            self.assertEqual(len(api.writes), 1)

    def test_exact_authority_age_and_archive(self):
        api = Adapter()
        self.assertEqual(api.rotate(False), dict(eligible=1, live_mutations=0))
        self.assertFalse(api.writes)
        self.assertEqual(api.rotate()["live_mutations"], 1)
        self.assertEqual(api.body, dict(active=TITLE + NEW, frozen=TITLE + NEW + OLD, rules=RULE))
        self.assertEqual(len(api.writes), 1)

    def test_preserve_unknown_and_partial(self):
        for rule in [
            "other text\n",
            RULE.replace("Planning only", "Shorter"),
            RULE.replace("frozen", "wrong"),
        ]:
            api = Adapter(rule=rule)
            self.assertEqual(api.rotate()["live_mutations"], 0)
        api = Adapter(TITLE + NEW + OLD + "An interleaved exception.\n")
        self.assertEqual(api.rotate()["live_mutations"], 0)
        with self.assertRaisesRegex(ValueError, "no dated entry"):
            Adapter(TITLE + OLD).rotate()

    def test_archive_and_concurrency(self):
        for change in ("changed", "locked", "body", "digest"):
            api = Adapter()
            if change == "changed":
                api.changed = True
            if change == "locked":
                api.locked = False
            if change == "body":
                api.body["frozen"] = TITLE + NEW
                api.pins["frozen"]["native_sha256"] = dl.sha(api.body["frozen"])
            if change == "digest":
                api.pins["rules"]["native_sha256"] = "0" * 64
            with self.assertRaises(ValueError):
                api.rotate()
            self.assertFalse(api.writes)

    def test_keeps_dates_in_source_order_and_combines_adjacent_removals(self):
        another = OLD.replace("originals", "other material")
        pointer = RULE.replace("originals", "other material")
        api = Adapter(TITLE + OLD + another + NEW + OLD, RULE + pointer)
        api.rotate()
        self.assertEqual(api.body["active"], TITLE + NEW)
        self.assertEqual(len(api.writes[0]["body"]["requests"]), 2)

    def test_scope_and_boundary(self):
        recent = OLD.replace("2026-11-13", "2026-11-14")
        r = dl.retention(TITLE + OLD + NEW + recent + OLD, DAY)
        self.assertEqual(
            (r["older_sections"], r["recent_sections"], r["exact_duplicate_candidates"]), (2, 2, 1)
        )
        self.assertNotIn("originals", json.dumps(r))
        api = Adapter(TITLE + NEW + recent, RULE.replace("2026-11-13", "2026-11-14"))
        self.assertEqual(api.rotate()["live_mutations"], 0)
        self.assertFalse(api.writes)

    def test_unsupported_body(self):
        d = native("active", TITLE + NEW, "v1")
        for mod in ("nested", "table", "revision", "gap", "suggestion"):
            m = deepcopy(d)
            tab = m["tabs"][0]
            p = tab["documentTab"]["body"]["content"][1]
            if mod == "nested":
                tab["childTabs"] = [{}]
            if mod == "table":
                del p["paragraph"]
            if mod == "revision":
                del m["revisionId"]
            if mod == "gap":
                p["endIndex"] += 1
            if mod == "suggestion":
                p["paragraph"]["elements"][0]["textRun"]["suggestedInsertionIds"] = ["pending"]
            with self.assertRaises(ValueError):
                dl.native_body(m, "active")

    def test_weekly_wire(self):
        api = Adapter()
        source = api.body["active"][:-1].replace("\n", "\r\n")
        api.body["review"] = dl.sha(source) + "\n"

        def call(q):
            if "/export" not in q["url"]:
                return api(q)
            fid = q["url"].split("/export")[0].split("/")[-1]
            return dict(status=200, response=api.body[fid][:-1].replace("\n", "\r\n"))

        args = (call, "frozen", dl.sha(source), DAY, "active", "rules", "review")
        self.assertEqual(dl.weekly(*args)["live_mutations"], 0)
        self.assertFalse(api.writes)
        report = dl.weekly(*args, preview=True)
        self.assertEqual(report["rotation"], dict(eligible=1, live_mutations=0))
        with self.assertRaisesRegex(ValueError, "read-only"):
            dl.weekly(*args, preview=True, retire=True)
        self.assertFalse(api.writes)
        self.assertEqual(dl.weekly(*args, retire=True)["live_mutations"], 1)
        self.assertEqual(api.body["active"], TITLE + NEW)
        with self.assertRaisesRegex(ValueError, "preimage"):
            dl.weekly(*args, retire=True)
        self.assertEqual(len(api.writes), 1)
