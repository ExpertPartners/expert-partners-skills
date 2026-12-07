"""Known native Docs/journal shapes only. Unobserved transport bindings stay unsupported."""

import copy
import importlib.util
import json
import os
from pathlib import Path
import shlex
import shutil
import tempfile
import unittest
from unittest import mock

SPEC = importlib.util.spec_from_file_location(
    "native_cloud_formatter", Path(__file__).resolve().parents[1] / "scripts/format_native_doc.py"
)
fmt = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fmt)
NAME = "[HQ-Operations][V1.0] Synthetic Note"
POLICY = (
    "Document formatting. Line spacing is 1.5. 12 points after each body paragraph, "
    "headings take 18 points above and 6 points below. Bullet and numbered items take 6 "
    "points after, and the last item in a list takes 12 points. Poppins throughout, "
    "at Title 22, Heading 1 17, Heading 2 13, and body 11. Brand Blue #2757CF.\n"
)


def document(document_id="synthetic", texts=None):
    content = [{"endIndex": 1, "sectionBreak": {"sectionStyle": {}}}]
    position = 1
    for index, text in enumerate(texts or ["Synthetic Note\n", "Body link\n"]):
        end = position + fmt.utf16(text)
        content.append(
            {
                "startIndex": position,
                "endIndex": end,
                "paragraph": {
                    "paragraphStyle": {"namedStyleType": "TITLE" if index == 0 else "NORMAL_TEXT"},
                    "elements": [
                        {"startIndex": position, "endIndex": end, "textRun": {"content": text}}
                    ],
                },
            }
        )
        position = end
    return {
        "commentsViewMode": "PREVIEW_WITHOUT_COMMENTS",
        "documentId": document_id,
        "revisionId": "synthetic-revision",
        "suggestionsViewMode": "SUGGESTIONS_INLINE",
        "title": NAME,
        "tabs": [
            {
                "tabProperties": {"tabId": "t.0", "title": "Tab 1", "index": 0},
                "documentTab": {
                    "body": {"content": content},
                    "documentStyle": {
                        "pageSize": {
                            "width": {"magnitude": 612, "unit": "PT"},
                            "height": {"magnitude": 792, "unit": "PT"},
                        }
                    },
                    "namedStyles": {"styles": []},
                },
            }
        ],
    }


def pair(name, args, result, key="native", failed=False):
    return [
        {
            "type": "assistant",
            "message": {
                "role": "assistant",
                "content": [{"type": "tool_use", "id": key, "name": name, "input": args}],
            },
        },
        {
            "type": "user",
            "message": {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": key,
                        "content": result,
                        "is_error": failed,
                    }
                ],
            },
        },
    ]


class NativeCloudTransportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "actual-host-journal.jsonl"

    def journal(self, rows):
        self.path.write_text("".join(json.dumps(row) + "\n" for row in rows))
        return fmt.native_events(self.path)

    def read(self, doc=None):
        events = self.journal(
            pair(fmt.NATIVE_READ, {"documentId": "synthetic"}, json.dumps(doc or document()))
        )
        return fmt.native_document(events[0], "synthetic")

    def test_observed_plain_json_full_doc_tab_shape_is_accepted(self):
        result = self.read()
        self.assertEqual("synthetic-revision", result["revisionId"])
        self.assertEqual(2, len(fmt.paragraphs(result)))

    def test_wrong_doc_and_missing_content_boundaries_fail(self):
        wrong = document("other")
        with self.assertRaisesRegex(ValueError, "identity"):
            self.read(wrong)
        for mutation in ("gap", "text", "truncated"):
            doc = document()
            if mutation == "gap":
                fmt.paragraphs(doc)[1]["startIndex"] += 1
            elif mutation == "text":
                fmt.paragraphs(doc)[1]["paragraph"]["elements"][0]["textRun"]["content"] = "short\n"
            else:
                doc["truncated"] = True
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                self.read(doc)

    def test_core_plan_reuses_styles_and_makes_body_links_black(self):
        doc = document()
        body = fmt.paragraphs(doc)[1]["paragraph"]["elements"][0]["textRun"]
        body["textStyle"] = {
            "link": {"url": "https://example.test/"},
            "foregroundColor": {
                "color": {"rgbColor": {"red": 0.06666667, "green": 0.33333334, "blue": 0.8}}
            },
        }
        plan = fmt.native_core_plan(doc, document("authority", [POLICY]), NAME)
        self.assertEqual("style", plan["stage"])
        styles = [x["updateTextStyle"] for x in plan["requests"] if "updateTextStyle" in x]
        self.assertEqual(
            {"red": 0, "green": 0, "blue": 0},
            styles[-1]["textStyle"]["foregroundColor"]["color"]["rgbColor"],
        )
        self.assertEqual("Poppins", styles[-1]["textStyle"]["weightedFontFamily"]["fontFamily"])
        self.assertNotIn("link", styles[-1]["fields"])

    def test_preparation_is_separate_from_index_dependent_styles(self):
        doc = document(texts=["Different opening\n", "Body\n"])
        fmt.paragraphs(doc)[0]["paragraph"]["paragraphStyle"]["namedStyleType"] = "NORMAL_TEXT"
        plan = fmt.native_core_plan(doc, document("authority", [POLICY]), NAME)
        self.assertEqual("prepare", plan["stage"])
        self.assertTrue(any("insertText" in x for x in plan["requests"]))
        self.assertFalse(any("updateParagraphStyle" in x for x in plan["requests"]))

    def test_source_projection_wording_and_link_changes_are_rejected(self):
        before = document(
            texts=[
                "Synthetic Note\n",
                "TODAY HEALTH RECEIPT BEGIN v1\n{\"a\": 1}\nTODAY HEALTH RECEIPT END\n",
            ]
        )
        after = copy.deepcopy(before)
        fmt.native_preserved(before, after, NAME)
        fmt.paragraphs(after)[1]["paragraph"]["elements"][0]["textRun"]["content"] = "Changed\n"
        with self.assertRaises(ValueError):
            fmt.native_preserved(before, after, NAME)
        linked = document()
        fmt.paragraphs(linked)[1]["paragraph"]["elements"][0]["textRun"]["textStyle"] = {
            "link": {"url": "https://example.test/"}
        }
        with self.assertRaisesRegex(ValueError, "links"):
            fmt.native_preserved(linked, document(), NAME)

    def test_style_only_plan_cannot_authorize_a_duplicate_title_prefix(self):
        before = document()
        self.assertEqual(
            "style", fmt.native_core_plan(before, document("authority", [POLICY]), NAME)["stage"]
        )
        after = document(texts=["Synthetic Note\n", "Synthetic Note\n", "Body link\n"])
        with self.assertRaisesRegex(ValueError, "wording"):
            fmt.native_preserved(before, after, NAME)
        with self.assertRaisesRegex(ValueError, "wording"):
            fmt.native_preserved(before, after, NAME, allow_title_insert=True)

    def test_a_title_is_preserved_only_with_the_actual_preparation_allowance(self):
        before = document(texts=["Opening\n", "Body\n"])
        fmt.paragraphs(before)[0]["paragraph"]["paragraphStyle"]["namedStyleType"] = "NORMAL_TEXT"
        after = document(texts=["Synthetic Note\n", "Opening\n", "Body\n"])
        with self.assertRaisesRegex(ValueError, "wording"):
            fmt.native_preserved(before, after, NAME)
        fmt.native_preserved(before, after, NAME, allow_title_insert=True)

    def test_unpaired_or_replayed_outputs_do_not_supply_new_native_reads(self):
        initial = pair(fmt.NATIVE_READ, {"documentId": "synthetic"}, json.dumps(document()))
        replay = copy.deepcopy(initial[-1])
        replay["message"]["content"][0]["content"] = json.dumps(document("wrong"))
        events = self.journal(initial + [replay])
        self.assertEqual(1, len(events))
        self.assertEqual("synthetic", fmt.native_document(events[0], "synthetic")["documentId"])
        orphan = copy.deepcopy(replay)
        orphan["message"]["content"][0]["tool_use_id"] = "never-called"
        self.assertEqual([], self.journal([orphan]))

    def test_nonzero_or_failed_shell_markers_cannot_establish_a_plan_or_cycle(self):
        candidate = {
            "verified": True,
            "transport": "native_journal",
            "document_id": "synthetic",
            "name": NAME,
            "parents": ["home"],
            "native_transcript": str(self.path.resolve()),
            "url": "https://docs.google.com/document/d/synthetic/edit",
            "revision": "revision",
            "native_sha256": "observed",
            "content_sha256": "observed",
            "pdf_sha256": "observed",
        }
        for phase in ("plan", "verify"):
            marker = fmt.PLAN_MARKER if phase == "plan" else fmt.CANDIDATE_MARKER
            payload = {"stage": "style"} if phase == "plan" else candidate
            output = marker + json.dumps(payload)
            for tool, text, failed in (
                ("Bash", "exit 1\n" + output, False),
                ("Execute", "exit 1\n" + output, False),
                ("Execute", output, False),
                ("Bash", output, True),
            ):
                with self.subTest(phase=phase, tool=tool, text=text[:20], failed=failed):
                    events = self.journal(
                        pair(tool, {"command": self.command(phase)}, text, "shell", failed)
                    )
                    self.assertFalse(events[0]["success"])
                    self.assertEqual(
                        [],
                        fmt.native_plan_records(
                            events, self.path, "synthetic", "authority", NAME, "home"
                        ),
                    )
                    self.assertEqual(
                        -1,
                        fmt.native_completed_cycle(
                            events, self.path, "synthetic", "authority", NAME, "home"
                        ),
                    )

    def test_native_bash_stdout_and_execute_explicit_exit_zero_remain_supported(self):
        output = fmt.PLAN_MARKER + json.dumps({"stage": "style"})
        for tool, text in (
            ("Bash", output),
            ("Bash", "exit 0\n" + output),
            ("Execute", "exit 0\n" + output),
        ):
            with self.subTest(tool=tool, text=text[:15]):
                events = self.journal(pair(tool, {"command": self.command("plan")}, text))
                self.assertTrue(events[0]["success"])
                self.assertEqual(
                    1,
                    len(
                        fmt.native_plan_records(
                            events, self.path, "synthetic", "authority", NAME, "home"
                        )
                    ),
                )

    def test_forged_caller_snapshot_and_malformed_json_are_not_journals(self):
        with self.assertRaises(ValueError):
            self.journal([document()])
        self.path.write_text('{"message":')
        with self.assertRaises(ValueError):
            fmt.native_events(self.path)

    def test_later_completed_or_pending_write_invalidates_the_read(self):
        base = pair(fmt.NATIVE_READ, {"documentId": "synthetic"}, json.dumps(document()))
        write = pair(
            fmt.NATIVE_WRITE,
            {
                "documentId": "synthetic",
                "requests": [],
                "writeControl": {"requiredRevisionId": "synthetic-revision"},
            },
            json.dumps({"documentId": "synthetic"}),
            "write",
        )
        for extra in (write, write[:1]):
            events = self.journal(base + extra)
            self.assertEqual(1, len(fmt.native_mutations(events, self.path, "synthetic", 0)))

    def test_exact_fourteen_token_command_and_actual_host_binding(self):
        args = [
            "python3",
            str(Path(fmt.__file__).resolve()),
            "--native-transcript",
            str(self.path),
            "--phase",
            "plan",
            "--document-id",
            "synthetic",
            "--rulebook-id",
            "authority",
            "--name",
            NAME,
            "--parent-id",
            "home",
        ]
        self.assertIsNotNone(fmt.native_command(shlex.join(args), self.path, "plan"))
        self.assertIsNone(fmt.native_command(shlex.join(args), self.path.with_name("forged.jsonl")))
        self.assertIsNone(fmt.native_command(shlex.join(args) + "; echo fake", self.path))
        args[0] = "/tmp/python3"
        self.assertIsNone(fmt.native_command(shlex.join(args), self.path))
        for interpreter in (
            "python3.12",
            "/usr/bin/python3",
            "/usr/local/bin/python3",
            "/opt/homebrew/bin/python3",
        ):
            args[0] = interpreter
            self.assertIsNotNone(fmt.native_command(shlex.join(args), self.path))
        args[0] = "python3"
        safe = shlex.join(args)
        for expression in (
            '"$(echo substituted)"',
            '"`echo substituted`"',
            '$(echo substituted)',
            '=(echo substituted)',
        ):
            unsafe = safe.replace(shlex.quote(NAME), expression)
            self.assertIsNone(fmt.native_command(unsafe, self.path), expression)
        args[11] = NAME + " (draft); literal $text"
        self.assertIsNotNone(fmt.native_command(shlex.join(args), self.path))
        with self.assertRaisesRegex(ValueError, "actual host"):
            fmt.native_verify(
                self.path,
                "synthetic",
                "authority",
                NAME,
                "home",
                expected_transcript=self.path.with_name("other.jsonl"),
            )

    def test_unobserved_metadata_and_pdf_bindings_explicitly_fail_closed(self):
        # These are intentionally unsupported adapters, not passing provider fixtures.
        for extractor in (fmt.native_metadata, fmt.native_pdf):
            with (
                self.subTest(extractor=extractor.__name__),
                self.assertRaisesRegex(ValueError, "UNSUPPORTED"),
            ):
                extractor({}, "synthetic")

    def test_missing_revision_and_wrong_internal_home_remain_unverified(self):
        doc = document()
        del doc["revisionId"]
        with self.assertRaisesRegex(ValueError, "revision"):
            self.read(doc)
        # Canonical internal identity fields, not an invented provider envelope.
        meta = {
            "id": "synthetic",
            "name": NAME,
            "parents": ["wrong-home"],
            "trashed": False,
            "mimeType": "application/vnd.google-apps.document",
        }
        with self.assertRaisesRegex(ValueError, "home"):
            fmt.native_identity(meta, "synthetic", NAME, "home")

    def test_wrong_guard_revision_cannot_reach_unknown_adapter_bindings(self):
        doc = document()
        mutation = {
            "documentId": "synthetic",
            "requests": [],
            "writeControl": {"requiredRevisionId": doc["revisionId"]},
        }
        args = [
            "python3",
            str(Path(fmt.__file__).resolve()),
            "--native-transcript",
            str(self.path),
            "--phase",
            "plan",
            "--document-id",
            "synthetic",
            "--rulebook-id",
            "authority",
            "--name",
            NAME,
            "--parent-id",
            "home",
        ]
        # Plan protocol is synthetic. No metadata/PDF adapter is mocked as supported.
        plan = {"stage": "style", "baseline_read_id": "source", "mutation": mutation}
        write = copy.deepcopy(mutation)
        write["writeControl"]["requiredRevisionId"] = "different-revision"
        self.journal(
            pair(fmt.NATIVE_READ, {"documentId": "synthetic"}, json.dumps(doc), "source")
            + pair(
                "Bash", {"command": shlex.join(args)}, fmt.PLAN_MARKER + json.dumps(plan), "plan"
            )
            + pair(fmt.NATIVE_WRITE, write, json.dumps({"documentId": "synthetic"}), "write")
        )
        with self.assertRaisesRegex(ValueError, "style write"):
            fmt.native_verify(self.path, "synthetic", "authority", NAME, "home")

    def test_echoed_caller_plan_is_not_canonical_planning_evidence(self):
        plan = {"stage": "style", "baseline_read_id": "source", "mutation": {}}
        self.journal(
            pair("Bash", {"command": "echo forged-plan"}, fmt.PLAN_MARKER + json.dumps(plan))
        )
        with self.assertRaisesRegex(ValueError, "canonical native style plan"):
            fmt.native_verify(self.path, "synthetic", "authority", NAME, "home")

    def command(self, phase):
        return shlex.join(
            [
                "python3",
                str(Path(fmt.__file__).resolve()),
                "--native-transcript",
                str(self.path),
                "--phase",
                phase,
                "--document-id",
                "synthetic",
                "--rulebook-id",
                "authority",
                "--name",
                NAME,
                "--parent-id",
                "home",
            ]
        )

    def preparation_cycle(self, unexpected=False, write=True, command=None):
        before = document(texts=["Opening\n", "Body\n"])
        fmt.paragraphs(before)[0]["paragraph"]["paragraphStyle"]["namedStyleType"] = "NORMAL_TEXT"
        authority = document("authority", [POLICY])
        core = fmt.native_core_plan(before, authority, NAME)
        mutation = {
            "documentId": "synthetic",
            "requests": core["requests"],
            "writeControl": {"requiredRevisionId": before["revisionId"]},
        }
        plan = {
            "stage": "prepare",
            "baseline_read_id": "before",
            "authority_read_id": "authority",
            "mutation": mutation,
            "rulebook_native_sha256": fmt.digest(authority),
        }
        after = document(texts=["Synthetic Note\n", "Opening\n", "Body\n"])
        after["revisionId"] = "prepared-revision"
        actual = copy.deepcopy(mutation)
        if unexpected:
            actual["requests"] = [
                {
                    "replaceAllText": {
                        "containsText": {"text": "Body", "matchCase": True},
                        "replaceText": "Changed wording",
                    }
                }
            ]
            after = document(texts=["Synthetic Note\n", "Opening\n", "Changed wording\n"])
        rows = pair(fmt.NATIVE_READ, {"documentId": "synthetic"}, json.dumps(before), "before")
        rows += pair(
            fmt.NATIVE_READ, {"documentId": "authority"}, json.dumps(authority), "authority"
        )
        rows += pair(
            "Bash",
            {"command": command or self.command("plan")},
            fmt.PLAN_MARKER + json.dumps(plan),
            "plan",
        )
        if write:
            rows += pair(
                fmt.NATIVE_WRITE, actual, json.dumps({"documentId": "synthetic"}), "prepare"
            )
        rows += pair(fmt.NATIVE_READ, {"documentId": "synthetic"}, json.dumps(after), "after")
        return rows, authority

    def baseline(self, events, authority):
        source = next(
            e
            for e in reversed(events)
            if e["name"] == fmt.NATIVE_READ and e["args"].get("documentId") == "synthetic"
        )
        return fmt.native_baseline(
            events, self.path, source, authority, "synthetic", "authority", NAME, "home"
        )

    def test_unfinished_cycle_rejects_noncanonical_wording_write_instead_of_resetting(self):
        rows, authority = self.preparation_cycle(unexpected=True)
        events = self.journal(rows)
        with self.assertRaisesRegex(ValueError, "unfinished.*unexpected"):
            self.baseline(events, authority)

    def test_valid_preparation_replan_preserves_the_first_baseline(self):
        rows, authority = self.preparation_cycle()
        self.assertEqual("before", self.baseline(self.journal(rows), authority))
        prepared = document(texts=["Synthetic Note\n", "Opening\n", "Body\n"])
        prepared["revisionId"] = "prepared-revision"
        mutation = {
            "documentId": "synthetic",
            "requests": fmt.style_requests(prepared, fmt.policy(POLICY), NAME),
            "writeControl": {"requiredRevisionId": prepared["revisionId"]},
        }
        plan = {
            "stage": "style",
            "baseline_read_id": "before",
            "authority_read_id": "authority",
            "mutation": mutation,
            "rulebook_native_sha256": fmt.digest(authority),
        }
        rows += pair(
            "Bash",
            {"command": self.command("plan")},
            fmt.PLAN_MARKER + json.dumps(plan),
            "style-plan",
        )
        rows += pair(
            fmt.NATIVE_WRITE, mutation, json.dumps({"documentId": "synthetic"}), "style-write"
        )
        prepared["revisionId"] = "styled-revision"
        rows += pair(
            fmt.NATIVE_READ, {"documentId": "synthetic"}, json.dumps(prepared), "styled-source"
        )
        self.assertEqual("before", self.baseline(self.journal(rows), authority))

    def test_replan_accepts_a_different_rulebook_revision_with_identical_content(self):
        rows, authority = self.preparation_cycle()
        current = copy.deepcopy(authority)
        current["revisionId"] = "different-opaque-token"
        self.assertNotEqual(fmt.digest(authority), fmt.digest(current))
        self.assertEqual("before", self.baseline(self.journal(rows), current))
        self.assertEqual("synthetic-revision", authority["revisionId"])
        self.assertEqual("different-opaque-token", current["revisionId"])

    def test_replan_rejects_a_missing_authority_read_or_mismatched_stored_digest(self):
        for field, value, message in (
            ("authority_read_id", "missing", "authority read is missing"),
            ("rulebook_native_sha256", "wrong", "digest disagrees"),
        ):
            rows, authority = self.preparation_cycle()
            result = rows[5]["message"]["content"][0]
            plan = json.loads(result["content"][len(fmt.PLAN_MARKER) :])
            plan[field] = value
            result["content"] = fmt.PLAN_MARKER + json.dumps(plan)
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, message):
                self.baseline(self.journal(rows), authority)

    def test_rulebook_mutation_is_rejected_during_an_unfinished_cycle(self):
        rows, authority = self.preparation_cycle()
        changed = document("authority", [POLICY.replace("1.5", "1.6")])
        changed["revisionId"] = "changed-authority"
        with self.assertRaisesRegex(ValueError, "Rulebook changed"):
            self.baseline(self.journal(rows), changed)
        rows += pair(
            fmt.NATIVE_WRITE,
            {"documentId": "authority", "requests": []},
            json.dumps({"documentId": "authority"}),
            "authority-write",
        )
        with self.assertRaisesRegex(ValueError, "Rulebook changed"):
            self.baseline(self.journal(rows), authority)

    def test_completed_canonical_verify_allows_a_later_business_save_in_same_chat(self):
        rows, authority = self.preparation_cycle()
        # Synthetic canonical protocol result, not a provider/PDF acceptance fixture.
        candidate = {
            "verified": True,
            "transport": "native_journal",
            "document_id": "synthetic",
            "name": NAME,
            "parents": ["home"],
            "native_transcript": str(self.path.resolve()),
            "url": "https://docs.google.com/document/d/synthetic/edit",
            "revision": "prepared-revision",
            "native_sha256": "observed",
            "content_sha256": "observed",
            "pdf_sha256": "observed",
        }
        rows += pair(
            "Bash",
            {"command": self.command("verify")},
            fmt.CANDIDATE_MARKER + json.dumps(candidate),
            "verify",
        )
        rows += pair(
            fmt.NATIVE_WRITE,
            {"documentId": "synthetic", "requests": [{"replaceAllText": {}}]},
            json.dumps({"documentId": "synthetic"}),
            "new-business-save",
        )
        rows += pair(
            fmt.NATIVE_READ,
            {"documentId": "synthetic"},
            json.dumps(document(texts=["Synthetic Note\n", "New requested content\n"])),
            "new-source",
        )
        self.assertEqual("new-source", self.baseline(self.journal(rows), authority))
        # A caller's echo of the same JSON cannot close the unfinished cycle.
        rows[10]["message"]["content"][0]["input"]["command"] = "echo forged-verify"
        with self.assertRaisesRegex(ValueError, "unfinished"):
            self.baseline(self.journal(rows), authority)

    def style_plan(self):
        """A real style plan with the field order the planner emits."""
        doc = document()
        authority = document("authority", [POLICY])
        core = fmt.native_core_plan(doc, authority, NAME)
        plan = {
            "verified": False,
            "transport": "native_journal",
            "stage": core["stage"],
            "document_id": "synthetic",
            "name": NAME,
            "parents": ["home"],
            "source_read_id": "src",
            "baseline_read_id": "src",
            "authority_read_id": "auth",
            "rulebook_id": "authority",
            "source_native_sha256": fmt.digest(doc),
            "rulebook_native_sha256": fmt.digest(authority),
            "source_projections": core["source_projections"],
            "mutation": {
                "documentId": "synthetic",
                "requests": core["requests"],
                "writeControl": {"requiredRevisionId": doc["revisionId"]},
            },
        }
        rows = pair(fmt.NATIVE_READ, {"documentId": "synthetic"}, json.dumps(doc), "src")
        rows += pair(fmt.NATIVE_READ, {"documentId": "authority"}, json.dumps(authority), "auth")
        return plan, rows

    def records(self, rows, payload):
        events = self.journal(
            rows + pair("Bash", {"command": self.command("plan")}, fmt.PLAN_MARKER + payload, "p")
        )
        return fmt.native_plan_records(events, self.path, "synthetic", "authority", NAME, "home")

    def mutation(self, rows, payload):
        return fmt.native_plan_mutation(self.records(rows, payload)[0][1])

    def test_host_truncated_plan_record_is_rebuilt_from_its_own_reads(self):
        plan, rows = self.style_plan()
        payload = json.dumps(plan)
        cut = payload[: payload.index(fmt.PLAN_MUTATION_SPLIT) + len(fmt.PLAN_MUTATION_SPLIT) + 40]
        self.assertLess(len(cut), len(payload))
        records = self.records(rows, cut)
        self.assertEqual(1, len(records))
        self.assertEqual(plan["mutation"], fmt.native_plan_mutation(records[0][1]))
        self.assertTrue(records[0][1]["mutation_rebuilt"])
        self.assertEqual("style", records[0][1]["stage"])

    def test_a_cut_inside_the_planned_identity_needs_a_fresh_journal(self):
        plan, rows = self.style_plan()
        with self.assertRaisesRegex(ValueError, "UNSUPPORTED native journal"):
            self.mutation(rows, json.dumps(plan)[:200])

    def test_a_truncated_record_is_never_trusted_against_its_recorded_reads(self):
        for field, value, message in (
            ("source_native_sha256", "other", "disagrees"),
            ("rulebook_native_sha256", "other", "disagrees"),
            ("authority_read_id", "gone", "lacks the reads"),
            ("stage", "prepare", "cannot be rebuilt"),
        ):
            plan, rows = self.style_plan()
            plan[field] = value
            payload = json.dumps(plan)
            index = payload.index(fmt.PLAN_MUTATION_SPLIT) + len(fmt.PLAN_MUTATION_SPLIT)
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, message):
                self.mutation(rows, payload[: index + 40])

    def test_an_unresolvable_record_raises_only_where_its_mutation_is_needed(self):
        plan, rows = self.style_plan()
        records = self.records(rows, json.dumps(plan)[:200])
        self.assertEqual(1, len(records))
        self.assertIn("UNSUPPORTED", records[0][1]["record_error"])

    def test_a_long_plan_travels_in_a_digest_pinned_planner_file(self):
        plan, rows = self.style_plan()
        self.addCleanup(shutil.rmtree, fmt.plan_sidecar_dir(self.path), ignore_errors=True)
        with mock.patch.object(fmt, "PLAN_RECORD_LIMIT", 200):
            record = fmt.native_plan_output(plan, self.path)
        self.assertNotIn("mutation", record)
        self.assertTrue(record["mutation_path"].startswith("/tmp/native-doc-plans/"))
        records = self.records(rows, json.dumps(record))
        self.assertEqual(plan["mutation"], fmt.native_plan_mutation(records[0][1]))
        self.assertNotIn("mutation_rebuilt", records[0][1])
        self.assertNotIn("mutation_path", records[0][1])
        # A recorded path elsewhere is never opened; the journal's own file still binds.
        outside = Path(self.tmp.name) / "plan.json"
        outside.write_text(json.dumps({"documentId": "synthetic"}))
        elsewhere = dict(record, mutation_path=str(outside))
        self.assertEqual(plan["mutation"], self.mutation(rows, json.dumps(elsewhere)))
        # A changed or missing file falls back to the record's own reads, pinned by digest.
        Path(record["mutation_path"]).write_text(json.dumps({"documentId": "synthetic"}))
        rebuilt = self.records(rows, json.dumps(record))[0][1]
        self.assertEqual(plan["mutation"], fmt.native_plan_mutation(rebuilt))
        self.assertTrue(rebuilt["mutation_rebuilt"])
        Path(record["mutation_path"]).unlink()
        self.assertEqual(plan["mutation"], self.mutation(rows, json.dumps(record)))
        forged = dict(record, mutation_sha256="0" * 64)
        with self.assertRaisesRegex(ValueError, "pinned mutation digest"):
            self.mutation(rows, json.dumps(forged))
        moved = dict(record, source_native_sha256="other")
        with self.assertRaisesRegex(ValueError, "disagrees"):
            self.mutation(rows, json.dumps(moved))

    def test_the_planner_folder_does_not_follow_the_process_temp_dir(self):
        with mock.patch.dict(os.environ, {"TMPDIR": self.tmp.name}):
            self.assertEqual(Path("/tmp/native-doc-plans"), fmt.plan_sidecar_dir(self.path).parent)

    def test_a_short_plan_still_travels_whole_in_the_journal_record(self):
        plan, rows = self.style_plan()
        self.assertEqual(plan, fmt.native_plan_output(plan, self.path))
        self.assertEqual(plan, self.records(rows, json.dumps(plan))[0][1])

    def release_cache(self):
        """An installed-plugin cache where the running formatter is release 85868165e495."""
        cache = Path(self.tmp.name) / "cache/operating-doctrine-db6f261aca2c"
        tail = "skills/document-formatting-standard/scripts/format_native_doc.py"
        current = cache / "85868165e495" / tail
        current.parent.mkdir(parents=True)
        current.write_text("")
        # The formatter loads its save hook from its own release folder.
        (cache / "85868165e495/hooks").symlink_to(Path(fmt.__file__).resolve().parents[3] / "hooks")
        return cache, tail, current

    def released_command(self, phase, script):
        return self.command(phase).replace(
            shlex.quote(str(Path(fmt.__file__).resolve())), shlex.quote(str(script))
        )

    def test_the_save_hook_approves_only_the_running_release(self):
        cache, tail, current = self.release_cache()
        with mock.patch.object(fmt, "__file__", str(current)):
            for phase in ("plan", "verify"):
                old = self.released_command(phase, cache / "7288aba67a75" / tail)
                with self.subTest(phase=phase):
                    self.assertIsNone(fmt.native_command(old, self.path))
                    self.assertIsNotNone(fmt.native_command(old, self.path, released=True))
                    self.assertIsNotNone(
                        fmt.native_command(self.released_command(phase, current), self.path)
                    )

    def test_an_abandoned_plan_from_the_previous_release_starts_a_fresh_cycle(self):
        cache, tail, current = self.release_cache()
        old = self.released_command("plan", cache / "7288aba67a75" / tail)
        with mock.patch.object(fmt, "__file__", str(current)):
            rows, authority = self.preparation_cycle(write=False, command=old)
            self.assertEqual("after", self.baseline(self.journal(rows), authority))
            rows, authority = self.preparation_cycle(write=False, command=self.command("plan"))
            with self.assertRaisesRegex(ValueError, "unfinished"):
                self.baseline(self.journal(rows), authority)

    def test_a_written_plan_from_the_previous_release_keeps_its_baseline(self):
        cache, tail, current = self.release_cache()
        old = self.released_command("plan", cache / "7288aba67a75" / tail)
        with mock.patch.object(fmt, "__file__", str(current)):
            rows, authority = self.preparation_cycle(command=old)
            self.assertEqual("before", self.baseline(self.journal(rows), authority))

    def test_a_plan_from_the_previous_installed_release_still_binds(self):
        plan, rows = self.style_plan()
        cache, tail, current = self.release_cache()
        payload = json.dumps(plan)
        cut = payload[: payload.index(fmt.PLAN_MUTATION_SPLIT) + len(fmt.PLAN_MUTATION_SPLIT) + 40]
        with mock.patch.object(fmt, "__file__", str(current)):
            for folder, binds in (
                ("7288aba67a75", True),
                ("3.22.35", True),
                ("85868165e495", True),
                ("copied-here", False),
            ):
                command = self.released_command("plan", cache / folder / tail)
                events = self.journal(
                    rows + pair("Bash", {"command": command}, fmt.PLAN_MARKER + cut, "p")
                )
                records = fmt.native_plan_records(
                    events, self.path, "synthetic", "authority", NAME, "home"
                )
                with self.subTest(folder=folder):
                    self.assertEqual(int(binds), len(records))
                    if binds:
                        self.assertEqual(plan["mutation"], fmt.native_plan_mutation(records[0][1]))
            for elsewhere in (
                Path(self.tmp.name) / "other-plugin/7288aba67a75" / tail,
                cache / "7288aba67a75/skills/other-skill/scripts/format_native_doc.py",
            ):
                with self.subTest(elsewhere=str(elsewhere)):
                    self.assertFalse(fmt.native_formatter(elsewhere))

    def test_a_plan_from_the_earlier_synced_plugin_copy_still_binds(self):
        plan, rows = self.style_plan()
        plugins = Path(self.tmp.name) / "synced/plugins"
        tail = "skills/document-formatting-standard/scripts/format_native_doc.py"
        current = plugins / "operating-doctrine~g2" / tail
        current.parent.mkdir(parents=True)
        current.write_text("")
        (plugins / "operating-doctrine~g2/hooks").symlink_to(
            Path(fmt.__file__).resolve().parents[3] / "hooks"
        )
        with mock.patch.object(fmt, "__file__", str(current)):
            for folder, binds in (
                ("operating-doctrine", True),
                ("operating-doctrine~g1", True),
                ("operating-doctrine~g2", True),
                ("operating-doctrine-copy", False),
                ("other-plugin", False),
                ("7288aba67a75", False),
            ):
                command = self.released_command("plan", plugins / folder / tail)
                events = self.journal(
                    rows
                    + pair("Bash", {"command": command}, fmt.PLAN_MARKER + json.dumps(plan), "p")
                )
                records = fmt.native_plan_records(
                    events, self.path, "synthetic", "authority", NAME, "home"
                )
                with self.subTest(folder=folder):
                    self.assertEqual(int(binds), len(records))
            old = self.released_command("verify", plugins / "operating-doctrine" / tail)
            self.assertIsNone(fmt.native_command(old, self.path))

    def test_a_truncated_candidate_record_closes_no_cycle(self):
        candidate = {
            "verified": True,
            "transport": "native_journal",
            "document_id": "synthetic",
            "name": NAME,
            "parents": ["home"],
            "native_transcript": str(self.path.resolve()),
            "url": "https://docs.google.com/document/d/synthetic/edit",
            "revision": "revision",
            "native_sha256": "observed",
            "content_sha256": "observed",
            "pdf_sha256": "observed",
        }
        rows = pair(
            "Bash",
            {"command": self.command("verify")},
            fmt.CANDIDATE_MARKER + json.dumps(candidate)[:120],
            "verify",
        )
        self.assertEqual(
            -1,
            fmt.native_completed_cycle(
                self.journal(rows), self.path, "synthetic", "authority", NAME, "home"
            ),
        )


if __name__ == "__main__":
    unittest.main()
