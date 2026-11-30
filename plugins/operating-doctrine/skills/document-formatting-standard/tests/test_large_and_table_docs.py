import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import time
import types
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/format_native_doc.py"
spec = importlib.util.spec_from_file_location("format_native_doc_large", SCRIPT)
fmt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fmt)

NAME = "[HQ][V1.0] Synthetic Change Log"
POLICY = (
    "Document formatting. Line spacing is 1.5. 12 points after each body paragraph, "
    "headings take 18 points above and 6 points below. Bullet and numbered items take 6 "
    "points after, and the last item in a list takes 12 points. Poppins throughout, "
    "at Title 22, Heading 1 17, Heading 2 13, and body 11. Brand Blue #2757CF.\n"
)


def para(text, start, style="NORMAL_TEXT"):
    return {
        "startIndex": start,
        "endIndex": start + fmt.utf16(text),
        "paragraph": {
            "paragraphStyle": {"namedStyleType": style},
            "elements": [{"textRun": {"content": text}}],
        },
    }


def large_doc(chars=760_000):
    content, index = [{"sectionBreak": {}, "startIndex": 0, "endIndex": 1}], 1
    content.append(para("Synthetic Change Log\n", index, "TITLE"))
    index = content[-1]["endIndex"]
    line = "Entry text for a long running change log. " * 7 + "\n"
    total = 0
    n = 0
    while total < chars:
        style = "HEADING_2" if n % 5 == 0 else "NORMAL_TEXT"
        content.append(para(line, index, style))
        index = content[-1]["endIndex"]
        total += len(line)
        n += 1
    return {"documentId": "big", "revisionId": "r0", "body": {"content": content}}, total


def table_doc():
    title = para("Results\n", 1, "TITLE")
    spacer = para("\n", title["endIndex"])
    cells = []
    start = spacer["endIndex"] + 1
    for text in ["Name\n", "Score\n", "\n", "Pass\n"]:
        start += 1
        cell = para(text, start)
        cells.append({"content": [cell]})
        start = cell["endIndex"]
    table = {
        "startIndex": spacer["endIndex"],
        "endIndex": start + 1,
        "table": {
            "rows": 2,
            "columns": 2,
            "tableRows": [{"tableCells": cells[:2]}, {"tableCells": cells[2:]}],
        },
    }
    after = para("\n", table["endIndex"])
    body = para("Closing note\n", after["endIndex"])
    end = para("\n", body["endIndex"])
    return {
        "documentId": "t",
        "revisionId": "r",
        "documentStyle": {
            "pageSize": {
                "width": {"magnitude": 792, "unit": "PT"},
                "height": {"magnitude": 612, "unit": "PT"},
            }
        },
        "body": {"content": [{"sectionBreak": {}}, title, spacer, table, after, body, end]},
    }


class TableAndLandscapeTests(unittest.TestCase):
    def test_landscape_letter_and_a4_are_supported(self):
        doc = table_doc()
        fmt.supported_layout(doc)
        doc["documentStyle"]["pageSize"] = {
            "width": {"magnitude": 841.89, "unit": "PT"},
            "height": {"magnitude": 595.276, "unit": "PT"},
        }
        fmt.supported_layout(doc)
        doc["documentStyle"]["pageSize"]["width"]["magnitude"] = 288
        with self.assertRaisesRegex(ValueError, "page layout"):
            fmt.supported_layout(doc)

    def test_table_cells_are_formatted_in_document_order(self):
        doc = table_doc()
        texts = [fmt.text_of(p) for p in fmt.paragraphs(doc)]
        self.assertEqual(
            ["Results\n", "\n", "Name\n", "Score\n", "\n", "Pass\n", "\n", "Closing note\n", "\n"],
            texts,
        )
        styled = [
            r["updateTextStyle"]["range"]["startIndex"]
            for r in fmt.style_requests(doc, fmt.policy(POLICY), NAME)
            if "updateTextStyle" in r
        ]
        starts = [p["startIndex"] for p in fmt.paragraphs(doc) if fmt.text_of(p).strip()]
        self.assertEqual(starts, styled)

    def test_spacers_beside_tables_and_in_cells_are_kept(self):
        doc = table_doc()
        deleted = [r["deleteContentRange"]["range"] for r in fmt.preparation(doc, NAME)]
        self.assertEqual([], deleted)

    def test_title_inside_a_table_is_never_promoted(self):
        doc = table_doc()
        content = doc["body"]["content"]
        content[1]["paragraph"]["elements"][0]["textRun"]["content"] = " \n"
        with self.assertRaisesRegex(ValueError, "title must precede"):
            fmt.style_requests(
                {**doc, "body": {"content": [content[0], content[3]]}}, fmt.policy(POLICY), NAME
            )
        inserted = fmt.preparation(
            {**doc, "body": {"content": [content[0], content[3], content[-1]]}}, NAME
        )
        self.assertIn("insertText", inserted[-2])

    def test_table_of_contents_still_refuses(self):
        with self.assertRaisesRegex(ValueError, "special elements"):
            fmt.paragraphs({"body": {"content": [{"tableOfContents": {}}]}})


class FakeWrites:
    def __init__(self, fail_at=None):
        self.bodies, self.fail_at = [], fail_at

    def json(self, url, method="GET", body=None):
        assert method == "POST" and url.endswith("big:batchUpdate")
        self.bodies.append(body)
        if self.fail_at == len(self.bodies):
            raise fmt.GoogleError("Google write failed with HTTP 400: Invalid requests[3]")
        return {"writeControl": {"requiredRevisionId": f"r{len(self.bodies)}"}}


class LargeDocumentTests(unittest.TestCase):
    def test_over_700k_character_doc_is_chunked_within_limits(self):
        doc, total = large_doc()
        self.assertGreater(total, 700_000)
        requests = fmt.style_requests(doc, fmt.policy(POLICY), NAME)
        api = FakeWrites()
        revision = fmt.batch_update(api, "big", "r0", requests)
        self.assertGreater(len(api.bodies), 1)
        self.assertEqual(requests, [r for b in api.bodies for r in b["requests"]])
        for number, body in enumerate(api.bodies):
            self.assertLessEqual(len(body["requests"]), fmt.MAX_BATCH_REQUESTS)
            self.assertLessEqual(len(json.dumps(body["requests"])), fmt.MAX_BATCH_BYTES + 1000)
            self.assertEqual(f"r{number}", body["writeControl"]["requiredRevisionId"])
        self.assertEqual(f"r{len(api.bodies)}", revision)

    def test_byte_limit_splits_before_count_limit(self):
        big = [{"insertText": {"text": "x" * 400}}] * 10
        parts = list(fmt.chunks(big, max_requests=100, max_bytes=1000))
        self.assertTrue(all(len(json.dumps(p)) <= 1100 for p in parts))
        self.assertEqual(big, [r for p in parts for r in p])

    def test_failed_chunk_names_its_cause_and_partial_state(self):
        doc, _ = large_doc()
        requests = fmt.style_requests(doc, fmt.policy(POLICY), NAME)
        with self.assertRaisesRegex(
            ValueError, r"chunk 2 of \d+ failed after earlier chunks applied: .*HTTP 400"
        ):
            fmt.batch_update(FakeWrites(fail_at=2), "big", "r0", requests)

    def test_large_verification_is_linear(self):
        doc, _ = large_doc()
        spec = fmt.policy(POLICY)
        by_start = {p["startIndex"]: p for p in fmt.paragraphs(doc)}
        for request in fmt.style_requests(doc, spec, NAME):
            kind = next(iter(request))
            update = request[kind]
            item = by_start[update["range"]["startIndex"]]["paragraph"]
            if kind == "updateParagraphStyle":
                item["paragraphStyle"].update(update["paragraphStyle"])
            else:
                for run in item["elements"]:
                    run["textRun"]["textStyle"] = update["textStyle"]
        started = time.monotonic()
        fmt.verify_native(doc, spec, NAME)
        self.assertLess(time.monotonic() - started, 10)


class Adapter:
    SCOPES = {"docs": "d", "drive": "v"}

    def __init__(self, responses):
        self.responses, self.calls = list(responses), []

    def mint_token(self, subject, scope):
        return "token"

    def google_api(self, args):
        self.calls.append(args)
        return self.responses.pop(0)


def google(adapter):
    api = fmt.Google.__new__(fmt.Google)
    api.adapter, api.subject, api.sleep = adapter, "s", lambda seconds: None
    return api


class Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class RouteTests(unittest.TestCase):
    def test_complete_reads_bypass_the_chat_response_cap(self):
        payload = json.dumps({"documentId": "big", "text": "x" * 300_000}).encode()
        api = google(Adapter([]))
        with patch.object(fmt.urllib.request, "urlopen", return_value=Response(payload)):
            self.assertEqual(
                300_000, len(api.json("https://docs.googleapis.com/v1/documents/big")["text"])
            )

    def test_read_errors_state_status_and_google_message_after_retry(self):
        api = google(Adapter([]))
        error = fmt.urllib.error.HTTPError(
            "u",
            403,
            "x",
            {},
            io.BytesIO(b'{"error": {"message": "This file is too large to be exported."}}'),
        )
        with patch.object(fmt.urllib.request, "urlopen", side_effect=error) as opened:
            with self.assertRaisesRegex(ValueError, "HTTP 403: This file is too large"):
                api.pdf("big")
        self.assertEqual(1, opened.call_count)
        busy = fmt.urllib.error.HTTPError("u", 503, "x", {}, io.BytesIO(b"{}"))
        with patch.object(
            fmt.urllib.request, "urlopen", side_effect=[busy, Response(b"%PDF")]
        ) as opened:
            self.assertEqual(b"%PDF", api.pdf("big"))
        self.assertEqual(2, opened.call_count)

    def test_writes_keep_the_adapter_guard_and_retry_transient_status(self):
        adapter = Adapter(
            [
                {"status": 429, "response": '{"error": {"message": "quota"}}'},
                {"status": 200, "response": '{"writeControl": {"requiredRevisionId": "n"}}'},
            ]
        )
        reply = google(adapter).json(
            "https://docs.googleapis.com/v1/documents/big:batchUpdate", "POST", {}
        )
        self.assertEqual("n", reply["writeControl"]["requiredRevisionId"])
        self.assertEqual(2, len(adapter.calls))
        refused = google(Adapter([{"error": "Allison's explicit yes is required"}]))
        with self.assertRaisesRegex(ValueError, "refused the write"):
            refused.json("https://docs.googleapis.com/v1/documents/big:batchUpdate", "POST", {})

    def test_cli_failure_exits_nonzero_with_its_cause(self):
        argv = [
            "x",
            "--document-id",
            "d",
            "--rulebook-id",
            "r",
            "--name",
            NAME,
            "--parent-id",
            "p",
            "--adapter",
            "/a.py",
            "--subject",
            "s",
        ]
        stderr = io.StringIO()
        with (
            patch.object(sys, "argv", argv),
            patch.object(fmt, "Google"),
            patch.object(
                fmt, "format_doc", side_effect=ValueError("Google read failed with HTTP 500: boom")
            ),
            patch.dict(sys.modules, {"pypdf": types.ModuleType("pypdf")}),
            contextlib.redirect_stderr(stderr),
        ):
            self.assertEqual(1, fmt.main())
        self.assertIn("HTTP 500: boom", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
