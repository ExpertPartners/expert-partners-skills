"""Synthetic transport and single-paragraph regressions. No company documents."""

import base64
import copy
import json
from pathlib import Path
import shlex
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

from test_native_cloud_transport import NAME, POLICY, document, fmt, pair
from test_scoped_sections import SelfApi, RULEBOOK, fmt as scoped_fmt, hook


class CloudBindingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.journal = self.root / "host-session.jsonl"
        self.spills = self.root / "spills"
        (self.spills / self.journal.stem).mkdir(parents=True)
        self.patcher = patch.object(fmt, "SPILL_ROOT", self.spills)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def events(self, rows):
        self.journal.write_text("".join(json.dumps(row) + "\n" for row in rows))
        return fmt.native_events(self.journal)

    def selected(self, rows, expected_revision=None):
        event = fmt.native_latest(self.events(rows), fmt.NATIVE_READ, "documentId", "synthetic")
        return fmt.native_document(event, "synthetic", expected_revision=expected_revision)

    def spill(self, doc=None, key="read", suffix="abc-123"):
        path = self.spills / self.journal.stem / f"mcp-Google_Docs-read_doc-123-{suffix}.txt"
        path.write_text(json.dumps({"content": doc or document()}))
        notice = (
            "Error: result (495,126 characters across 11,187 lines) exceeds maximum allowed "
            f"tokens. Output has been saved to {path}\nFormat guidance."
        )
        return path, pair(fmt.NATIVE_READ, {"documentId": "synthetic"}, notice, key)

    def test_paired_spill_and_content_envelope(self):
        _, rows = self.spill()
        event = self.events(rows)[0]
        self.assertEqual(document(), fmt.native_document(event, "synthetic"))
        self.assertEqual("read", event["id"])

    def test_host_notice_and_spill_variants_bind(self):
        path, rows = self.spill(suffix="aB_9-x")
        notice = rows[-1]["message"]["content"][0]["content"]
        for variant in (
            notice.replace(f"{path}\n", f"{path}.\n"),
            notice.replace(f"{path}\n", f"`{path}`\n"),
            notice.replace(f"{path}\nFormat guidance.", f"{path}"),
        ):
            changed = copy.deepcopy(rows)
            changed[-1]["message"]["content"][0]["content"] = variant
            with self.subTest(variant=variant):
                self.assertEqual(document(), self.selected(changed))
        for wrapped in (
            [{"type": "text", "text": json.dumps({"content": document()})}],
            {"structuredContent": {"content": document()}},
            {"result": document()},
            {"status": 200, "response": {"content": document()}},
            {"content": [{"type": "text", "text": json.dumps(document())}]},
        ):
            path.write_text(json.dumps(wrapped))
            with self.subTest(wrapped=list(wrapped) if isinstance(wrapped, dict) else "blocks"):
                self.assertEqual(document(), self.selected(rows))
        for bad in ([{"type": "text", "text": "{"}], {"isError": True}, {"status": 500}):
            path.write_text(json.dumps(bad))
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "missing or malformed"):
                self.selected(rows)

    def test_unbound_spill_names_the_failed_check(self):
        path, rows = self.spill()
        changed = copy.deepcopy(rows)
        changed[-1]["message"]["content"][0]["content"] = changed[-1]["message"]["content"][0][
            "content"
        ].replace("host-session/", "other-session/")
        with self.assertRaisesRegex(ValueError, r"failed: folder, resolved.*journal host-session"):
            self.selected(changed)

    def test_inline_content_envelope_uses_shared_parser(self):
        event = self.events(
            pair(fmt.NATIVE_READ, {"documentId": "synthetic"}, json.dumps({"content": document()}))
        )[0]
        self.assertEqual(document(), fmt.native_document(event, "synthetic"))
        self.assertEqual(document(), hook.tool_payload({"content": document()}))

    def test_wrong_tool_use_id_or_replayed_notice_refuses(self):
        _, rows = self.spill()
        wrong = copy.deepcopy(rows)
        wrong[-1]["message"]["content"][0]["tool_use_id"] = "other"
        for records in (wrong, rows + [rows[-1]]):
            with self.subTest(records=records), self.assertRaisesRegex(ValueError, "Unbound"):
                self.events(records)

    def test_missing_and_malformed_spills_fail_closed(self):
        path, rows = self.spill()
        path.unlink()
        with self.assertRaisesRegex(ValueError, "missing or malformed"):
            self.selected(rows)
        path.write_text('{"content":')
        with self.assertRaisesRegex(ValueError, "missing or malformed"):
            self.selected(rows)

    def test_wrong_document_and_missing_revision_refuse(self):
        for doc in (document("other"), {**document(), "revisionId": ""}):
            _, rows = self.spill(doc)
            with self.subTest(doc=doc), self.assertRaisesRegex(ValueError, "identity|revision"):
                self.selected(rows)

    def test_selected_saved_read_revision_must_match_current_cycle_write(self):
        _, rows = self.spill()
        write = pair(
            fmt.NATIVE_WRITE,
            {"documentId": "synthetic", "requests": []},
            json.dumps({"content": {"writeControl": {"requiredRevisionId": "new-revision"}}}),
            "write",
        )
        events = self.events(write + rows)
        with self.assertRaisesRegex(ValueError, "revision mismatch"):
            self.selected(write + rows, fmt.native_write_revision(events[0]))
        write[-1]["message"]["content"][0]["content"] = json.dumps(
            {"writeControl": {"requiredRevisionId": "synthetic-revision"}}
        )
        events = self.events(write + rows)
        self.assertEqual(
            document(), self.selected(write + rows, fmt.native_write_revision(events[0]))
        )

    def test_other_session_wrong_tool_and_symlink_paths_refuse(self):
        path, rows = self.spill()
        for replacement in (
            str(path).replace("host-session/", "other-session/"),
            str(path).replace("Google_Docs-read_doc", "Google_Drive-get_file_metadata"),
        ):
            changed = copy.deepcopy(rows)
            changed[-1]["message"]["content"][0]["content"] = changed[-1]["message"]["content"][0][
                "content"
            ].replace(str(path), replacement)
            with self.assertRaisesRegex(ValueError, "not bound"):
                self.selected(changed)
        content = path.read_text()
        path.unlink()
        other = self.root / "other.json"
        other.write_text(content)
        path.symlink_to(other)
        with self.assertRaisesRegex(ValueError, "not bound"):
            self.selected(rows)

    def test_bad_historical_or_unrelated_spills_do_not_poison_fresh_evidence(self):
        for state in ("missing", "malformed", "wrong-identity", "missing-revision"):
            for same_document in (True, False):
                path, rows = self.spill()
                if state == "missing":
                    path.unlink()
                elif state == "malformed":
                    path.write_text('{"content":')
                else:
                    doc = document("wrong") if state == "wrong-identity" else document()
                    if state == "missing-revision":
                        doc["revisionId"] = ""
                    path.write_text(json.dumps({"content": doc}))
                if not same_document:
                    rows[0]["message"]["content"][0]["input"]["documentId"] = "unrelated"
                rows += pair(
                    fmt.NATIVE_READ, {"documentId": "synthetic"}, json.dumps(document()), "fresh"
                )
                with self.subTest(state=state, same_document=same_document):
                    self.assertEqual(document(), self.selected(rows))

    def metadata(self):
        return {
            "id": "synthetic",
            "title": NAME,
            "parentId": "home",
            "viewUrl": "https://example.test/synthetic",
            "modifiedTime": "2026-12-01T00:00:00Z",
            "trashed": False,
            "mimeType": "application/vnd.google-apps.document",
        }

    def test_metadata_list_of_text_json_normalizes_without_inventing_identity(self):
        raw = [{"type": "text", "text": json.dumps(self.metadata())}]
        event = self.events(pair(fmt.NATIVE_META, {"fileId": "synthetic"}, raw))[0]
        meta = fmt.native_metadata(event, "synthetic")
        fmt.native_identity(meta, "synthetic", NAME, "home")
        self.assertEqual(NAME, meta["name"])
        self.assertEqual(["home"], meta["parents"])
        for change in (
            {"name": "conflict"},
            {"parents": ["other"]},
            {"parentId": ["not-a-string"]},
            {"id": "wrong"},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                fmt.native_metadata({**event, "data": {**self.metadata(), **change}}, "synthetic")
        canonical = {**meta}
        del canonical["title"], canonical["parentId"]
        self.assertEqual(canonical, fmt.native_metadata({**event, "data": canonical}, "synthetic"))

    def test_malformed_or_ambiguous_metadata_is_not_accepted(self):
        for raw in ('{"id":', [{"type": "text", "text": "{}"}] * 2):
            event = self.events(pair(fmt.NATIVE_META, {"fileId": "synthetic"}, raw))[0]
            with self.assertRaises(ValueError):
                fmt.native_identity(
                    fmt.native_metadata(event, "synthetic"), "synthetic", NAME, "home"
                )

    def test_explicit_pdf_bytes_bind_to_paired_request_and_result_identity(self):
        pdf = b"%PDF-1.7\nsynthetic transport bytes"
        data = {
            "fileId": "synthetic",
            "mimeType": "application/pdf",
            "base64": base64.b64encode(pdf).decode(),
        }
        event = self.events(pair(fmt.NATIVE_PDF, {"fileId": "synthetic"}, json.dumps(data)))[0]
        self.assertEqual(pdf, fmt.native_pdf(event, "synthetic"))
        for change in (
            {"fileId": "other"},
            {"mimeType": "text/plain"},
            {"base64": "bad!"},
            {"base64": base64.b64encode(b"not PDF").decode()},
            {"truncated": True},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                fmt.native_pdf({**event, "data": {**data, **change}}, "synthetic")
        with self.assertRaises(ValueError):
            fmt.native_pdf({**event, "args": {"fileId": "other"}}, "synthetic")

    def pdf_spill(self, pdf=b"%PDF-1.7\nsynthetic spilled bytes\n%%EOF\n", file_id="synthetic"):
        path = (
            self.spills
            / self.journal.stem
            / "mcp-Google_Drive-blob-1765000000000-aB3dE9-0a1b2c3d.pdf"
        )
        path.write_bytes(pdf)
        raw = [
            {
                "type": "text",
                "text": f"[Resource from Google_Drive at googledrive://file/{file_id}] Binary"
                f" content (application/pdf, 76.1KB) saved to {path}",
            },
            {"type": "text", "text": f'Downloaded Google Drive file "{NAME}"'},
        ]
        args = {"fileId": "synthetic", "exportMimeType": "application/pdf"}
        return path, pair(fmt.NATIVE_PDF, args, raw, "pdf")

    def spilled_pdf(self, rows):
        event = fmt.native_latest(self.events(rows), fmt.NATIVE_PDF, "fileId", "synthetic")
        return fmt.native_pdf(event, "synthetic")

    def test_observed_drive_pdf_spill_binds_to_this_journal_session(self):
        path, rows = self.pdf_spill()
        self.assertEqual(path.read_bytes(), self.spilled_pdf(rows))

    def test_drive_pdf_spill_refuses_unbound_or_damaged_files(self):
        path, rows = self.pdf_spill()
        notice = rows[-1]["message"]["content"][0]["content"][0]["text"]
        for replacement, error in (
            (str(path).replace("host-session/", "other-session/"), "failed: folder, resolved"),
            (str(path).replace("Google_Drive-blob", "Google_Docs-read_doc"), "failed: name"),
            ("googledrive://file/other]", "identity mismatch"),
        ):
            changed = copy.deepcopy(rows)
            original = (
                str(path) if "googledrive" not in replacement else "googledrive://file/synthetic]"
            )
            changed[-1]["message"]["content"][0]["content"][0]["text"] = notice.replace(
                original, replacement
            )
            with self.subTest(replacement=replacement), self.assertRaisesRegex(ValueError, error):
                self.spilled_pdf(changed)
        twice = copy.deepcopy(rows)
        twice[-1]["message"]["content"][0]["content"][1]["text"] = notice
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            self.spilled_pdf(twice)
        wrong_type = copy.deepcopy(rows)
        wrong_type[0]["message"]["content"][0]["input"]["exportMimeType"] = "text/plain"
        with self.assertRaisesRegex(ValueError, "UNSUPPORTED"):
            self.spilled_pdf(wrong_type)
        for content, error in (
            (b"not a PDF %%EOF", "not a PDF"),
            (b"%PDF-1.7\ncut off mid-stream", "incomplete"),
        ):
            path.write_bytes(content)
            with self.subTest(content=content), self.assertRaisesRegex(ValueError, error):
                self.spilled_pdf(rows)
        path.unlink()
        with self.assertRaisesRegex(ValueError, "missing"):
            self.spilled_pdf(rows)
        other = self.root / "elsewhere.pdf"
        other.write_bytes(b"%PDF-1.7\n%%EOF\n")
        path.symlink_to(other)
        with self.assertRaisesRegex(ValueError, "failed: .*symlink"):
            self.spilled_pdf(rows)

    def test_plan_consumes_observed_spill_and_metadata_shapes(self):
        _, rows = self.spill()
        rows += pair(
            fmt.NATIVE_READ,
            {"documentId": "authority"},
            json.dumps({"content": document("authority", [POLICY])}),
            "authority",
        )
        rows += pair(
            fmt.NATIVE_META,
            {"fileId": "synthetic"},
            [{"type": "text", "text": json.dumps(self.metadata())}],
            "meta",
        )
        self.events(rows)
        plan = fmt.native_plan(self.journal, "synthetic", "authority", NAME, "home")
        self.assertEqual("style", plan["stage"])
        self.assertEqual(
            "synthetic-revision", plan["mutation"]["writeControl"]["requiredRevisionId"]
        )

    def test_new_plan_accepts_current_revision_after_an_older_native_write(self):
        _, rows = self.spill()
        rows = (
            pair(
                fmt.NATIVE_WRITE,
                {"documentId": "synthetic", "requests": []},
                json.dumps({"revisionId": "old-revision"}),
                "old-write",
            )
            + rows
        )
        rows += pair(
            fmt.NATIVE_READ,
            {"documentId": "authority"},
            json.dumps(document("authority", [POLICY])),
            "authority",
        )
        rows += pair(fmt.NATIVE_META, {"fileId": "synthetic"}, json.dumps(self.metadata()), "meta")
        self.events(rows)
        plan = fmt.native_plan(self.journal, "synthetic", "authority", NAME, "home")
        self.assertEqual(
            "synthetic-revision", plan["mutation"]["writeControl"]["requiredRevisionId"]
        )

    def test_synthetic_verify_binds_pdf_between_unchanged_native_reads(self):
        _, rows = self.spill()
        authority = document("authority", [POLICY])
        rows += pair(
            fmt.NATIVE_READ, {"documentId": "authority"}, json.dumps(authority), "authority"
        )
        rows += pair(fmt.NATIVE_META, {"fileId": "synthetic"}, json.dumps(self.metadata()), "meta")
        self.events(rows)
        plan = fmt.native_plan(self.journal, "synthetic", "authority", NAME, "home")
        command = shlex.join(
            [
                "python3",
                str(Path(fmt.__file__).resolve()),
                "--native-transcript",
                str(self.journal),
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
        )
        rows += pair("Bash", {"command": command}, fmt.PLAN_MARKER + json.dumps(plan), "plan")
        rows += pair(
            fmt.NATIVE_WRITE,
            plan["mutation"],
            json.dumps({"writeControl": {"requiredRevisionId": "styled"}}),
            "write",
        )
        saved = document()
        saved["revisionId"] = "styled"
        by_start = {p["startIndex"]: p["paragraph"] for p in fmt.paragraphs(saved)}
        for request in plan["mutation"]["requests"]:
            key = next(iter(request))
            value = request[key]
            para = by_start[value["range"]["startIndex"]]
            if key == "updateParagraphStyle":
                para["paragraphStyle"].update(value["paragraphStyle"])
            else:
                para["elements"][0]["textRun"]["textStyle"] = value["textStyle"]
        rows += pair(fmt.NATIVE_READ, {"documentId": "synthetic"}, json.dumps(saved), "saved")
        authority["revisionId"] = "different-opaque-token"
        rows += pair(
            fmt.NATIVE_READ, {"documentId": "authority"}, json.dumps(authority), "authority-after"
        )
        pdf = b"%PDF-1.7\nsynthetic transport bytes"
        rows += pair(
            fmt.NATIVE_PDF,
            {"fileId": "synthetic"},
            json.dumps(
                {
                    "fileId": "synthetic",
                    "mimeType": "application/pdf",
                    "base64": base64.b64encode(pdf).decode(),
                }
            ),
            "pdf",
        )
        rows += pair(
            fmt.NATIVE_META, {"fileId": "synthetic"}, json.dumps(self.metadata()), "meta-after"
        )
        rows += pair(fmt.NATIVE_READ, {"documentId": "synthetic"}, json.dumps(saved), "terminal")
        self.events(rows)
        with patch.object(fmt, "verify_pdf") as rendered:
            receipt = fmt.native_verify(self.journal, "synthetic", "authority", NAME, "home")
        self.assertTrue(receipt["verified"])
        self.assertEqual("different-opaque-token", receipt["rulebook_revision"])
        rendered.assert_called_once_with(pdf, saved, fmt.policy(POLICY))
        spilled, spill_rows = self.pdf_spill()
        at = next(
            i
            for i, row in enumerate(rows)
            if any(b.get("id") == "pdf" for b in row["message"]["content"])
        )
        spill_journal = rows[:at] + spill_rows + rows[at + 2 :]
        self.events(spill_journal)
        with patch.object(fmt, "verify_pdf") as rendered:
            receipt = fmt.native_verify(self.journal, "synthetic", "authority", NAME, "home")
        self.assertTrue(receipt["verified"])
        rendered.assert_called_once_with(spilled.read_bytes(), saved, fmt.policy(POLICY))
        self.events(rows)
        valid_rows = copy.deepcopy(rows)
        for field, value, message in (
            ("authority_read_id", "missing", "authority read is missing"),
            ("rulebook_native_sha256", "wrong", "digest disagrees"),
        ):
            changed_rows = copy.deepcopy(valid_rows)
            changed_plan = {**plan, field: value}
            changed_rows[7]["message"]["content"][0]["content"] = fmt.PLAN_MARKER + json.dumps(
                changed_plan
            )
            self.events(changed_rows)
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, message):
                fmt.native_verify(self.journal, "synthetic", "authority", NAME, "home")
        changed_rows = copy.deepcopy(valid_rows)
        changed_authority = document("authority", [POLICY.replace("1.5", "1.6")])
        changed_rows[13]["message"]["content"][0]["content"] = json.dumps(changed_authority)
        self.events(changed_rows)
        with self.assertRaisesRegex(ValueError, "Rulebook changed during formatting"):
            fmt.native_verify(self.journal, "synthetic", "authority", NAME, "home")
        saved["revisionId"] = "concurrent"
        rows[-1]["message"]["content"][0]["content"] = json.dumps(saved)
        self.events(rows)
        with self.assertRaisesRegex(ValueError, "changed across PDF"):
            fmt.native_verify(self.journal, "synthetic", "authority", NAME, "home")


class ExactParagraphTests(unittest.TestCase):
    def setUp(self):
        self.api = SelfApi()
        self.item = scoped_fmt.paragraphs(self.api.doc)[2]
        self.selector = {
            "documentId": "rulebook",
            "revisionId": "r0",
            "startIndex": self.item["startIndex"],
            "endIndex": self.item["endIndex"],
            "text": scoped_fmt.text_of(self.item),
        }

    def run_format(self, selector=None):
        with patch.object(scoped_fmt, "verify_pdf"):
            return scoped_fmt.format_doc(
                self.api,
                "rulebook",
                "rulebook",
                RULEBOOK,
                "home",
                exact_paragraph=self.selector if selector is None else selector,
            )

    def test_exact_normal_paragraph_preserves_all_outside_bytes_and_its_text(self):
        before = scoped_fmt.outside_content(self.api.doc, {self.item["startIndex"]})
        receipt = self.run_format()
        self.assertTrue(receipt["self_authority"])
        self.assertEqual(self.selector, receipt["scope"]["exact_paragraph"])
        self.assertEqual(1, receipt["scope"]["paragraphs"])
        self.assertEqual(
            before, scoped_fmt.outside_content(self.api.doc, {self.item["startIndex"]})
        )
        self.assertEqual(self.selector["text"], scoped_fmt.text_of(self.item))
        self.assertEqual("NORMAL_TEXT", self.item["paragraph"]["paragraphStyle"]["namedStyleType"])
        touched = [r[next(iter(r))]["range"] for b in self.api.writes for r in b["requests"]]
        self.assertEqual(2, len(touched))
        self.assertTrue(all(r["startIndex"] == self.selector["startIndex"] for r in touched))

    def test_text_range_identity_or_stale_revision_refuses_before_write(self):
        for change in (
            {"text": self.selector["text"].rstrip("\n")},
            {"startIndex": 999},
            {"endIndex": self.selector["endIndex"] + 1},
            {"revisionId": "stale"},
            {"documentId": "other"},
            {"text": " "},
            {"startIndex": True},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.run_format({**self.selector, **change})
            self.assertEqual([], self.api.writes)

    def test_exact_paragraph_without_title_preserves_h1_and_outside_bytes(self):
        first = scoped_fmt.paragraphs(self.api.doc)[0]
        first["paragraph"]["paragraphStyle"]["namedStyleType"] = "HEADING_1"
        self.test_exact_normal_paragraph_preserves_all_outside_bytes_and_its_text()
        self.assertEqual("HEADING_1", first["paragraph"]["paragraphStyle"]["namedStyleType"])

    def test_section_scope_without_title_preserves_first_line_and_outside_bytes(self):
        first = scoped_fmt.paragraphs(self.api.doc)[0]
        first["paragraph"]["paragraphStyle"]["namedStyleType"] = "HEADING_1"
        scope = scoped_fmt.section_scope(self.api.doc, ["Human managers."])
        self.assertNotIn(first["startIndex"], scope)
        before = scoped_fmt.outside_content(self.api.doc, scope)
        with patch.object(scoped_fmt, "verify_pdf"):
            receipt = scoped_fmt.format_doc(
                self.api, "rulebook", "rulebook", RULEBOOK, "home", ["Human managers."]
            )
        self.assertTrue(receipt["verified"])
        self.assertEqual(
            {"section_prefixes": ["Human managers."], "paragraphs": len(scope)}, receipt["scope"]
        )
        self.assertEqual("HEADING_1", first["paragraph"]["paragraphStyle"]["namedStyleType"])
        self.assertEqual(before, scoped_fmt.outside_content(self.api.doc, scope))
        touched = {
            r[next(iter(r))]["range"]["startIndex"] for b in self.api.writes for r in b["requests"]
        }
        self.assertEqual(scope, touched)

    def test_first_normal_paragraph_is_not_promoted_and_pdf_checks_body_size(self):
        self.item = scoped_fmt.paragraphs(self.api.doc)[0]
        self.item["paragraph"]["paragraphStyle"]["namedStyleType"] = "NORMAL_TEXT"
        self.selector.update(
            startIndex=self.item["startIndex"],
            endIndex=self.item["endIndex"],
            text=scoped_fmt.text_of(self.item),
        )
        before = scoped_fmt.outside_content(self.api.doc, {self.item["startIndex"]})
        self.run_format()
        self.assertEqual("NORMAL_TEXT", self.item["paragraph"]["paragraphStyle"]["namedStyleType"])
        self.assertEqual(
            before, scoped_fmt.outside_content(self.api.doc, {self.item["startIndex"]})
        )
        selected_size = 11
        doc = self.api.doc

        class Page:
            def get(self, key, default):
                return default

            def extract_text(self, visitor_text):
                for index, item in enumerate(scoped_fmt.paragraphs(doc)):
                    visitor_text(
                        scoped_fmt.text_of(item),
                        [1, 0, 0, 1, 0, 0],
                        [1, 0, 0, -1, 0, 0],
                        {"/BaseFont": "/Poppins-Regular" if index == 0 else "/Legacy"},
                        selected_size if index == 0 else 9,
                    )

        fake = types.SimpleNamespace(PdfReader=lambda _: types.SimpleNamespace(pages=[Page()]))
        with patch.dict(sys.modules, {"pypdf": fake}):
            scoped_fmt.verify_pdf(b"pdf", doc, scoped_fmt.policy(POLICY), {self.item["startIndex"]})
            selected_size = 22
            with self.assertRaises(ValueError):
                scoped_fmt.verify_pdf(
                    b"pdf", doc, scoped_fmt.policy(POLICY), {self.item["startIndex"]}
                )

    def test_self_authority_policy_and_version_checks_still_apply(self):
        self.api.bump_on_meta = 4
        with self.assertRaisesRegex(ValueError, "pinned policy read"):
            self.run_format()
        self.assertEqual([], self.api.writes)

    def test_no_retry_after_revision_drift(self):
        with patch.object(
            scoped_fmt, "batch_update", side_effect=scoped_fmt.RevisionMismatch()
        ) as write:
            with self.assertRaisesRegex(ValueError, "Exact paragraph revision changed"):
                self.run_format()
        self.assertEqual(1, write.call_count)

    def test_list_paragraph_refuses_before_write_or_glyph_side_effects(self):
        self.item["paragraph"]["bullet"] = {"listId": "existing"}
        with self.assertRaisesRegex(ValueError, "cannot select a list item"):
            self.run_format()
        self.assertEqual([], self.api.writes)

    def test_outside_nonparagraph_element_change_is_detected(self):
        original = self.api.json

        def mutate(url, method="GET", body=None):
            result = original(url, method, body)
            if method == "POST":
                scoped_fmt.body_of(self.api.doc)["content"][0]["sectionBreak"]["changed"] = True
            return result

        with patch.object(self.api, "json", side_effect=mutate):
            with self.assertRaisesRegex(ValueError, "outside content bytes"):
                self.run_format()

    def test_hook_binds_selector_and_refuses_mixed_or_duplicate_scopes(self):
        base = (
            f"python3 {hook.FORMATTER} --document-id rulebook --rulebook-id rulebook "
            f"--name {shlex.quote(RULEBOOK)} --parent-id home --subject authorized --adapter /a.py"
        )
        extra = " --exact-paragraph " + shlex.quote(json.dumps(self.selector))
        self.assertEqual(self.selector, hook.formatter_args(base + extra)["--exact-paragraph"])
        for suffix in (
            extra + extra,
            extra + " --section-prefix Heading",
            " --exact-paragraph bad",
        ):
            self.assertIsNone(hook.formatter_args(base + suffix))

    def test_hook_receipt_requires_same_exact_selector(self):
        from test_native_save import call
        import test_native_save as original

        base = original.FORMAT["command"]
        command = base + " --exact-paragraph " + shlex.quote(json.dumps(self.selector))
        payload = json.loads(original.RECEIPT.split(hook.MARKER)[1])
        payload["scope"] = {"exact_paragraph": self.selector, "paragraphs": 1}
        with tempfile.TemporaryDirectory() as tmp:
            transcript = Path(tmp) / "host.jsonl"
            for matches in (True, False):
                result = copy.deepcopy(payload)
                if not matches:
                    result["scope"]["exact_paragraph"]["text"] = "different\n"
                transcript.write_text(
                    "".join(
                        json.dumps({"type": row["role"], "message": row}) + "\n"
                        for row in call(
                            "Bash", {"command": command}, hook.MARKER + json.dumps(result)
                        )
                    )
                )
                receipts = hook.evidence(hook.records(transcript), transcript)[2]
                self.assertEqual(1 if matches else 0, len(receipts))


if __name__ == "__main__":
    unittest.main()
