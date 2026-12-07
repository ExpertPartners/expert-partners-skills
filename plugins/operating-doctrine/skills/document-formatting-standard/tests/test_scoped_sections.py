import copy
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[3]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


hook = load("native_save_scoped", ROOT / "hooks/native_save.py")
fmt = load(
    "format_native_doc_scoped",
    Path(__file__).resolve().parents[1] / "scripts/format_native_doc.py",
)
NAME = "[HQ][V1.0] Synthetic Decision Log"
POLICY = (
    "Document formatting. Line spacing is 1.5. 12 points after each body paragraph, "
    "headings take 18 points above and 6 points below. Bullet and numbered items take 6 "
    "points after, and the last item in a list takes 12 points. Poppins throughout, "
    "at Title 22, Heading 1 17, Heading 2 13, and body 11. Brand Blue #2757CF.\n"
)
ENTRY = "December 5, 2026. Week 6 closure"


def para(text, start, style="NORMAL_TEXT", **text_style):
    run = {"content": text}
    if text_style:
        run["textStyle"] = text_style
    return {
        "startIndex": start,
        "endIndex": start + fmt.utf16(text),
        "paragraph": {
            "paragraphStyle": {"namedStyleType": style},
            "elements": [{"textRun": run}],
        },
    }


def log_doc():
    rows = [
        ("Synthetic Decision Log\n", "TITLE"),
        ("December 2026\n", "HEADING_1"),
        (ENTRY + "\n", "HEADING_2"),
        ("Decision text for the newest entry.\n", "NORMAL_TEXT"),
        ("A second paragraph in the same entry.\n", "NORMAL_TEXT"),
        ("December 4, 2026. Older entry\n", "HEADING_2"),
        ("Older text keeps its historical style.\n", "NORMAL_TEXT"),
        ("November 2026\n", "HEADING_1"),
        ("November 30, 2026. Oldest entry\n", "HEADING_2"),
        ("Oldest text.\n", "NORMAL_TEXT"),
    ]
    content, index = [{"sectionBreak": {}, "startIndex": 0, "endIndex": 1}], 1
    for text, style in rows:
        # Outside paragraphs carry legacy, off-standard styling the scoped run must not touch.
        content.append(para(text, index, style, fontSize={"magnitude": 9, "unit": "PT"}))
        index = content[-1]["endIndex"]
    return {
        "documentId": "synthetic",
        "revisionId": "r0",
        "documentStyle": {
            "pageSize": {
                "width": {"magnitude": 612, "unit": "PT"},
                "height": {"magnitude": 792, "unit": "PT"},
            }
        },
        "body": {"content": content},
    }


def starts(doc, *texts):
    return {p["startIndex"] for p in fmt.paragraphs(doc) if fmt.text_of(p).strip() in texts}


class SectionScopeTests(unittest.TestCase):
    def test_section_runs_to_the_next_heading_at_its_level(self):
        doc = log_doc()
        scope = fmt.section_scope(doc, [ENTRY])
        self.assertEqual(
            starts(
                doc,
                ENTRY,
                "Decision text for the newest entry.",
                "A second paragraph in the same entry.",
            ),
            scope,
        )

    def test_a_deeper_matching_heading_stays_inside_the_open_section(self):
        doc = log_doc()
        scope = fmt.section_scope(doc, ["December 2026", "December 4, 2026."])
        self.assertEqual(
            starts(
                doc,
                "December 2026",
                ENTRY,
                "Decision text for the newest entry.",
                "A second paragraph in the same entry.",
                "December 4, 2026. Older entry",
                "Older text keeps its historical style.",
            ),
            scope,
        )

    def test_scoped_run_leaves_an_untitled_first_line_outside_the_scope(self):
        doc = log_doc()
        content = doc["body"]["content"]
        content[1]["paragraph"]["paragraphStyle"]["namedStyleType"] = "HEADING_2"
        content[1]["paragraph"]["elements"][0]["textRun"]["content"] = "Untitled\n"
        with self.assertRaisesRegex(ValueError, "first line outside"):
            fmt.style_requests(doc, fmt.policy(POLICY), NAME, fmt.section_scope(doc, ["Untitled"]))
        scope = fmt.section_scope(doc, [ENTRY])
        requests = fmt.style_requests(doc, fmt.policy(POLICY), NAME, scope)
        self.assertEqual(scope, {r[next(iter(r))]["range"]["startIndex"] for r in requests})
        self.assertNotIn(1, scope)

    def test_outside_bytes_mask_scoped_table_cells_only(self):
        doc = log_doc()
        cell = para("Cell text\n", 500)
        other = para("Other cell\n", 600)
        doc["body"]["content"].insert(
            -1,
            {
                "startIndex": 499,
                "endIndex": 700,
                "table": {
                    "tableRows": [{"tableCells": [{"content": [cell]}, {"content": [other]}]}]
                },
            },
        )
        before = fmt.outside_content(doc, {500})
        cell["paragraph"]["paragraphStyle"]["namedStyleType"] = "HEADING_2"
        self.assertEqual(before, fmt.outside_content(doc, {500}))
        other["paragraph"]["paragraphStyle"]["namedStyleType"] = "HEADING_2"
        self.assertNotEqual(before, fmt.outside_content(doc, {500}))

    def test_outside_bytes_ignore_glyph_styles_of_scoped_lists_only(self):
        doc = log_doc()
        scope = fmt.section_scope(doc, [ENTRY])
        item = next(
            p
            for p, _ in fmt.walk(doc["body"]["content"])
            if p["startIndex"] in scope
            and p["paragraph"].get("paragraphStyle", {}).get("namedStyleType") == "NORMAL_TEXT"
        )
        item["paragraph"]["bullet"] = {"listId": "scoped"}
        level = {"glyphType": "DECIMAL", "textStyle": {"fontSize": {"magnitude": 11}}}
        doc["lists"] = {
            "scoped": {"listProperties": {"nestingLevels": [copy.deepcopy(level)]}},
            "other": {"listProperties": {"nestingLevels": [copy.deepcopy(level)]}},
        }
        before = fmt.outside_content(doc, scope)
        scoped = doc["lists"]["scoped"]["listProperties"]["nestingLevels"][0]
        scoped["textStyle"] = {"fontSize": {"magnitude": 13}}
        self.assertEqual(before, fmt.outside_content(doc, scope))
        scoped["glyphType"] = "ALPHA"
        self.assertNotEqual(before, fmt.outside_content(doc, scope))
        scoped["glyphType"] = "DECIMAL"
        doc["lists"]["other"]["listProperties"]["nestingLevels"][0]["textStyle"] = {}
        self.assertNotEqual(before, fmt.outside_content(doc, scope))

    def test_tables_outside_the_scope_do_not_block_it(self):
        doc = log_doc()
        scope = fmt.section_scope(doc, [ENTRY])
        outside = max(p["startIndex"] for p in fmt.paragraphs(doc))
        doc["body"]["content"][-1]["paragraph"]["bullet"] = {"listId": "l"}
        with patch.object(fmt, "table_starts", return_value={outside}):
            fmt.style_requests(doc, fmt.policy(POLICY), NAME, scope)
            with self.assertRaisesRegex(ValueError, "inside table cells"):
                fmt.style_requests(doc, fmt.policy(POLICY), NAME)

    def test_a_higher_heading_ends_the_section(self):
        doc = log_doc()
        scope = fmt.section_scope(doc, ["December 4, 2026."])
        self.assertEqual(
            starts(doc, "December 4, 2026. Older entry", "Older text keeps its historical style."),
            scope,
        )

    def test_several_prefixes_and_missing_prefix(self):
        doc = log_doc()
        both = fmt.section_scope(doc, [ENTRY, "November 30, 2026."])
        self.assertEqual(5, len(both))
        with self.assertRaisesRegex(ValueError, "No heading section starts with"):
            fmt.section_scope(doc, [ENTRY, "January 1, 2027."])
        with self.assertRaisesRegex(ValueError, "nonempty section heading prefix"):
            fmt.section_scope(doc, [" "])

    def test_body_text_never_opens_a_section(self):
        doc = log_doc()
        with self.assertRaisesRegex(ValueError, "No heading section"):
            fmt.section_scope(doc, ["Decision text"])

    def test_style_requests_touch_only_the_scope(self):
        doc = log_doc()
        scope = fmt.section_scope(doc, [ENTRY])
        requests = fmt.style_requests(doc, fmt.policy(POLICY), NAME, scope)
        touched = {r[next(iter(r))]["range"]["startIndex"] for r in requests}
        self.assertEqual(scope, touched)
        self.assertNotIn(1, touched)


class Api:
    def __init__(self):
        self.doc = log_doc()
        self.writes = []
        self.revision = 0

    def request(self, url, *args):
        return POLICY

    def sleep(self, seconds):
        pass

    def json(self, url, method="GET", body=None):
        if method == "POST":
            self.writes.append(body)
            by_start = {p["startIndex"]: p for p in fmt.paragraphs(self.doc)}
            for request in body["requests"]:
                kind = next(iter(request))
                update = request[kind]
                item = by_start[update["range"]["startIndex"]]["paragraph"]
                if kind == "updateParagraphStyle":
                    item["paragraphStyle"].update(update["paragraphStyle"])
                elif kind == "updateTextStyle":
                    for run in item["elements"]:
                        run["textRun"]["textStyle"] = copy.deepcopy(update["textStyle"])
                else:
                    raise AssertionError(f"Scoped run sent {kind}")
            self.revision += 1
            self.doc["revisionId"] = f"r{self.revision}"
            return {"writeControl": {"requiredRevisionId": self.doc["revisionId"]}}
        if urlsplit(url).hostname == "docs.googleapis.com":
            return copy.deepcopy(self.doc)
        return {
            "id": "authority" if "/authority" in url else "synthetic",
            "name": NAME,
            "parents": ["home"],
            "mimeType": "application/vnd.google-apps.document",
            "trashed": False,
            "version": "1",
        }

    def pdf(self, document_id):
        return b"native export"


class ScopedFormatTests(unittest.TestCase):
    def run_scoped(self, api, sections):
        seen = {}

        def pdf(pdf, doc, spec, scope=None):
            seen["scope"] = scope

        with patch.object(fmt, "verify_pdf", side_effect=pdf):
            receipt = fmt.format_doc(api, "synthetic", "authority", NAME, "home", sections)
        return receipt, seen

    def test_scoped_run_styles_one_entry_and_leaves_the_rest_identical(self):
        api = Api()
        original = copy.deepcopy(api.doc)
        scope = fmt.section_scope(original, [ENTRY])
        receipt, seen = self.run_scoped(api, [ENTRY])
        self.assertTrue(receipt["verified"])
        self.assertEqual({"section_prefixes": [ENTRY], "paragraphs": 3}, receipt["scope"])
        self.assertEqual(scope, seen["scope"])
        for old, new in zip(fmt.paragraphs(original), fmt.paragraphs(api.doc)):
            if old["startIndex"] in scope:
                self.assertEqual(
                    13
                    if new["paragraph"]["paragraphStyle"]["namedStyleType"] == "HEADING_2"
                    else 11,
                    new["paragraph"]["elements"][0]["textRun"]["textStyle"]["fontSize"][
                        "magnitude"
                    ],
                )
            else:
                self.assertEqual(old, new)
        sent = [r for body in api.writes for r in body["requests"]]
        self.assertFalse(any("insertText" in r or "deleteContentRange" in r for r in sent))

    def test_unscoped_verification_still_sees_the_legacy_paragraphs(self):
        api = Api()
        self.run_scoped(api, [ENTRY])
        with self.assertRaises(ValueError):
            fmt.verify_native(api.doc, fmt.policy(POLICY), NAME)
        scope = fmt.section_scope(api.doc, [ENTRY])
        fmt.verify_native(api.doc, fmt.policy(POLICY), NAME, scope)

    def test_missing_section_refuses_before_any_write(self):
        api = Api()
        with self.assertRaisesRegex(ValueError, "No heading section"):
            self.run_scoped(api, ["January 1, 2027."])
        self.assertEqual([], api.writes)

    def test_pdf_check_skips_sizes_outside_the_scope(self):
        doc = log_doc()
        scope = fmt.section_scope(doc, [ENTRY])
        spec = fmt.policy(POLICY)
        spans = []
        for p in fmt.paragraphs(doc):
            named = p["paragraph"]["paragraphStyle"]["namedStyleType"]
            size = spec["sizes"][named] if p["startIndex"] in scope else 9
            spans.append((fmt.text_of(p), "/Poppins-Regular", size))

        class Page:
            def get(self, key, default):
                return default

            def extract_text(self, visitor_text):
                for text, font, size in spans:
                    visitor_text(
                        text, [1, 0, 0, 1, 0, 0], [1, 0, 0, -1, 0, 0], {"/BaseFont": font}, size
                    )

        fake = types.SimpleNamespace(PdfReader=lambda _: types.SimpleNamespace(pages=[Page()]))
        with patch.dict(sys.modules, {"pypdf": fake}):
            fmt.verify_pdf(b"pdf", doc, spec, scope)
            with self.assertRaises(ValueError):
                fmt.verify_pdf(b"pdf", doc, spec)
        spans[3] = (spans[3][0], "/Poppins-Regular", 9)
        with patch.dict(sys.modules, {"pypdf": fake}):
            with self.assertRaises(ValueError):
                fmt.verify_pdf(b"pdf", doc, spec, scope)


class HookArgsTests(unittest.TestCase):
    BASE = (
        f"python3 {hook.FORMATTER} --document-id synthetic --name '{NAME}' --parent-id home "
        "--rulebook-id authority --subject authorized --adapter /existing/server.py"
    )

    def test_unscoped_command_is_unchanged(self):
        args = hook.formatter_args(self.BASE)
        self.assertEqual("synthetic", args["--document-id"])
        self.assertNotIn("--section-prefix", args)

    def test_repeated_section_prefixes_are_collected(self):
        args = hook.formatter_args(
            self.BASE + f" --section-prefix '{ENTRY}' --section-prefix 'November 30, 2026.'"
        )
        self.assertEqual([ENTRY, "November 30, 2026."], args["--section-prefix"])
        self.assertEqual(["synthetic", NAME], hook.write_targets("Execute", {"command": self.BASE}))

    def test_other_flags_and_duplicates_still_refuse(self):
        for extra in [" --phase plan", " --document-id other", " --section-prefix"]:
            with self.subTest(extra=extra):
                self.assertIsNone(hook.formatter_args(self.BASE + extra))


RULEBOOK = "[HQ][V1.0] Synthetic Rulebook"
SECTION = "Human managers."


def rulebook_doc():
    doc = {**log_doc(), "documentId": "rulebook"}
    content = doc["body"]["content"]
    rows = [
        ("Synthetic Rulebook\n", "TITLE"),
        (SECTION + "\n", "HEADING_2"),
        ("Every AI worker has a named human manager.\n", "NORMAL_TEXT"),
        ("Formatting\n", "HEADING_2"),
        (POLICY, "NORMAL_TEXT"),
    ]
    content[1:], index = [], 1
    for text, style in rows:
        content.append(para(text, index, style, fontSize={"magnitude": 9, "unit": "PT"}))
        index = content[-1]["endIndex"]
    # A real includeTabsContent read carries the body inside its single tab.
    tab = {"body": doc.pop("body"), "documentStyle": doc.pop("documentStyle")}
    return {**doc, "tabs": [{"documentTab": tab}]}


class SelfApi(Api):
    """The Rulebook as both target and authority, with a Drive version that writes bump."""

    def __init__(self, export=POLICY, bump_on_meta=None):
        super().__init__()
        self.doc = rulebook_doc()
        self.export = export
        self.version = 7
        self.meta_reads = 0
        self.bump_on_meta = bump_on_meta

    def request(self, url, *args):
        return self.export

    def json(self, url, method="GET", body=None):
        result = super().json(url, method, body)
        if method == "POST":
            self.version += 1
            return result
        if urlsplit(url).hostname == "docs.googleapis.com":
            return result
        self.meta_reads += 1
        if self.meta_reads == self.bump_on_meta:
            self.version += 1
        return {**result, "id": "rulebook", "name": RULEBOOK, "version": str(self.version)}


class SelfAuthorityTests(unittest.TestCase):
    def run_self(self, api, sections):
        with patch.object(fmt, "verify_pdf"):
            return fmt.format_doc(api, "rulebook", "rulebook", RULEBOOK, "home", sections)

    def test_whole_document_self_run_refuses_before_any_write(self):
        api = SelfApi()
        with self.assertRaisesRegex(ValueError, "only in scoped sections"):
            self.run_self(api, None)
        self.assertEqual([], api.writes)

    def test_scoped_self_run_styles_the_section_against_the_pinned_policy(self):
        api = SelfApi()
        original = copy.deepcopy(api.doc)
        scope = fmt.section_scope(original, [SECTION])
        receipt = self.run_self(api, [SECTION])
        self.assertTrue(receipt["verified"])
        self.assertTrue(receipt["self_authority"])
        self.assertEqual("7", receipt["rulebook_version"])
        self.assertEqual({"section_prefixes": [SECTION], "paragraphs": 2}, receipt["scope"])
        self.assertEqual(1, len(api.writes))
        for old, new in zip(fmt.paragraphs(original), fmt.paragraphs(api.doc)):
            if old["startIndex"] not in scope:
                self.assertEqual(old, new)
        self.assertEqual(fmt.policy(POLICY), fmt.policy(fmt.native_authority_text(api.doc)))

    def test_rulebook_version_moving_after_the_policy_read_refuses(self):
        api = SelfApi(bump_on_meta=4)
        with self.assertRaisesRegex(ValueError, "pinned policy read"):
            self.run_self(api, [SECTION])
        self.assertEqual([], api.writes)

    def test_native_text_policy_differing_from_the_pinned_read_refuses(self):
        api = SelfApi(export=POLICY.replace("Line spacing is 1.5", "Line spacing is 1.15"))
        with self.assertRaisesRegex(ValueError, "pinned policy read"):
            self.run_self(api, [SECTION])
        self.assertEqual([], api.writes)

    def test_revision_mismatch_on_its_own_authority_never_retries(self):
        api = SelfApi()
        calls = []

        def mismatch(*args, **kwargs):
            calls.append(args)
            raise fmt.RevisionMismatch("newer revision")

        with patch.object(fmt, "batch_update", side_effect=mismatch):
            with self.assertRaisesRegex(ValueError, "changed under its own formatting run"):
                self.run_self(api, [SECTION])
        self.assertEqual(1, len(calls))

    def test_native_journal_still_refuses_its_own_authority(self):
        with self.assertRaisesRegex(ValueError, "--section-prefix"):
            fmt.native_plan("/nonexistent", "rulebook", "rulebook", RULEBOOK, "home")

    def test_other_documents_keep_the_retrying_unpinned_path(self):
        receipt = ScopedFormatTests().run_scoped(Api(), [ENTRY])[0]
        self.assertNotIn("self_authority", receipt)


class VerifyOnlyTests(unittest.TestCase):
    """--verify-only reads, exports and checks a named scope but never writes."""

    def verify(self, api, sections=None, exact_paragraph=None, document_id="synthetic"):
        seen = {}

        def pdf(pdf, doc, spec, scope=None):
            seen["scope"] = scope

        authority = "rulebook" if document_id == "rulebook" else "authority"
        name = RULEBOOK if document_id == "rulebook" else NAME
        with (
            patch.object(fmt, "verify_pdf", side_effect=pdf),
            patch.object(fmt, "batch_update", side_effect=AssertionError("batch_update called")),
        ):
            receipt = fmt.verify_scope(
                api, document_id, authority, name, "home", sections, exact_paragraph
            )
        return receipt, seen

    def formatted(self):
        api = Api()
        ScopedFormatTests().run_scoped(api, [ENTRY])
        api.writes = []
        return api

    def test_formatted_scope_verifies_with_zero_writes(self):
        api = self.formatted()
        before = copy.deepcopy(api.doc)
        receipt, seen = self.verify(api, [ENTRY])
        self.assertTrue(receipt["verified"])
        self.assertTrue(receipt["verify_only"])
        self.assertEqual(0, receipt["writes"])
        self.assertEqual({"section_prefixes": [ENTRY], "paragraphs": 3}, receipt["scope"])
        self.assertEqual(fmt.section_scope(before, [ENTRY]), seen["scope"])
        self.assertEqual(before["revisionId"], receipt["revision"])
        self.assertEqual([], api.writes)
        self.assertEqual(before, api.doc)

    def test_unformatted_scope_fails_and_leaves_the_doc_unchanged(self):
        api = Api()
        before = copy.deepcopy(api.doc)
        with self.assertRaises(ValueError):
            self.verify(api, [ENTRY])
        self.assertEqual([], api.writes)
        self.assertEqual(before, api.doc)

    def test_whole_document_verification_is_refused(self):
        api = self.formatted()
        for empty in (None, []):
            with self.subTest(sections=empty):
                with self.assertRaisesRegex(ValueError, "named scope"):
                    self.verify(api, empty)
        self.assertEqual([], api.writes)

    def test_read_only_view_refuses_every_write(self):
        api = Api()
        view = fmt.ReadOnly(api)
        for method in ("POST", "PATCH", "PUT"):
            with self.subTest(method=method):
                with self.assertRaisesRegex(ValueError, "refused a write"):
                    view.json("https://docs.googleapis.com/v1/documents/x:batchUpdate", method, {})
                with self.assertRaisesRegex(ValueError, "refused a write"):
                    view.request("https://www.googleapis.com/drive/v3/files/x", method, {})
        self.assertEqual([], api.writes)

    def test_revision_moving_during_verification_refuses(self):
        api = self.formatted()
        reads = []
        original = api.json

        def json(url, method="GET", body=None):
            result = original(url, method, body)
            if urlsplit(url).hostname == "docs.googleapis.com":
                reads.append(url)
                if len(reads) == 2:
                    result["revisionId"] = "moved"
            return result

        api.json = json
        with self.assertRaisesRegex(ValueError, "changed during verification"):
            self.verify(api, [ENTRY])
        self.assertEqual([], api.writes)

    def test_wrong_parent_refuses_before_reading_the_doc(self):
        api = self.formatted()
        with patch.object(fmt, "read_native", side_effect=AssertionError("read")):
            with self.assertRaisesRegex(ValueError, "owning parent"):
                fmt.verify_scope(api, "synthetic", "authority", NAME, "elsewhere", [ENTRY])

    def test_missing_section_refuses(self):
        with self.assertRaisesRegex(ValueError, "No heading section"):
            self.verify(self.formatted(), ["January 1, 2027."])

    def test_exact_paragraph_verifies_against_its_fresh_revision(self):
        api = self.formatted()
        target = next(
            p
            for p in fmt.paragraphs(api.doc)
            if fmt.text_of(p) == "Decision text for the newest entry.\n"
        )
        selector = {
            "documentId": "synthetic",
            "revisionId": api.doc["revisionId"],
            "startIndex": target["startIndex"],
            "endIndex": target["endIndex"],
            "text": fmt.text_of(target),
        }
        receipt, seen = self.verify(api, exact_paragraph=selector)
        self.assertEqual({"exact_paragraph": selector, "paragraphs": 1}, receipt["scope"])
        self.assertEqual({target["startIndex"]}, seen["scope"])
        with self.assertRaisesRegex(ValueError, "revision is stale"):
            self.verify(api, exact_paragraph={**selector, "revisionId": "r0"})
        self.assertEqual([], api.writes)

    def test_rulebook_verifies_its_own_section_against_the_pinned_policy(self):
        api = SelfApi()
        SelfAuthorityTests().run_self(api, [SECTION])
        api.writes = []
        receipt, _ = self.verify(api, [SECTION], document_id="rulebook")
        self.assertTrue(receipt["self_authority"])
        self.assertEqual([], api.writes)

    def test_cli_requires_the_adapter_and_a_scope(self):
        base = [
            "format_native_doc.py",
            "--document-id",
            "synthetic",
            "--rulebook-id",
            "authority",
            "--name",
            NAME,
            "--parent-id",
            "home",
            "--verify-only",
        ]
        for extra in (
            ["--adapter", "/a.py", "--subject", "s"],
            ["--native-transcript", "/t.jsonl", "--phase", "verify", "--section-prefix", ENTRY],
            [
                "--adapter",
                "/a.py",
                "--subject",
                "s",
                "--phase",
                "verify",
                "--section-prefix",
                ENTRY,
            ],
        ):
            with self.subTest(extra=extra):
                with patch.object(sys, "argv", base + extra), patch("sys.stderr"):
                    with self.assertRaises(SystemExit) as raised:
                        fmt.main()
                self.assertEqual(2, raised.exception.code)

    def test_cli_prints_a_scope_check_receipt_never_a_save_receipt(self):
        argv = [
            "format_native_doc.py",
            "--document-id",
            "synthetic",
            "--rulebook-id",
            "authority",
            "--name",
            NAME,
            "--parent-id",
            "home",
            "--adapter",
            "/a.py",
            "--subject",
            "s",
            "--section-prefix",
            ENTRY,
            "--verify-only",
        ]
        api = self.formatted()
        out = []
        with (
            patch.object(sys, "argv", argv),
            # The CLI checks its PDF dependency first; CI need not install it.
            patch.dict(sys.modules, {"pypdf": types.SimpleNamespace()}),
            patch.object(fmt, "Google", return_value=api),
            patch.object(fmt, "verify_pdf"),
            patch.object(fmt, "format_doc", side_effect=AssertionError("format_doc called")),
            patch("builtins.print", side_effect=lambda *a, **k: out.append(a[0])),
        ):
            self.assertEqual(0, fmt.main())
        self.assertTrue(out[0].startswith(fmt.SCOPE_CHECK_MARKER))
        self.assertFalse(any(line.startswith(fmt.MARKER) for line in out))
        self.assertEqual(f"[{NAME}](https://docs.google.com/document/d/synthetic/edit)", out[1])
        self.assertEqual([], api.writes)

    def test_cli_failure_says_nothing_was_written(self):
        argv = [
            "format_native_doc.py",
            "--document-id",
            "synthetic",
            "--rulebook-id",
            "authority",
            "--name",
            NAME,
            "--parent-id",
            "home",
            "--adapter",
            "/a.py",
            "--subject",
            "s",
            "--section-prefix",
            ENTRY,
            "--verify-only",
        ]
        api = Api()
        errors = []
        with (
            patch.object(sys, "argv", argv),
            # The CLI checks its PDF dependency first; CI need not install it.
            patch.dict(sys.modules, {"pypdf": types.SimpleNamespace()}),
            patch.object(fmt, "Google", return_value=api),
            patch.object(fmt, "verify_pdf"),
            patch("builtins.print", side_effect=lambda *a, **k: errors.append(a[0])),
        ):
            self.assertEqual(1, fmt.main())
        self.assertIn("Nothing was written", errors[-1])
        self.assertEqual([], api.writes)


class VerifyOnlyHookTests(unittest.TestCase):
    BASE = HookArgsTests.BASE + f" --section-prefix '{ENTRY}'"

    def test_scoped_verify_only_command_is_a_read(self):
        command = self.BASE + " --verify-only"
        self.assertEqual([ENTRY], hook.verify_only_args(command)["--section-prefix"])
        self.assertFalse(hook.is_write("Execute", {"command": command}))
        event = {
            "hook_event_name": "PreToolUse",
            "tool_name": "Execute",
            "tool_input": {"command": command},
        }
        self.assertEqual({}, hook.check(event))

    def test_formatting_without_the_flag_stays_a_guarded_write(self):
        self.assertIsNone(hook.verify_only_args(self.BASE))
        self.assertTrue(hook.is_write("Execute", {"command": self.BASE}))

    def test_unscoped_misplaced_or_chained_verify_only_stays_a_write(self):
        for command in (
            HookArgsTests.BASE + " --verify-only",
            self.BASE + " --verify-only --verify-only",
            self.BASE.replace("--name '", "--name --verify-only '", 1),
            self.BASE + " --verify-only; echo done",
            self.BASE + " --verify-only --phase plan",
            self.BASE + " --verify-only X;true",
            self.BASE.replace("--subject authorized", "--subject X;true", 1) + " --verify-only",
            self.BASE.replace("--subject authorized", "--subject X&&true", 1) + " --verify-only",
            self.BASE.replace("--subject authorized", "--subject X|cat", 1) + " --verify-only",
            self.BASE.replace("--subject authorized", "--subject X&", 1) + " --verify-only",
            self.BASE.replace("--subject authorized", "--subject X>/tmp/out", 1) + " --verify-only",
            self.BASE.replace("--subject authorized", "--subject X\ntrue", 1) + " --verify-only",
            self.BASE.replace("--subject authorized", '--subject "$(python3 /tmp/w.py)"', 1)
            + " --verify-only",
            self.BASE.replace("--subject authorized", "--subject `python3 /tmp/w.py`", 1)
            + " --verify-only",
            self.BASE.replace("--subject authorized", "--subject X # --verify-only", 1),
            self.BASE.replace("--subject authorized", "--subject {a,b}", 1) + " --verify-only",
            self.BASE.replace("--subject authorized", "--subject *", 1) + " --verify-only",
            self.BASE.replace("--subject authorized", "--subject X\\;true", 1) + " --verify-only",
            self.BASE.replace("python3 ", "./python3 ", 1) + " --verify-only",
            self.BASE + " --verify-only '",
            self.BASE.replace("--subject authorized", "--subject =python3", 1) + " --verify-only",
            self.BASE.replace("--subject authorized", "--subject ^zz", 1) + " --verify-only",
        ):
            with self.subTest(command=command):
                self.assertIsNone(hook.verify_only_args(command))
                self.assertTrue(hook.is_write("Execute", {"command": command}))

    def test_scope_check_output_is_never_accepted_as_a_save_receipt(self):
        self.assertNotEqual(fmt.SCOPE_CHECK_MARKER, hook.MARKER)
        self.assertFalse(fmt.SCOPE_CHECK_MARKER.startswith(hook.MARKER))


if __name__ == "__main__":
    unittest.main()
