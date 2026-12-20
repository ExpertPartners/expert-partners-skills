"""Offline regression coverage for the existing Sunday job."""

import sys
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import patch
from datetime import date
from pathlib import Path
import json

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import decision_log as dl

TODAY = date(2026, 12, 14)
LOG, RULES, REVIEW = "live", "rules", "review"
ARCHIVE = "archive"
TITLE = "Decision Log\r\n"
HEAD = "December 13, 2026. Current agreement\r\n"
OLDER = "2026-11-12 Retain all unaffected clauses\r\n"
BASE = TITLE + HEAD + "First 🧭\r\nUnchanged\n" + OLDER + "Older rule\n"


class Drive:
    def __init__(self):
        self.data = {
            LOG: BASE,
            ARCHIVE: BASE,
            RULES: "Current rules",
            REVIEW: "Review\n" + dl.sha(BASE) + "\n",
        }
        self.calls = []
        self.changed = None
        self.truncated = None

    def __call__(self, req):
        self.calls.append(req)
        assert req["method"] == "GET"
        url = req["url"]
        if url.startswith("https://docs.googleapis.com/v1/documents/"):
            from test_decision_retention import native

            body = self.data[LOG].replace("\r\n", "\n") + "\n"
            return dict(status=200, response=json.dumps(native(LOG, body, "r1")))
        assert url.startswith(dl.DRIVE)
        key = url[len(dl.DRIVE) :].split("/")[0].split("?")[0]
        if "/export?" in url:
            return dict(
                status=200, truncated=key == self.truncated, response="\ufeff" + self.data[key]
            )
        version = 2 if key == self.changed and len(self.calls) > 8 else 1
        info = dict(
            id=key,
            version=str(version),
            trashed=False,
            mimeType="application/vnd.google-apps.document",
        )
        return dict(status=200, response=json.dumps(info))

    def check(self):
        return dl.weekly(self, ARCHIVE, dl.sha(BASE), TODAY, LOG, RULES, REVIEW)


class Lifecycle(unittest.TestCase):
    def test_age_is_not_authority_and_no_mutation(self):
        api = Drive()
        r = api.check()
        self.assertIn("older_authority_requires_review", r["review"])
        self.assertEqual(r["older_date_lines"], 1)
        self.assertEqual(r["older_units"], dl.units(OLDER + "Older rule\n"))
        self.assertTrue(r["review_mentions_live_digest"])
        self.assertEqual(r["changed_ranges"], [])
        self.assertEqual(r["live_mutations"], 0)
        self.assertEqual(len(api.calls), 13)
        self.assertTrue(all(a["method"] == "GET" for a in api.calls))

    def test_recent_and_middle_insertions_are_detected_without_exposing_words(self):
        api = Drive()
        top = "December 14, 2026. Narrow change\n"
        middle = "December 14, 2026 clarification. Supersedes scope only.\r\n"
        api.data[LOG] = BASE.replace(TITLE, TITLE + top).replace("Unchanged", middle + "Unchanged")
        r = api.check()
        self.assertEqual(r["changed_range_count"], 2)
        self.assertEqual(
            r["changed_ranges"][1]["live_range"][0], dl.units(TITLE + top + HEAD + "First 🧭\r\n")
        )
        self.assertEqual(r["changed_ranges"][1]["after_sha256"], dl.sha(middle))
        self.assertIn("review_missing_current_digest", r["review"])
        self.assertNotIn("Narrow change", json.dumps(r))
        self.assertNotIn("Supersedes", json.dumps(r))

    def test_dated_front_insertions_are_diagnostic_only(self):
        # The pinned export also contains a historical title inside an entry.
        for newline in ("\r\n", "\n"):
            with self.subTest(newline=newline):
                a = Drive()
                title = "Decision Log" + newline
                archived = title + HEAD + "Archive 🧭\n" + title + OLDER + "Older rule\n"
                prefix = "December 14, 2026. Newer\nKeep 🧭\n" + HEAD + "Further details\n"
                inside = "December 13, 2026. Earlier\n" + "x" * 150001 + "\n"
                raw = prefix + title + inside + archived[len(title) :]
                a.data[LOG], a.data[ARCHIVE] = raw, archived
                args = (a, ARCHIVE, dl.sha(archived), TODAY, LOG, RULES, REVIEW)
                report = dl.weekly(*args)
                self.assertEqual(report["source_sha256"], dl.sha(raw))
                self.assertEqual(report["title_offset_utf16"], dl.units(prefix))
                self.assertEqual(report["preamble_units"], dl.units(title))
                self.assertEqual(report["retention"]["date_sections"], 4)
                self.assertEqual(
                    report["retention"]["over_target"], dl.units(raw) - dl.ACTIVE_LIMIT
                )
                self.assertEqual(report["changed_ranges"], list(dl.changes(archived, raw)))
                self.assertIn("dated_entries_before_title", report["review"])
                self.assertIn("active_log_over_target", report["review"])
                self.assertEqual(report["live_mutations"], 0)
                self.assertNotIn("Further details", json.dumps(report))
                for option in ("preview", "retire"):
                    with self.assertRaisesRegex(ValueError, "title"):
                        dl.weekly(*args, **{option: True})
                with self.assertRaisesRegex(ValueError, "title"):
                    dl.frames(raw)
                self.assertEqual(a.data[LOG], raw)
                self.assertTrue(all(c["method"] == "GET" for c in a.calls))

    def test_front_insertion_keeps_undated_instructions_out_of_the_new_decision(self):
        intro = TITLE + "Read the archive. 🧭\r\nRetain earlier exceptions.\r\n"
        last = "November 9, 2026. Earlier rule\r\n"
        before = intro + last
        added = HEAD + "New details.\r\n"
        report = dl.inspect_log(added + before, before, "Rules", TODAY)
        self.assertEqual(report["preamble_units"], dl.units(intro))
        self.assertEqual(report["recent_units"], dl.units(added))
        self.assertEqual(report["older_units"], dl.units(last))
        self.assertEqual(report["source_sha256"], dl.sha(added + before))
        self.assertEqual(report["title_offset_utf16"], dl.units(added))
        self.assertEqual(report["retention"], dl.retention(intro + added + last, TODAY))

    def test_title_exception_needs_an_intact_pinned_source(self):
        for bad in (
            "Undated introduction\n" + BASE,
            HEAD + BASE[len(TITLE) :],
            HEAD + TITLE + BASE,
            HEAD + BASE.replace("Unchanged", "Edited"),
            HEAD + BASE.replace("First 🧭\r\n", ""),
        ):
            a = Drive()
            a.data[LOG] = bad
            with self.assertRaisesRegex(ValueError, "title"):
                a.check()
        a = Drive()
        a.data[LOG] = HEAD + BASE
        a.changed = LOG
        with self.assertRaisesRegex(ValueError, "changed_during_read"):
            a.check()

    def test_full_diff_not_prefix_only(self):
        for replacement in ("", "Replacement\n"):
            api = Drive()
            api.data[LOG] = BASE.replace("Unchanged\n", replacement)
            r = api.check()
            self.assertEqual(r["changed_range_count"], 1)
            self.assertIn(r["changed_ranges"][0]["kind"], ["delete", "replace"])
            self.assertEqual(r["changed_ranges"][0]["before_sha256"], dl.sha("Unchanged\n"))

    def test_boundary_iso_nonchronological_and_large_recent_body(self):
        api = Drive()
        api.data[LOG] = BASE + "November 14, 2026. Boundary\n" + "x" * 150001
        api.data[RULES] = "x" * 100001
        r = api.check()
        self.assertEqual(r["older_date_lines"], 1)
        self.assertEqual(r["older_units"], dl.units(OLDER + "Older rule\n"))
        self.assertEqual(
            sum(r[x + "_units"] for x in ("recent", "older", "preamble", "future")), r["log_units"]
        )
        for flag in (
            "active_log_over_target",
            "rulebook_over_target",
            "retention_alone_insufficient",
        ):
            self.assertIn(flag, r["review"])

    def test_mixed_revisions_refused(self):
        for k in Drive().data:
            api = Drive()
            api.changed = k
            with self.assertRaisesRegex(ValueError, "changed_during_read"):
                api.check()

    def test_partial_reads_wrong_archive_and_permission_errors(self):
        for k in Drive().data:
            api = Drive()
            api.truncated = k
            with self.assertRaisesRegex(ValueError, "incomplete"):
                api.check()
        api = Drive()
        api.data[ARCHIVE] = BASE.replace("\r\n", "\n")
        with self.assertRaisesRegex(ValueError, "archive digest"):
            api.check()
        with self.assertRaisesRegex(ValueError, "incomplete"):
            dl.weekly(lambda _: dict(status=403), ARCHIVE, dl.sha(BASE), TODAY, LOG, RULES, REVIEW)

    def test_no_silent_limit_or_date_repair(self):
        a = Drive()
        frozen = BASE + "".join(f"{i}\nStable {i}\n" for i in range(18))
        a.data[ARCHIVE] = frozen
        a.data[LOG] = BASE + "".join(f"Updated {i}\nStable {i}\n" for i in range(18))
        r = dl.weekly(a, ARCHIVE, dl.sha(frozen), TODAY, LOG, RULES, REVIEW)
        self.assertTrue(r["more_ranges"])
        self.assertEqual(r["changed_range_count"], 18)
        self.assertEqual(len(r["changed_ranges"]), 12)
        self.assertIn("review_missing_archive_digest", r["review"])
        with self.assertRaises(ValueError):
            dl.inspect_log(TITLE + "2026-02-30 invalid", BASE, "r", TODAY)

    def test_only_exact_local_adapter(self):
        with (
            TemporaryDirectory() as root,
            patch.object(Path, "home", return_value=Path(root).resolve()),
        ):
            directory = Path.home() / "work" / "rules-rollout-20261130"
            directory.mkdir(parents=True)
            with self.assertRaisesRegex(ValueError, "missing"):
                dl.workspace_api()
            other = Path.home() / "g.py"
            other.write_text("raise AssertionError('must not run')\n")
            adapter = directory / "g.py"
            adapter.symlink_to(other)
            with self.assertRaisesRegex(ValueError, "redirected"):
                dl.workspace_api()
            adapter.unlink()
            adapter.write_text("class g:\n    def google_api(req):\n        return req\n")
            self.assertEqual(dl.workspace_api()("local"), "local")

    def test_unsafe_ids_fail_before_any_read(self):
        for key in (LOG, RULES, REVIEW, "bad?alt=media"):
            a = Drive()
            with self.assertRaises(ValueError):
                dl.weekly(a, key, dl.sha(BASE), TODAY, LOG, RULES, REVIEW)
            self.assertFalse(a.calls)


if __name__ == "__main__":
    unittest.main()
