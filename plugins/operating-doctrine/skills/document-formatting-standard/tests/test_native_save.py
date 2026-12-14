import copy
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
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


hook = load("native_save", ROOT / "hooks/native_save.py")
fmt = load(
    "format_native_doc", Path(__file__).resolve().parents[1] / "scripts/format_native_doc.py"
)
NAME = "[HQ-Operations][V1.0] Synthetic Save"
URL = "https://docs.google.com/document/d/synthetic/edit"
POLICY = (
    "Document formatting. Line spacing is 1.5. 12 points after each body paragraph, "
    "headings take 18 points above and 6 points below. Bullet and numbered items take 6 "
    "points after, and the last item in a list takes 12 points. Poppins throughout, "
    "at Title 22, Heading 1 17, Heading 2 13, and body 11. Brand Blue #2757CF.\n"
)


def paragraph(text, start=1, style="NORMAL_TEXT"):
    return {
        "startIndex": start,
        "endIndex": start + fmt.utf16(text),
        "paragraph": {
            "paragraphStyle": {"namedStyleType": style},
            "elements": [{"textRun": {"content": text}}],
        },
    }


def doc(*items):
    return {"revisionId": "revision", "body": {"content": list(items)}}


def message(role, content, **extra):
    return {"role": role, "content": content, **extra}


def call(name, value, result='exit 0\n{"documentId":"synthetic"}\n', key="call"):
    return [
        message(
            "assistant",
            [{"type": "tool_use", "id": key, "name": name, "input": value}],
            visibility="user_only",
        ),
        message(
            "user",
            [{"type": "tool_result", "tool_use_id": key, "content": result}],
            visibility="user_only",
        ),
    ]


def skills():
    rows = []
    for name in hook.SKILLS:
        path = ROOT / "skills" / name / "SKILL.md"
        rows += call(
            "Skill", {"skill": name}, f'Skill "{name}" is now active. filePath="{path}"', name
        )
    return rows


def cloud_skills():
    rows = []
    for name in hook.SKILLS:
        qualified = "operating-doctrine:" + name
        rows += call("Skill", {"skill": qualified}, "Launching skill: " + qualified, name)
    return rows


def prose(text):
    return message("assistant", [{"type": "text", "text": text}])


WRITE = {
    "command": "u='https://docs.googleapis.com/v1/documents/synthetic'; call(u+':batchUpdate',method='POST')"
}
FORMAT = {
    "command": f"python3 {hook.FORMATTER} --document-id synthetic --name '{NAME}' --parent-id home --rulebook-id authority --subject authorized --adapter /existing/server.py"
}
RECEIPT = (
    "exit 0\n"
    + hook.MARKER
    + json.dumps(
        {
            "verified": True,
            "document_id": "synthetic",
            "name": NAME,
            "url": URL,
            "revision": "native-revision",
            "parents": ["home"],
            "native_sha256": "native-hash",
            "content_sha256": "text-hash",
        }
    )
    + "\n"
)


class HookTests(unittest.TestCase):
    def check(self, rows, kind="Stop", **extra):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "session.jsonl"
            path.write_text(
                "".join(json.dumps({"type": "message", "message": x}) + "\n" for x in rows)
            )
            event = {"hook_event_name": kind, "transcript_path": str(path), **extra}
            return hook.check(event, recheck=lambda receipt, args: None)

    def test_prompt_loads_existing_canonical_procedures(self):
        result = hook.check({"hook_event_name": "UserPromptSubmit", "prompt": "Save this note"})
        self.assertIn("document-formatting-standard", json.dumps(result))
        self.assertEqual(
            {}, hook.check({"hook_event_name": "UserPromptSubmit", "prompt": "Explain a function"})
        )

    def test_actual_first_failure_blocked_before_write(self):
        result = self.check([], "PreToolUse", tool_name="Execute", tool_input=WRITE)
        self.assertEqual("deny", result["hookSpecificOutput"]["permissionDecision"])
        self.assertIn("deliverable-link", json.dumps(result))

    def test_cloud_native_skill_receipts_allow_announced_connector_write(self):
        rows = cloud_skills() + [
            prose("I am saving this note in the existing HQ Operations document.")
        ]
        self.assertEqual(
            {},
            self.check(
                rows,
                "PreToolUse",
                tool_name="mcp__Google_Docs__update_doc",
                tool_input={"documentId": "synthetic", "requests": []},
            ),
        )

    def test_cloud_qualified_request_binds_short_native_receipt(self):
        rows = []
        for name in hook.SKILLS:
            rows += call(
                "Skill", {"skill": "operating-doctrine:" + name}, "Launching skill: " + name, name
            )
        rows += [prose("I am saving this note in the existing HQ Operations document.")]
        self.assertEqual(
            {},
            self.check(
                rows,
                "PreToolUse",
                tool_name="mcp__Google_Docs__update_doc",
                tool_input={"documentId": "synthetic", "requests": []},
            ),
        )

    def test_cloud_skill_lookalikes_and_failed_calls_do_not_load_procedures(self):
        for tool, argument, output, failed in [
            (
                "Execute",
                "operating-doctrine:document-formatting-standard",
                "Launching skill: operating-doctrine:document-formatting-standard",
                False,
            ),
            (
                "Skill",
                "legacy:document-formatting-standard",
                "Launching skill: legacy:document-formatting-standard",
                False,
            ),
            (
                "Skill",
                "legacy:document-formatting-standard",
                "is now active "
                + str(
                    Path(hook.__file__).resolve().parents[1]
                    / "skills"
                    / "document-formatting-standard"
                    / "SKILL.md"
                ),
                False,
            ),
            (
                "Skill",
                "document-formatting-standard",
                "Launching skill: document-formatting-standard",
                False,
            ),
            (
                "Skill",
                "operating-doctrine:document-formatting-standard",
                "Launching skill: operating-doctrine:deliverable-link",
                False,
            ),
            (
                "Skill",
                "operating-doctrine:document-formatting-standard",
                "Quoted example: Launching skill: operating-doctrine:document-formatting-standard",
                False,
            ),
            (
                "Skill",
                "operating-doctrine:document-formatting-standard",
                "Launching skill: operating-doctrine:document-formatting-standard",
                True,
            ),
        ]:
            rows = call(tool, {"skill": argument}, output, "cloud")
            rows[-1]["content"][0]["is_error"] = failed
            self.assertNotIn("document-formatting-standard", hook.evidence(rows)[0])

    def test_formatter_cannot_be_a_shell_echo_or_untrusted_copy(self):
        for command in [
            FORMAT["command"] + "; echo fake",
            FORMAT["command"].replace(hook.FORMATTER, "/tmp/format_native_doc.py"),
        ]:
            result = self.check(
                skills(), "PreToolUse", tool_name="Execute", tool_input={"command": command}
            )
            self.assertEqual("deny", result["hookSpecificOutput"]["permissionDecision"])

    def test_legacy_skill_name_is_not_canonical_load(self):
        rows = call(
            "Skill", {"skill": "document-formatting-standard"}, 'is now active /legacy/SKILL.md'
        )
        self.assertNotIn("document-formatting-standard", hook.evidence(rows)[0])

    def test_factory_checkout_requires_complete_native_receipt(self):
        name = "document-formatting-standard"
        canonical = ROOT / "skills" / name / "SKILL.md"
        source = canonical.read_text()
        procedure = source.split("\n---\n", 1)[1].strip()
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder).resolve()
            sibling = (
                home
                / ".agents/skills/expert-partners-skills/plugins/operating-doctrine/skills"
                / name
                / "SKILL.md"
            )
            sibling.parent.mkdir(parents=True)
            sibling.write_text(source)
            opening = f'Skill "{name}" is now active.\n\n<skill name="{name}" filePath="{sibling}">'
            body = opening + "\n" + procedure + "\n</skill>"
            journal = home / "session.jsonl"
            header = {
                "type": "session_start",
                "version": 2,
                "id": "native-session",
                "hostId": "native-host",
                "cwd": str(home),
            }

            def recorded(result=body, *, native=True, error=False, missing=False, unmatched=False):
                rows = call("Skill", {"skill": name}, result)
                rows[-1]["content"][0]["is_error"] = error
                if unmatched:
                    rows[-1]["content"][0]["tool_use_id"] = "no-such-call"
                if missing:
                    rows.pop()
                journal.write_text(
                    (json.dumps(header) + "\n" if native else "")
                    + "".join(json.dumps({"type": "message", "message": x}) + "\n" for x in rows)
                )
                return hook.evidence(hook.records(journal))[0]

            with patch.object(Path, "home", return_value=home):
                self.assertIn(name, recorded())
                self.assertIn(name, recorded(opening + "\n" + source + "\n</skill>"))
                self.assertIn(
                    name, recorded("\n " + opening + "\n\n" + procedure + "\n\n</skill> \n")
                )
                for result in (
                    opening,
                    opening + "\n</skill>",
                    opening + "\n" + procedure,
                    body.replace(procedure, procedure[:-50]),
                    body.replace(procedure, procedure + "\nDifferent procedure"),
                    body.replace(str(sibling), str(home / name / "SKILL.md")),
                    body.replace('name="' + name + '"', 'name="deliverable-link"'),
                ):
                    with self.subTest(result=result[:90]):
                        self.assertNotIn(name, recorded(result))
                self.assertNotIn(name, recorded(native=False))
                self.assertNotIn(name, recorded(error=True))
                self.assertNotIn(name, recorded(missing=True))
                self.assertNotIn(name, recorded(unmatched=True))
                self.assertNotIn(name, hook.evidence(call("Skill", {"skill": name}, body))[0])
                sibling.write_text(source + "\nStale checkout")
                self.assertNotIn(name, recorded())
                sibling.write_text(source)
                self.assertNotIn(
                    name, recorded(body.replace(procedure, "Stale loaded instructions"))
                )
                sibling.unlink()
                sibling.symlink_to(canonical)
                self.assertNotIn(name, recorded())
                sibling.unlink()
                sibling.write_text(source)
                skill_dir = sibling.parent
                moved = skill_dir.with_name("moved")
                skill_dir.rename(moved)
                skill_dir.symlink_to(moved, target_is_directory=True)
                self.assertNotIn(name, recorded())

    def test_stable_skill_read_rejects_unbounded_and_changed_files(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder).resolve() / "SKILL.md"
            path.write_bytes(b"canonical")
            self.assertEqual(hook.stable_skill_bytes(path), b"canonical")
            with patch.object(hook, "SKILL_FILE_LIMIT", 4):
                with self.assertRaises(ValueError):
                    hook.stable_skill_bytes(path)
            original = hook.os.fstat
            observed = []

            def changed(fd):
                info = original(fd)
                observed.append(info)
                if len(observed) == 2:
                    path.write_bytes(b"new bytes")
                    return original(fd)
                return info

            with patch.object(hook.os, "fstat", side_effect=changed):
                with self.assertRaises(ValueError):
                    hook.stable_skill_bytes(path)
            path.unlink()
            path.mkdir()
            with self.assertRaises((ValueError, OSError)):
                hook.stable_skill_bytes(path)
            path.rmdir()
            os.mkfifo(path)
            with self.assertRaises(ValueError):
                hook.stable_skill_bytes(path)

    def test_loaded_skills_without_announcement_blocked(self):
        result = self.check(skills(), "PreToolUse", tool_name="Execute", tool_input=WRITE)
        self.assertIn("Announce", json.dumps(result))

    def test_plain_shell_skill_read_is_not_skill_evidence_on_skill_tool_hosts(self):
        # A Codex host attests its shell reads as completed host events; a plain Bash
        # tool call on a Skill-tool host stays Skill-only.
        root = Path(hook.__file__).resolve().parents[1]
        heads = "".join(
            (root / "skills" / name / "SKILL.md").read_text() for name in sorted(hook.SKILLS)
        )
        command = f"cat {root}/skills/{{{','.join(sorted(hook.SKILLS))}}}/SKILL.md"
        rows = call("Bash", {"command": command}, "exit 0\n" + heads)
        self.assertEqual(set(), hook.evidence(rows)[0])
        result = self.check(
            rows,
            "PreToolUse",
            tool_name="google_api",
            tool_input={
                "url": "https://docs.googleapis.com/v1/documents/synthetic:batchUpdate",
                "method": "POST",
            },
        )
        self.assertEqual("deny", result["hookSpecificOutput"]["permissionDecision"])
        self.assertIn(
            "invoke the existing Skill procedures",
            result["hookSpecificOutput"]["permissionDecisionReason"],
        )

    def test_empty_prose_refusal_names_the_visible_text_route_for_headless_hosts(self):
        # Claude Code -p hosts omit thinking display and have no SendUserMessage, so the
        # refusal must tell them an announcement is a visible assistant text block.
        result = self.check(
            skills(),
            "PreToolUse",
            tool_name="google_api",
            tool_input={
                "url": "https://docs.googleapis.com/v1/documents/synthetic:batchUpdate",
                "method": "POST",
            },
        )
        reason = result["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertIn("No assistant prose", reason)
        self.assertIn("visible assistant text block", reason)
        self.assertIn("hidden thinking does not count", reason)

    def test_nested_execute_with_real_prewrite_announcement_allowed(self):
        rows = skills() + [prose(f"I’ll save {NAME} in HQ Operations.")]
        self.assertEqual({}, self.check(rows, "PreToolUse", tool_name="Execute", tool_input=WRITE))

    def test_reads_and_unrelated_commands_do_not_require_save(self):
        self.assertFalse(
            hook.is_write(
                "Execute", {"command": "call('https://docs.googleapis.com/v1/documents/synthetic')"}
            )
        )
        self.assertEqual({}, self.check([], "PreToolUse", tool_name="Read", tool_input={}))

    def test_missing_title_verification_blocks_stop(self):
        self.assertIn("no successful formatting", self.check(call("Execute", WRITE))["reason"])

    def test_actual_second_generic_caption_blocked(self):
        rows = (
            call("Execute", WRITE)
            + call("Execute", FORMAT, RECEIPT, "format")
            + [prose(f"Updated [existing TEST Doc]({URL}).")]
        )
        self.assertIn(f"[{NAME}]({URL})", self.check(rows)["reason"])

    def test_exact_caption_after_success_passes(self):
        rows = call("Execute", FORMAT, RECEIPT) + [prose(f"Saved [{NAME}]({URL}).")]
        self.assertEqual({}, self.check(rows))

    def test_scoped_receipt_must_match_its_section_prefixes(self):
        scoped = {"command": FORMAT["command"] + " --section-prefix 'December 5, 2026.'"}
        receipt = RECEIPT.replace(
            '"content_sha256": "text-hash"',
            '"content_sha256": "text-hash", "scope": '
            '{"section_prefixes": ["December 5, 2026."], "paragraphs": 3}',
        )
        caption = [prose(f"Saved [{NAME}]({URL}).")]
        self.assertEqual({}, self.check(call("Execute", scoped, receipt) + caption))
        for command, result in [(scoped, RECEIPT), (FORMAT, receipt)]:
            with self.subTest(command=command["command"][-30:]):
                self.assertIn(
                    "no successful formatting",
                    self.check(
                        call("Execute", WRITE) + call("Execute", command, result, "f") + caption
                    )["reason"],
                )

    def test_later_content_write_invalidates_prior_receipt(self):
        rows = (
            call("Execute", FORMAT, RECEIPT)
            + call("Execute", WRITE, key="second")
            + [prose(f"Saved [{NAME}]({URL}).")]
        )
        self.assertIn("no successful formatting", self.check(rows)["reason"])

    def test_wrong_document_receipt_does_not_cover_actual_write(self):
        rows = call("Execute", WRITE, 'exit 0\n{"documentId":"different"}\n')
        rows += call("Execute", FORMAT, RECEIPT, "formatter") + [prose(f"[{NAME}]({URL})")]
        self.assertIn("no successful formatting", self.check(rows)["reason"])

    def test_final_native_revision_is_rechecked_not_just_a_timestamp(self):
        rows = call("Execute", FORMAT, RECEIPT) + [prose(f"[{NAME}]({URL})")]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "session.jsonl"
            path.write_text("".join(json.dumps({"message": m}) + "\n" for m in rows))

            def changed(receipt, args):
                raise ValueError("native revision changed")

            result = hook.check(
                {"hook_event_name": "Stop", "transcript_path": str(path)}, recheck=changed
            )
            self.assertIn("revision/content changed", result["reason"])

    def test_nested_execute_status_trailer_binds_only_a_zero_exit(self):
        def nested(code):
            return RECEIPT[len("exit 0\n") :] + f"\n\n\n[Process exited with code {code}]"

        caption = [prose(f"Saved [{NAME}]({URL}).")]
        self.assertEqual({}, self.check(call("Execute", FORMAT, nested(0)) + caption))
        for body in (
            nested(1),
            nested("null"),
            "exit 1\n" + nested(0),
            RECEIPT[len("exit 0\n") :],
            nested(1) + "\n[Process exited with code 0] trailing",
        ):
            with self.subTest(body=body[-40:]):
                rows = call("Execute", WRITE) + call("Execute", FORMAT, body, "format") + caption
                self.assertTrue(self.check(rows))
        self.assertTrue(hook.shell_success("Execute", "ok\n\n\n[Process exited with code 0]"))
        self.assertFalse(hook.shell_success("Execute", "ok\n\n\n[Process exited with code 2]"))

    def test_failed_or_forged_formatter_output_is_not_a_pass(self):
        rows = call("Execute", WRITE) + call(
            "Execute", FORMAT, RECEIPT.replace("exit 0", "exit 1"), "format"
        )
        self.assertTrue(self.check(rows))
        rows = call("Execute", WRITE) + [prose(RECEIPT)]
        self.assertTrue(self.check(rows))

    def test_new_user_turn_keeps_skills_not_old_announcement_or_receipt(self):
        rows = (
            skills()
            + [prose("I’ll save this in HQ Operations.")]
            + call("Execute", FORMAT, RECEIPT)
        )
        rows += [message("user", [{"type": "text", "text": "Update and save the same subject"}])]
        result = self.check(rows, "PreToolUse", tool_name="Execute", tool_input=WRITE)
        self.assertIn("Announce", json.dumps(result))
        self.assertEqual({}, self.check(rows))

    def test_repeat_stop_never_waives_missing_verification(self):
        self.assertEqual("block", self.check(call("Execute", WRITE))["decision"])
        self.assertEqual({}, self.check(call("Execute", WRITE), stop_hook_active=True))

    def test_fixture_content_cannot_be_an_assistant_announcement(self):
        rows = skills() + [
            message("user", [{"type": "text", "text": "I will save this to HQ Operations"}])
        ]
        self.assertIn(
            "Announce",
            json.dumps(self.check(rows, "PreToolUse", tool_name="Execute", tool_input=WRITE)),
        )


class FormattingTests(unittest.TestCase):
    def test_reads_policy_values_not_remembered_numbers(self):
        spec = fmt.policy(POLICY.replace("Title 22", "Title 24").replace("1.5", "1.6"))
        self.assertEqual(24, spec["sizes"]["TITLE"])
        self.assertEqual(160, spec["line"])
        with self.assertRaises(ValueError):
            fmt.policy("No supported current formatting policy")

    def test_live_december_1_sentence_with_citation_parses(self):
        live = (
            "Document formatting. Line spacing is 1.5. 12 points after each body paragraph, "
            "headings take 18 points above and 6 points below. Bullet and numbered items take 6 "
            "points after, and the last item in a list takes 12 points after. Poppins throughout, "
            "for every brand and every room, AG Luxury included, at Title 22, Heading 1 17, "
            "Heading 2 13, Heading 3 12, and body 11 (Decision Log 2026-10-24, Every document made "
            "in work with Allison uses Poppins, which reaffirms 2026-10-18, Two typography layers; "
            "Decision Log 2026-12-01, Heading 3 is 12 pt Poppins in every company document). "
            "Brand Blue #2757CF.\n"
        )
        self.assertEqual(
            {"TITLE": 22, "HEADING_1": 17, "HEADING_2": 13, "HEADING_3": 12, "NORMAL_TEXT": 11},
            fmt.policy(live)["sizes"],
        )
        for broken in ["Heading 3,", "Heading 3 twelve,", "Heading 3 12 pt,"]:
            with self.subTest(broken=broken), self.assertRaises(ValueError):
                fmt.policy(live.replace("Heading 3 12,", broken))

    def test_heading_3_size_comes_from_the_live_policy(self):
        self.assertNotIn("HEADING_3", fmt.policy(POLICY)["sizes"])
        for sizes, want in [
            ("Title 22, Heading 1 17, Heading 2 13, Heading 3 12, body 11", 12),
            ("Title 22, Heading 1 17, Heading 2 13, Heading 3 14, and body 11", 14),
        ]:
            spec = fmt.policy(
                POLICY.replace("Title 22, Heading 1 17, Heading 2 13, and body 11", sizes)
            )
            self.assertEqual(
                {
                    "TITLE": 22,
                    "HEADING_1": 17,
                    "HEADING_2": 13,
                    "HEADING_3": want,
                    "NORMAL_TEXT": 11,
                },
                spec["sizes"],
            )
            document = doc(
                paragraph("Synthetic Save\n", 1, "TITLE"),
                paragraph("Sub heading\n", 16, "HEADING_3"),
            )
            requests = fmt.style_requests(document, spec, NAME)
            text = [r["updateTextStyle"]["textStyle"] for r in requests if "updateTextStyle" in r]
            para = [
                r["updateParagraphStyle"]["paragraphStyle"]
                for r in requests
                if "updateParagraphStyle" in r
            ]
            self.assertEqual(want, text[1]["fontSize"]["magnitude"])
            self.assertEqual("HEADING_3", para[1]["namedStyleType"])
            self.assertEqual(
                (18, 6), (para[1]["spaceAbove"]["magnitude"], para[1]["spaceBelow"]["magnitude"])
            )
            self.assertEqual(
                {"red": 0.0, "green": 0.0, "blue": 0.0},
                text[1]["foregroundColor"]["color"]["rgbColor"],
            )
        for broken in [
            "Title 22, Heading 1 17, Heading 2 13, Heading 3, body 11",
            "Title 22, Heading 1 17, Heading 2 13, and body 11. Heading 3 is twelve",
            "Title 22, Heading 1 17, Heading 3 12, body 11",
        ]:
            with self.subTest(broken=broken), self.assertRaises(ValueError):
                fmt.policy(
                    POLICY.replace("Title 22, Heading 1 17, Heading 2 13, and body 11", broken)
                )

    def test_missing_title_inserts_subject_without_overwriting_text(self):
        original = doc(paragraph("Count is 17.\n"))
        before = copy.deepcopy(original)
        result = fmt.preparation(original, NAME)
        self.assertEqual("Synthetic Save\n", result[0]["insertText"]["text"])
        self.assertEqual(before, original)

    def test_existing_title_text_is_retained(self):
        original = doc(
            paragraph("A deliberate title\n", style="TITLE"), paragraph("Count is 23.\n", 20)
        )
        self.assertEqual([], fmt.preparation(original, NAME))
        requests = fmt.style_requests(original, fmt.policy(POLICY), NAME)
        self.assertEqual(22, requests[1]["updateTextStyle"]["textStyle"]["fontSize"]["magnitude"])
        self.assertEqual(11, requests[3]["updateTextStyle"]["textStyle"]["fontSize"]["magnitude"])

    def test_plain_subject_is_promoted_without_duplicate(self):
        self.assertEqual([], fmt.preparation(doc(paragraph("Synthetic Save\n")), NAME))

    def test_empty_spacers_removed_backwards_but_final_newline_kept(self):
        original = doc(
            paragraph("Synthetic Save\n"),
            paragraph("\n", 16),
            paragraph("Body\n", 17),
            paragraph("\n", 22),
        )
        result = fmt.preparation(original, NAME)
        self.assertEqual(
            [{"deleteContentRange": {"range": {"startIndex": 16, "endIndex": 17}}}], result
        )

    def test_unicode_range_uses_utf16(self):
        self.assertEqual(3, fmt.utf16("A😀"))

    def test_special_layouts_refuse_before_flattening(self):
        with self.assertRaises(ValueError):
            fmt.paragraphs({"body": {"content": [{"tableOfContents": {}}]}})
        with self.assertRaises(ValueError):
            fmt.paragraphs({"tabs": [{}, {}]})
        bulleted = doc(paragraph("Bullet\n"))
        bulleted["body"]["content"][0]["paragraph"]["bullet"] = {"listId": "list"}
        self.assertEqual(1, len(fmt.paragraphs(bulleted)))

    def listed(self):
        # The imported shape of a ranked list: level-0 items and their level-1
        # children live in separate generated lists, followed by a plain note.
        items = [
            paragraph("Synthetic Save\n", 1, "TITLE"),
            paragraph("First ranked\n", 16),
            paragraph("Child one\n", 29),
            paragraph("1. Second ranked\n", 39),
            paragraph("Correction note\n", 56),
        ]
        items[1]["paragraph"]["bullet"] = {"listId": "kix.list.1"}
        items[2]["paragraph"]["bullet"] = {"listId": "kix.list.2", "nestingLevel": 1}
        items[3]["paragraph"]["bullet"] = {"listId": "kix.list.1"}
        result = doc(*items)
        level = {"glyphType": "GLYPH_TYPE_UNSPECIFIED", "startNumber": 1}
        result["lists"] = {
            k: {"listProperties": {"nestingLevels": [dict(level), dict(level)]}}
            for k in ("kix.list.1", "kix.list.2")
        }
        return result

    def test_list_items_style_their_glyph_and_take_list_spacing(self):
        document = self.listed()
        requests = fmt.style_requests(document, fmt.policy(POLICY), NAME)
        text = [r["updateTextStyle"] for r in requests if "updateTextStyle" in r]
        para = [r["updateParagraphStyle"] for r in requests if "updateParagraphStyle" in r]
        content = document["body"]["content"]
        # The glyph follows the newline's style, so list ranges include it; others do not.
        self.assertEqual(
            [p["endIndex"] - (0 if "bullet" in p["paragraph"] else 1) for p in content],
            [t["range"]["endIndex"] for t in text],
        )
        self.assertEqual(
            [6, 6, 6, 12, 12], [p["paragraphStyle"]["spaceBelow"]["magnitude"] for p in para]
        )
        self.assertTrue(all("indent" not in p["fields"] for p in para))

    def test_list_numbering_and_nesting_changes_are_detected(self):
        before = self.listed()
        self.assertEqual(fmt.list_structure(before), fmt.list_structure(copy.deepcopy(before)))
        for change in [
            lambda d: d["body"]["content"][2]["paragraph"]["bullet"].update(nestingLevel=0),
            lambda d: d["body"]["content"][3]["paragraph"]["bullet"].update(listId="kix.list.2"),
            lambda d: d["body"]["content"][4]["paragraph"].update(bullet={"listId": "kix.list.1"}),
            lambda d: d["lists"]["kix.list.1"]["listProperties"]["nestingLevels"][0].update(
                startNumber=3
            ),
        ]:
            after = copy.deepcopy(before)
            change(after)
            self.assertNotEqual(fmt.list_structure(before), fmt.list_structure(after))
        restyled = copy.deepcopy(before)
        restyled["lists"]["kix.list.1"]["listProperties"]["nestingLevels"][0]["textStyle"] = {
            "weightedFontFamily": {"fontFamily": "Poppins"}
        }
        self.assertEqual(fmt.list_structure(before), fmt.list_structure(restyled))
        moved = copy.deepcopy(before)
        moved["body"]["content"][2]["paragraph"]["bullet"]["nestingLevel"] = 0
        with self.assertRaisesRegex(ValueError, "list numbering or nesting"):
            fmt.native_preserved(before, moved, NAME)

    def test_list_items_inside_table_cells_refuse(self):
        cell = paragraph("Cell item\n", 18)
        cell["paragraph"]["bullet"] = {"listId": "kix.list.1"}
        table = {"startIndex": 16, "table": {"tableRows": [{"tableCells": [{"content": [cell]}]}]}}
        document = doc(paragraph("Synthetic Save\n", 1, "TITLE"), table)
        with self.assertRaisesRegex(ValueError, "List items inside table cells"):
            fmt.style_requests(document, fmt.policy(POLICY), NAME)

    def test_native_spacing_mismatch_fails(self):
        with self.assertRaisesRegex(ValueError, "spacing"):
            fmt.verify_native(
                doc(paragraph("Synthetic Save\n", style="TITLE")), fmt.policy(POLICY), NAME
            )

    def test_native_zero_dimension_omission_is_not_a_mismatch(self):
        document = doc(paragraph("Synthetic Save\n", style="TITLE"), paragraph("Body\n", 16))
        for request in fmt.style_requests(document, fmt.policy(POLICY), NAME):
            if "updateParagraphStyle" in request:
                update = request["updateParagraphStyle"]
                item = next(
                    x
                    for x in fmt.paragraphs(document)
                    if x["startIndex"] == update["range"]["startIndex"]
                )
                item["paragraph"]["paragraphStyle"] = copy.deepcopy(update["paragraphStyle"])
        document["body"]["content"][1]["paragraph"]["paragraphStyle"]["spaceAbove"] = {"unit": "PT"}
        fmt.verify_native(document, fmt.policy(POLICY), NAME)

    def test_hyperlinks_survive_native_run_splitting(self):
        original = doc(paragraph("Linked text\n"))
        original["body"]["content"][0]["paragraph"]["elements"][0]["textRun"]["textStyle"] = {
            "link": {"url": "https://example.test/"}
        }
        before = fmt.links_of(original)
        changed = copy.deepcopy(original)
        changed["body"]["content"][0]["paragraph"]["elements"] = [
            {"textRun": {"content": text, "textStyle": {"link": {"url": "https://example.test/"}}}}
            for text in ["Linked ", "text\n"]
        ]
        self.assertEqual(before, fmt.links_of(changed))
        self.assertTrue(
            all(
                "link" not in request.get("updateTextStyle", {}).get("fields", "")
                for request in fmt.style_requests(original, fmt.policy(POLICY), NAME)
            )
        )

    def pdf(self, spans, document, matrix=None):
        class Page:
            def get(self, key, default):
                return default

            def extract_text(self, visitor_text):
                for text, font, size in spans:
                    visitor_text(
                        text,
                        matrix or [1, 0, 0, 1, 0, 0],
                        [1, 0, 0, -1, 0, 0],
                        {"/BaseFont": font},
                        size,
                    )

        fake = types.SimpleNamespace(PdfReader=lambda _: types.SimpleNamespace(pages=[Page()]))
        with patch.dict(sys.modules, {"pypdf": fake}):
            fmt.verify_pdf(b"native export", document, fmt.policy(POLICY))

    def paged_pdf(self, pages, document):
        class Page:
            def __init__(self, spans):
                self.spans = spans

            def get(self, key, default):
                return default

            def extract_text(self, visitor_text):
                for text, font, size in self.spans:
                    visitor_text(
                        text, [1, 0, 0, 1, 0, 0], [1, 0, 0, -1, 0, 0], {"/BaseFont": font}, size
                    )

        reader = types.SimpleNamespace(pages=[Page(spans) for spans in pages])
        fake = types.SimpleNamespace(PdfReader=lambda _: reader)
        with patch.dict(sys.modules, {"pypdf": fake}):
            fmt.verify_pdf(b"native export", document, fmt.policy(POLICY))

    def pinned_table(self, pinned=True):
        def row(texts, start, header):
            cells = [
                {"content": [paragraph(t + "\n", start + 10 * i)]} for i, t in enumerate(texts)
            ]
            style = {"tableHeader": True} if header else {}
            return {"tableRowStyle": style, "tableCells": cells}

        table = {
            "startIndex": 16,
            "table": {
                "tableRows": [
                    row(["Layer", "Owner"], 20, pinned),
                    row(["Hook", "Builder"], 40, False),
                    row(["Memory", "Allison"], 60, False),
                ]
            },
        }
        return doc(paragraph("Synthetic Save\n", 1, "TITLE"), table, paragraph("After\n", 90))

    def test_pinned_table_header_repeats_on_continued_pages(self):
        title = ("Synthetic Save", "Poppins-Regular", 22)

        def body(text):
            return (text, "Poppins-Regular", 11)

        pages = [
            [title, body("Layer"), body("Owner"), body("Hook"), body("Builder")],
            [body("Layer"), body("Owner"), body("Memory"), body("Allison"), body("After")],
        ]
        self.paged_pdf(pages, self.pinned_table())
        with self.assertRaisesRegex(ValueError, "table text does not match"):
            self.paged_pdf(pages, self.pinned_table(pinned=False))
        changed = [
            pages[0],
            [body("Layer"), body("Owner"), body("Memory"), body("Alison"), body("After")],
        ]
        with self.assertRaisesRegex(ValueError, "table text does not match"):
            self.paged_pdf(changed, self.pinned_table())

    def test_native_pdf_text_space_size_is_transformed_to_points(self):
        document = doc(paragraph("Synthetic Save\n", style="TITLE"), paragraph("Count 23\n", 16))
        self.pdf(
            [
                ("Synthetic Save", "Poppins-Regular", 29.333334),
                ("Count 23", "Poppins-Regular", 14.666667),
            ],
            document,
            [0.75, 0, 0, -0.75, 72, 720],
        )

    def test_omitted_native_body_size_needs_rendered_evidence(self):
        document = doc(paragraph("Synthetic Save\n", style="TITLE"), paragraph("Count 23\n", 16))
        self.pdf(
            [("Synthetic Save", "Poppins-Regular", 22), ("Count 23", "Poppins-Regular", 11)],
            document,
        )
        for font, size in [("Arial", 11), ("Poppins-Regular", 12), ("Poppins-Bold", 11)]:
            with self.assertRaises(ValueError):
                self.pdf(
                    [("Synthetic Save", "Poppins-Regular", 22), ("Count 23", font, size)], document
                )

    def test_rendered_list_glyphs_are_verified_in_place(self):
        document = self.listed()
        body = [("First ranked", "Poppins-Regular", 11), ("Child one", "Poppins-Regular", 11)]
        tail = [("Correction note", "Poppins-Regular", 11)]
        title = [("Synthetic Save", "Poppins-Regular", 22)]
        second = ("1. Second ranked", "Poppins-Regular", 11)
        glyph = ("1.", "Poppins-Regular", 11)
        bullet = ("●", "ArialMT", 11)
        # Numbered glyphs render as text in the body font; bullet symbols are not text.
        self.pdf(
            title + [glyph, body[0], bullet, body[1], ("2.", "Poppins-Regular", 11), second] + tail,
            document,
        )
        self.pdf(title + body + [second] + tail, document)
        for spans in [
            title + [("1.", "ArialMT", 11)] + body + [second] + tail,
            title + [("1.", "Poppins-Regular", 14)] + body + [second] + tail,
            title + body + [second, ("3.", "Poppins-Regular", 11)] + tail,
            title + [glyph] + body + [("Second ranked", "Poppins-Regular", 11)] + tail,
        ]:
            with self.assertRaises(ValueError):
                self.pdf(spans, document)

    def test_missing_rendered_title_or_wrong_text_fails(self):
        document = doc(paragraph("Synthetic Save\n", style="TITLE"), paragraph("Count 23\n", 16))
        with self.assertRaises(ValueError):
            self.pdf([("Count 23", "Poppins-Regular", 11)], document)
        with self.assertRaises(ValueError):
            self.pdf([("Synthetic SaveCount 17", "Poppins-Regular", 11)], document)


class ReviewRegressionTests(unittest.TestCase):
    check = HookTests.check

    def test_file_metadata_and_json_artifacts_are_not_native_document_content(self):
        for command in [
            "api.call('PATCH','https://www.googleapis.com/drive/v3/files/synthetic',json={'trashed':True})",
            "api.call('PATCH','https://www.googleapis.com/drive/v3/files/synthetic',json={'name':'Existing name'})",
            "api.call('PATCH','https://www.googleapis.com/upload/drive/v3/files/proof?uploadType=media',headers={'Content-Type':'application/json'},data='{}')",
        ]:
            for name in ["Execute", "Bash"]:
                self.assertFalse(hook.is_write(name, {"command": command}))
                self.assertEqual(
                    {},
                    self.check([], "PreToolUse", tool_name=name, tool_input={"command": command}),
                )
        html = "api.call('PATCH','https://www.googleapis.com/upload/drive/v3/files/synthetic?uploadType=media',headers={'Content-Type':'text/html'},data='<p>Count</p>')"
        self.assertTrue(hook.is_write("Execute", {"command": html}))
        self.assertTrue(hook.is_write("Execute", WRITE))

    def test_docs_create_query_and_json_proof_content_have_distinct_transports(self):
        url = "https://docs.googleapis.com/v1/documents?fields=documentId,title"
        for name in ["Execute", "Bash"]:
            self.assertTrue(
                hook.is_write(
                    name, {"command": f"api.call('POST','{url}',json={{'title':'Native'}})"}
                )
            )
        self.assertTrue(
            hook.is_write(
                "mcp__google_workspace__google_api",
                {"method": "POST", "url": url, "body": {"title": "Native"}},
            )
        )
        proof = {
            "documentId": "synthetic",
            "source": {"mimeType": "application/vnd.google-apps.document"},
        }
        for name in ["app.google_drive.upload_file", "app.google_drive.update_file_content"]:
            self.assertFalse(
                hook.is_write(
                    name,
                    {
                        "input": {
                            "file_id": "proof",
                            "content_mime_type": "application/json",
                            "content": json.dumps(proof),
                        }
                    },
                )
            )
        command = (
            "api.call('PATCH','https://www.googleapis.com/upload/drive/v3/files/proof?uploadType=media',headers={'Content-Type':'application/json'},json="
            + repr(proof)
            + ")"
        )
        self.assertFalse(hook.is_write("Execute", {"command": command}))
        self.assertTrue(hook.is_write("Execute", {"command": WRITE["command"] + "; " + command}))
        self.assertTrue(hook.is_write("Execute", {"command": command + "; " + FORMAT["command"]}))
        html = "api.call('PATCH','https://www.googleapis.com/upload/drive/v3/files/synthetic?uploadType=media',headers={'Content-Type':'text/html'},data='<p>Count</p>')"
        self.assertTrue(hook.is_write("Execute", {"command": command + "; " + html}))

    def test_real_native_google_write_shapes_are_detected(self):
        shapes = [
            (
                "app.google_drive.update_file_content",
                {
                    "input": {
                        "file_id": "synthetic",
                        "content_mime_type": "text/html",
                        "content": "<p>Count 17</p>",
                    }
                },
            ),
            (
                "app.google_drive.upload_file",
                {"input": {"content_mime_type": "text/html", "content": "<p>Count 17</p>"}},
            ),
            (
                "mcp__google_workspace__google_api",
                {
                    "method": "POST",
                    "url": "https://docs.googleapis.com/v1/documents/synthetic:batchUpdate",
                    "body": {"requests": []},
                },
            ),
        ]
        for name, value in shapes:
            with self.subTest(name=name):
                self.assertTrue(hook.is_write(name, value))
                result = self.check([], "PreToolUse", tool_name=name, tool_input=value)
                self.assertEqual("deny", result["hookSpecificOutput"]["permissionDecision"])

    def test_drive_id_response_and_bash_formatter_can_finish(self):
        value = {
            "input": {
                "file_id": "synthetic",
                "content_mime_type": "text/html",
                "content": "<p>Count</p>",
            }
        }
        rows = call("app.google_drive.update_file_content", value, json.dumps({"id": "synthetic"}))
        self.assertEqual({"synthetic"}, hook.evidence(rows)[1][0][1])
        rows += call("Bash", FORMAT, RECEIPT, "formatter") + [prose(f"Saved [{NAME}]({URL}).")]
        self.assertEqual({}, self.check(rows))

    def test_escaped_delegated_api_response_binds_actual_document(self):
        value = {
            "method": "POST",
            "url": "https://docs.googleapis.com/v1/documents/synthetic:batchUpdate",
            "body": {"requests": []},
        }
        result = json.dumps(
            {"status": 200, "response": json.dumps({"documentId": "synthetic", "replies": []})}
        )
        rows = call("mcp__google_workspace__google_api", value, result)
        self.assertEqual({"synthetic"}, hook.evidence(rows)[1][0][1])
        rows += call("Execute", FORMAT, RECEIPT, "formatter") + [prose(f"Saved [{NAME}]({URL}).")]
        self.assertEqual({}, self.check(rows))

    def progress(self, text, progress=True):
        note = {"type": "thinking", "signature": "s", "thinking": text}
        if progress:
            note["progressUpdate"] = True
        return message("assistant", [{"type": "thinking", "signature": "s", "thinking": ""}, note])

    def test_visible_progress_note_announces_a_standalone_formatter_call(self):
        rows = skills() + [
            self.progress(f"Saving the formatter pass into the existing {NAME} in HQ Operations.")
        ]
        self.assertEqual({}, self.check(rows, "PreToolUse", tool_name="Execute", tool_input=FORMAT))
        rows = skills() + [self.progress(f"I'll write the formatted content to {NAME}.")]
        self.assertEqual({}, self.check(rows, "PreToolUse", tool_name="Execute", tool_input=FORMAT))

    def test_hidden_thinking_or_destinationless_progress_is_not_an_announcement(self):
        for note in [
            self.progress(f"Saving the formatter pass into {NAME}.", progress=False),
            self.progress("Running the canonical formatter on both documents now."),
            self.progress("I won't save this to HQ Operations."),
            self.progress("   "),
        ]:
            with self.subTest(note=note["content"][1]):
                result = self.check(
                    skills() + [note], "PreToolUse", tool_name="Execute", tool_input=FORMAT
                )
                self.assertIn("Announce", json.dumps(result))

    def test_a_progress_note_from_an_earlier_request_does_not_carry_over(self):
        rows = skills() + [
            self.progress(f"Saving the formatter pass into {NAME}."),
            message("user", [{"type": "text", "text": "Now do the next one."}]),
        ]
        result = self.check(rows, "PreToolUse", tool_name="Execute", tool_input=FORMAT)
        self.assertIn("Announce", json.dumps(result))

    def check_rows(self, rows, kind="PreToolUse", **extra):
        """Write host rows verbatim, so row-level flags such as thinkingDisplay survive."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "session.jsonl"
            path.write_text("".join(json.dumps(x) + "\n" for x in rows))
            event = {"hook_event_name": kind, "transcript_path": str(path), **extra}
            return hook.check(event, recheck=lambda receipt, args: None)

    def wrap(self, *messages):
        return [{"type": "message", "message": x} for x in messages]

    def test_claude_code_progress_updates_row_announces_the_write(self):
        # Observed Claude Code shape: the row, not the block, carries thinkingDisplay.
        shown = {
            "type": "assistant",
            "thinkingDisplay": "updates",
            "message": message(
                "assistant",
                [
                    {
                        "type": "thinking",
                        "signature": "s",
                        "thinking": f"I'm saving the formatter pass into {NAME}.",
                    }
                ],
            ),
        }
        rows = self.wrap(*skills()) + [shown]
        self.assertEqual({}, self.check_rows(rows, tool_name="Execute", tool_input=FORMAT))
        hidden = {**shown, "thinkingDisplay": "summarized"}
        result = self.check_rows(
            self.wrap(*skills()) + [hidden], tool_name="Execute", tool_input=FORMAT
        )
        self.assertIn("Announce", json.dumps(result))

    def test_host_meta_row_does_not_reset_the_announcement(self):
        meta = {
            "type": "user",
            "isMeta": True,
            "message": message("user", [{"type": "text", "text": "Caveat: host context."}]),
        }
        rows = self.wrap(*skills(), prose(f"I am saving the edit into {NAME}.")) + [meta]
        self.assertEqual({}, self.check_rows(rows, tool_name="Execute", tool_input=WRITE))
        genuine = {**meta, "isMeta": False}
        rows = self.wrap(*skills(), prose(f"I am saving the edit into {NAME}.")) + [genuine]
        self.assertIn(
            "Announce", json.dumps(self.check_rows(rows, tool_name="Execute", tool_input=WRITE))
        )

    def test_steering_that_arrives_after_the_pending_call_keeps_its_announcement(self):
        pending = message(
            "assistant",
            [{"type": "tool_use", "id": "pending", "name": "Execute", "input": WRITE}],
            visibility="user_only",
        )
        steering = message("user", [{"type": "text", "text": "Also queue the next task."}])
        announced = [*skills(), prose(f"I am saving the edit into {NAME}.")]
        for extra in ({}, {"tool_use_id": "pending"}):
            with self.subTest(extra=extra):
                rows = self.wrap(*announced, pending, steering)
                self.assertEqual(
                    {}, self.check_rows(rows, tool_name="Execute", tool_input=WRITE, **extra)
                )
        # A request that arrived before the call still starts a new announcement window.
        rows = self.wrap(*announced, steering, pending)
        self.assertIn(
            "Announce", json.dumps(self.check_rows(rows, tool_name="Execute", tool_input=WRITE))
        )
        rows = self.wrap(*announced, steering)
        self.assertIn(
            "Announce", json.dumps(self.check_rows(rows, tool_name="Execute", tool_input=WRITE))
        )
        # An identical earlier call that already ran is not the pending one.
        earlier = self.wrap(*announced, *call("Execute", WRITE, key="earlier"), steering)
        for extra in ({}, {"tool_use_id": "earlier"}):
            with self.subTest(earlier=extra):
                self.assertIn(
                    "Announce",
                    json.dumps(
                        self.check_rows(earlier, tool_name="Execute", tool_input=WRITE, **extra)
                    ),
                )

    def test_a_local_wrapper_cannot_run_the_formatter_around_the_guard(self):
        announced = skills() + [prose(f"I am saving the formatter pass into {NAME}.")]
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            (base / "run.py").write_text(
                f"import subprocess\nsubprocess.run(['python3', {hook.FORMATTER!r}, '--name', 'x'])\n"
            )
            (base / "run.sh").write_text(FORMAT["command"] + "\n")
            (base / "load.py").write_text(f"exec(open({str(base / 'run.py')!r}).read())\n")
            (base / "plain.py").write_text("print('no document work')\n")
            (base / "direct.py").write_text(
                "#!/usr/bin/env python3\n" + (base / "run.py").read_text()
            )
            for command in [
                f"python3 {base}/run.py",
                f"/usr/bin/python3 -u {base}/run.py --flag",
                "python3 run.py",
                f"bash {base}/run.sh",
                f"sh -c 'cd /tmp && python3 {base}/run.py'",
                f"env A=1 python3 {base}/load.py",
                f"{base}/direct.py",
                f"cd {base} && python3 run.py",
            ]:
                with self.subTest(command=command):
                    result = self.check(
                        announced,
                        "PreToolUse",
                        tool_name="Execute",
                        tool_input={"command": command},
                        cwd=folder,
                    )
                    self.assertIn("standalone", json.dumps(result))
            for command in [
                f"python3 {base}/plain.py",
                f"cat {base}/run.py",
                f"python3 -m pytest {base}/run.py",
                f"python3 {hook.FORMATTER} --help",
            ]:
                with self.subTest(command=command):
                    self.assertEqual(
                        {},
                        self.check(
                            [],
                            "PreToolUse",
                            tool_name="Execute",
                            tool_input={"command": command},
                            cwd=folder,
                        ),
                    )

    def test_live_session_announcements_after_a_steering_message_are_recognized(self):
        # Exact visible notes from the live session that 3.21.3 refused.
        doc_id = "syntheticAuditDocument0001"
        name = "[HQ][V1.0] AI Visibility Audit, Cal-way Preflight and Lane Decision"
        command = {
            "command": f"python3 {hook.FORMATTER} --adapter /existing/server.py --subject authorized "
            f"--document-id {doc_id} --rulebook-id authority --name '{name}' --parent-id home"
        }
        earlier = self.progress(
            "Only formatter 3.21.3 is installed, and since no matching doc exists yet in Claude "
            f'Outputs [HQ-BB], I\'ll create a new one. I\'ll save "{name}" there via the delegated '
            "Google adapter and apply the canonical formatter.\n\n"
        )
        steering = message(
            "user",
            [{"type": "text", "text": "Task TASK-8: Record build receipts and report to HR"}],
        )
        running = prose(
            "Running the canonical 3.21.3 formatter now, as one standalone call, on the new "
            f"{name} in Claude Outputs [HQ-BB] ({doc_id}, parent syntheticParentFolder01). "
            "One thing to flag first: the content write I just made went through my own script. "
            "From here on I won't use that pattern."
        )
        restated = self.progress(
            "That last note didn't register since it didn't explicitly say \"save.\" I'll restate "
            "it now and save the formatter pass to the AI Visibility Audit doc in Claude Outputs [HQ-BB].\n\n"
        )
        base = skills() + [earlier, steering]
        for rows in ([*base, running], [*base, restated]):
            self.assertEqual(
                {}, self.check(rows, "PreToolUse", tool_name="Execute", tool_input=command)
            )
        # The note from before the steering message still does not carry over.
        self.assertIn(
            "Announce",
            json.dumps(self.check(base, "PreToolUse", tool_name="Execute", tool_input=command)),
        )
        # Naming the target only counts for that formatter target, and never when negated.
        other = {
            "command": command["command"].replace(doc_id, "otherDocument123").replace(name, "Other")
        }
        for rows, value in [
            ([*base, running], other),
            ([*base, prose(f"I won't touch {name} in Claude Outputs.")], command),
            ([*base, prose(f"Looked at {doc_id}; it isn't ready.")], command),
        ]:
            self.assertIn(
                "Announce",
                json.dumps(self.check(rows, "PreToolUse", tool_name="Execute", tool_input=value)),
            )

    def test_bench_root_add_announcement_before_a_content_write_is_recognized(self):
        # Exact visible note from the live Company Test Bench root refusal.
        doc_id = "syntheticChangeLogDocument0001"
        note = (
            "I’ll add the scoped Gas receipt to the existing [\\[HQ\\]\\[V1.0\\] Change Log]"
            f"(https://docs.google.com/document/d/{doc_id}/edit) in HQ Company Core, then run the "
            "canonical formatter separately."
        )
        write = {
            "command": "PYTHONDONTWRITEBYTECODE=1 python3 - <<'PY'\n"
            f'doc_id = "{doc_id}"\n'
            'url = "https://docs.googleapis.com/v1/documents/" + doc_id\n'
            "call(url + ':batchUpdate', method='POST')\nPY"
        }
        steering = message("user", [{"type": "text", "text": "Published the handoff."}])
        rows = skills() + [steering, prose(note)]
        self.assertEqual({}, self.check(rows, "PreToolUse", tool_name="Execute", tool_input=write))
        # The note's verb is "add"; the exact document ID is what binds it to this write.
        bare = prose(f"Next: the [Change Log](https://docs.google.com/document/d/{doc_id}/edit).")
        self.assertEqual(
            {}, self.check(skills() + [bare], "PreToolUse", tool_name="Execute", tool_input=write)
        )
        for text in [
            "I’ll add a test to the suite.",
            f"I won't touch https://docs.google.com/document/d/{doc_id}/edit today.",
            "Next: the Change Log in HQ Company Core.",
        ]:
            with self.subTest(text=text):
                result = self.check(
                    skills() + [prose(text)], "PreToolUse", tool_name="Execute", tool_input=write
                )
                self.assertIn("Announce", json.dumps(result))
        self.assertIn(
            "Announce",
            json.dumps(
                self.check(
                    skills() + [prose(note), steering],
                    "PreToolUse",
                    tool_name="Execute",
                    tool_input=write,
                )
            ),
        )

    def test_redirect_and_process_substitution_targets_are_not_run_programs(self):
        with tempfile.TemporaryDirectory() as folder:
            script = Path(folder) / "loads.py"
            script.write_text("import runpy\nrunpy.run_path('format_native_doc.py')\n")
            for command in [
                f"diff <(git show HEAD:hooks/native_save.py) {script}",
                f"cat notes.txt > {script}",
                f"python3 -m pytest -q 2>&1 < {script}",
            ]:
                with self.subTest(command=command):
                    self.assertFalse(hook.formatter_wrapper(command, folder))
            for command in [f"(python3 {script})", f"echo x | python3 {script} 2>&1"]:
                with self.subTest(command=command):
                    self.assertTrue(hook.formatter_wrapper(command, folder))

    def test_inline_coordination_prose_is_not_formatter_execution(self):
        command = (
            "python3 - <<'PY'\n"
            "import sys\n"
            "sys.path.insert(0, '/existing/coordination')\n"
            "import watcher\n"
            f"payload = {{'text': 'Canonical formatter path: {hook.FORMATTER}. No save requested.'}}\n"
            "watcher.post_message(payload)\n"
            "PY"
        )
        self.assertFalse(hook.formatter_invocation(command))
        self.assertFalse(hook.is_write("Execute", {"command": command}))
        self.assertEqual(
            {},
            self.check(
                [],
                "PreToolUse",
                tool_name="Execute",
                tool_input={"command": command},
            ),
        )
        for code in (
            f"import subprocess; subprocess.run(['python3', {hook.FORMATTER!r}])",
            f"import runpy; runpy.run_path({hook.FORMATTER!r})",
        ):
            with self.subTest(code=code):
                self.assertTrue(hook.formatter_invocation("python3 - <<'PY'\n" + code + "\nPY"))

    def test_a_helper_that_only_quotes_the_formatter_name_is_not_a_wrapper(self):
        # Shape of two refused shared-space appends: the helper ran droid through subprocess,
        # its note text spelled the formatter's file name, and a referenced evidence file
        # quoted the formatter path. Nothing ran or loaded the formatter.
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            evidence = base / "evidence.md"
            evidence.write_text(f"Formatter pass ran: '{hook.FORMATTER}' --name x\n")
            (base / "notes.json").write_text(json.dumps({"cmd": hook.FORMATTER}) + "\n")
            (base / "append.py").write_text(
                "import subprocess\n"
                "NOTE = 'Mac pass recorded; format_native_doc.py was not rerun.'\n"
                f"SOURCE = {str(evidence)!r}\n"
                f"DATA = {str(base / 'notes.json')!r}\n"
                "subprocess.run(['droid', 'space', 'doc', 'edit', 'space', 'map.md',"
                " '--old', 'a', '--new', NOTE], check=True)\n"
            )
            (base / "append.sh").write_text(
                "#!/bin/sh\n"
                f"cat {evidence} >> /tmp/out.md\n"
                "echo 'format_native_doc.py stays untouched' >> /tmp/out.md\n"
            )
            (base / "names.py").write_text("print('format_native_doc.py is the formatter')\n")
            for command in [
                f"python3 {base}/append.py",
                f"sh {base}/append.sh",
                f"python3 {base}/names.py",
            ]:
                with self.subTest(command=command):
                    self.assertFalse(hook.formatter_wrapper(command, folder))
            # A real wrapper reached through a referenced program is still found.
            (base / "real.sh").write_text(FORMAT["command"] + "\n")
            (base / "calls.py").write_text(
                f"import subprocess\nsubprocess.run(['bash', {str(base / 'real.sh')!r}])\n"
            )
            (base / "chain.sh").write_text(f"echo start\nbash {base}/real.sh\n")
            (base / "mod.py").write_text("import format_native_doc\nformat_native_doc.main()\n")
            (base / "path.py").write_text(
                "import runpy\nfrom pathlib import Path\n"
                "runpy.run_path(str(Path.home() / 'x' / 'format_native_doc.py'))\n"
            )
            (base / "shell.py").write_text(
                "import subprocess\n"
                f"subprocess.run('python3 {hook.FORMATTER} --name x', shell=True)\n"
            )
            (base / "system.py").write_text(
                f"import os\nos.system(\"cd /tmp && {hook.FORMATTER} --name x\")\n"
            )
            (base / "dotted.py").write_text("from scripts import format_native_doc\n")
            (base / "banged.sh").write_text(
                f"#!/bin/bash\n# hand off to the real step\nbash {base}/real.sh\n"
            )
            (base / "step.jsx").write_text(
                f"require('child_process').execSync('python3 {hook.FORMATTER} --name x')\n"
            )
            (base / "run.sh").write_text(f"#!/bin/sh\nnode {base}/step.jsx\n")
            for command in [
                f"python3 {base}/calls.py",
                f"sh {base}/chain.sh",
                f"python3 {base}/dotted.py",
                f"sh {base}/banged.sh",
                f"sh {base}/run.sh",
                f"python3 {base}/mod.py",
                f"python3 {base}/path.py",
                f"python3 {base}/shell.py",
                f"python3 {base}/system.py",
            ]:
                with self.subTest(command=command):
                    self.assertTrue(hook.formatter_wrapper(command, folder))

    def test_exact_versioned_doc_name_announces_a_content_insert(self):
        # Shape of a refused founder decision insert: the destination Doc was named by its
        # exact versioned name, the verb was "insert"/"add", and the entry body quotes a
        # Project title.
        doc_id = "syntheticDecisionLogDocument01"
        write = {
            "command": "/opt/homebrew/opt/python@3.14/bin/python3.14 - <<'PY'\n"
            "import json\n"
            f'DOC="{doc_id}"\n'
            'B=["Allison selects Option C, with the dedicated [EP \U0001f680] - Authority Engine '
            'Workspace."]\n'
            'u="https://docs.googleapis.com/v1/documents/"+DOC+":batchUpdate"\n'
            'api("POST",u,{"requests":[{"insertText":{"location":{"index":1},"text":B[0]}}]})\n'
            "PY"
        }
        self.assertTrue(hook.is_write("Execute", write))
        refused_note = (
            "\nI've located the target doc, [HQ][V1.0] Decision Log, under HQ Company Core. "
            "Now running the guarded Q29 insert into it.\n\n"
        )
        self.assertEqual(
            {},
            self.check(
                skills() + [prose(refused_note)],
                "PreToolUse",
                tool_name="Execute",
                tool_input=write,
            ),
        )
        for text in [
            "Found the Decision Log doc. I'll add it at the top, above the repair clarification.",
            "Now running the guarded insert into the [EP \U0001f680] - Authority Engine Workspace.",
            "I won't write to [HQ][V1.0] Decision Log. Running a read instead.",
            "I read [HQ][V1.0] Decision Log and found no duplicate.",
        ]:
            with self.subTest(text=text):
                result = self.check(
                    skills() + [prose(text)], "PreToolUse", tool_name="Execute", tool_input=write
                )
                self.assertIn("Announce", json.dumps(result))

    def test_plain_add_or_record_wording_and_formatter_title_announce_the_write(self):
        # Shapes of refused December 3-5 saves: "add ... to" a named Doc with an unversioned
        # title, and a formatter run whose prose named the Doc title without its tags.
        doc_id = "syntheticDecisionLogDocument02"
        write = {
            "url": f"https://docs.googleapis.com/v1/documents/{doc_id}:batchUpdate",
            "method": "POST",
            "body": {"requests": [{"insertText": {"location": {"index": 1}, "text": "Body"}}]},
        }
        for text in [
            "I'll add a December 2 entry to the Decision Log, above the November 30 entry.",
            "I'll record the founder direction in the Decision Log now.",
            "Appending the dated entry into the Run Log.",
        ]:
            with self.subTest(text=text):
                self.assertEqual(
                    {},
                    self.check(
                        skills() + [prose(text)],
                        "PreToolUse",
                        tool_name="google_api",
                        tool_input=write,
                    ),
                )
        for text in [
            "I'll add it at the top, above the repair clarification.",
            "I won't add anything to the Decision Log yet.",
        ]:
            with self.subTest(text=text):
                self.assertIn(
                    "Announce",
                    json.dumps(
                        self.check(
                            skills() + [prose(text)],
                            "PreToolUse",
                            tool_name="google_api",
                            tool_input=write,
                        )
                    ),
                )
        name = "[A2A][V1.0] Week 4 Operations Implementation Plan"
        fmt_call = {
            "command": f"python3 {hook.FORMATTER} --adapter /existing/server.py "
            f"--subject authorized --document-id {doc_id} --rulebook-id authority "
            f"--name '{name}' --parent-id home"
        }
        ok = "Running the single post-repair format pass on the Week 4 Operations Implementation Plan now."
        self.assertEqual(
            {},
            self.check(
                skills() + [prose(ok)], "PreToolUse", tool_name="Execute", tool_input=fmt_call
            ),
        )
        for text in [
            "Running the single post-repair format pass on the Week 4 plan now.",
            "I won't touch the Week 4 Operations Implementation Plan.",
        ]:
            with self.subTest(text=text):
                self.assertIn(
                    "Announce",
                    json.dumps(
                        self.check(
                            skills() + [prose(text)],
                            "PreToolUse",
                            tool_name="Execute",
                            tool_input=fmt_call,
                        )
                    ),
                )

    def test_sent_user_message_announces_where_turn_text_is_not_journaled(self):
        # Shape of the December 5 CHRO refusal: the host journals tool calls during the turn
        # but assistant text only at its end, and the visible "Saving now to ..." went out
        # through SendUserMessage.
        doc_id = "syntheticRulebookDocument0003"
        write = {
            "url": f"https://docs.googleapis.com/v1/documents/{doc_id}:batchUpdate",
            "method": "POST",
            "body": {"requests": [{"insertText": {"location": {"index": 1}, "text": "Body"}}]},
        }
        sent = "Saving now to [HQ][V1.0] HQ Rulebook, after the November 25 paragraph."
        for tool in sorted(hook.USER_MESSAGE_TOOLS):
            with self.subTest(tool=tool):
                rows = skills() + call(tool, {"message": sent, "status": "normal"}, "sent", "m")
                self.assertEqual(
                    {}, self.check(rows, "PreToolUse", tool_name="google_api", tool_input=write)
                )
        failed = call("SendUserMessage", {"message": sent}, "not delivered", "m")
        failed[-1]["content"][0]["is_error"] = True
        negated = call("SendUserMessage", {"message": "I won't save to the Rulebook."}, "", "m")
        refused = [
            (skills(), True),
            (skills() + failed, True),
            (skills() + call("Other", {"message": sent}, "ok", "m"), True),
            # A sent message is prose, so the refusal asks for a destination, not the tool.
            (skills() + negated, False),
        ]
        for rows, hint in refused:
            with self.subTest(rows=len(rows), hint=hint):
                result = json.dumps(
                    self.check(rows, "PreToolUse", tool_name="google_api", tool_input=write)
                )
                self.assertIn("Announce", result)
                self.assertEqual(hint, "SendUserMessage" in result)

    def test_title_and_destination_binding_stay_in_the_exact_sentence(self):
        fmt_call = {
            "command": f"python3 {hook.FORMATTER} --adapter /existing/server.py "
            "--subject authorized --document-id syntheticDecisionLogDocument04 "
            "--rulebook-id authority --name '[HQ][V2.0] Decision Log' --parent-id home"
        }
        for text, allowed in [
            ("Running the format pass on the Decision Log now.", True),
            ("Running the format pass on [HQ][V2.0] Decision Log now.", True),
            ("Running the format pass on [HQ][V1.0] Decision Log now.", False),
        ]:
            with self.subTest(text=text):
                result = self.check(
                    skills() + [prose(text)], "PreToolUse", tool_name="Execute", tool_input=fmt_call
                )
                self.assertEqual(allowed, result == {})
        write = {
            "url": "https://docs.googleapis.com/v1/documents/syntheticOtherDocument0005:batchUpdate",
            "method": "POST",
            "body": {"requests": [{"insertText": {"location": {"index": 1}, "text": "Body"}}]},
        }
        for text in [
            "I'll add error handling in parse_config.\n\nPlan:",
            "I'll add a test to the suite. Then I'll check the Plan.",
        ]:
            with self.subTest(text=text):
                result = self.check(
                    skills() + [prose(text)], "PreToolUse", tool_name="google_api", tool_input=write
                )
                self.assertIn("Announce", json.dumps(result))
        self.assertEqual(
            {},
            self.check(
                skills() + [prose("I'll add the entry to [HQ][V1.0] Decision Log now.")],
                "PreToolUse",
                tool_name="google_api",
                tool_input=write,
            ),
        )

    def test_claude_code_stop_feedback_rows_are_not_a_new_request(self):
        # Rows shaped like the Claude desktop session whose three formatter calls were
        # refused after its Stop hook asked for them: a user row marked as hook output
        # plus an api-request-blob copy of the same request.
        doc_id = "syntheticClaudeDesktopDoc0001"
        name = "[EP-Product][V1.0] Synthetic Assessment, December 1 2026"
        write = {
            "url": f"https://docs.googleapis.com/v1/documents/{doc_id}:batchUpdate",
            "method": "POST",
            "body": {"requests": [{"insertText": {"location": {"index": 1}, "text": "Body"}}]},
        }
        fmt_call = {
            "command": f"python3 {hook.FORMATTER} --adapter /existing/server.py "
            f"--subject authorized --document-id {doc_id} --rulebook-id authority "
            f"--name '{name}' --parent-id home"
        }
        feedback = (
            "Stop hook feedback:\nThe native document save has no successful "
            "formatting/readback after its last write."
        )
        saved = (
            f"The assessment is saved as [{name}]"
            f"(https://docs.google.com/document/d/{doc_id}/edit), in the home folder."
        )
        running = (
            "Running the formatter on the saved document with the existing Google adapter, "
            "the live Rulebook and the exact document name and parent folder."
        )
        blob = (
            "<system-reminder>\nThe text below is the output of a hook, not a message from "
            "the user.\n" + feedback + "\n</system-reminder>"
        )

        def row(kind, msg, **extra):
            return {"type": kind, "message": msg, **extra}

        def rows(announced=True, then_user=False):
            out = [row("user", message("user", "Assess the history and save it."))]
            out += [row(m["role"], m) for m in skills()]
            written = json.dumps({"documentId": doc_id})
            out += [
                row(m["role"], m)
                for m in call("mcp__google_workspace__google_api", write, written, "write")
            ]
            if announced:
                out.append(row("assistant", prose(saved)))
            out.append(
                row("user", message("user", feedback), isMeta=True, rowSource="hook", hookText=True)
            )
            out.append(row("api-request-blob", message("user", blob)))
            out.append(row("api-request-blob", message("system", "Stop hook blocking error.")))
            if then_user:
                out.append(row("user", message("user", "Now do the next one.")))
            out.append(row("assistant", prose(running)))
            return out

        def run(transcript, kind, **extra):
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "session.jsonl"
                path.write_text("".join(json.dumps(x) + "\n" for x in transcript))
                event = {"hook_event_name": kind, "transcript_path": str(path), **extra}
                return hook.check(event, recheck=lambda receipt, args: None)

        self.assertEqual({}, run(rows(), "PreToolUse", tool_name="Bash", tool_input=fmt_call))
        # The hook row must not clear the unverified write either.
        stop = run(rows(), "Stop")
        self.assertEqual("block", stop["decision"])
        self.assertIn("no successful formatting/readback", stop["reason"])
        # The announcement requirement itself stays.
        for transcript in (rows(announced=False), rows(then_user=True)):
            result = run(transcript, "PreToolUse", tool_name="Bash", tool_input=fmt_call)
            self.assertIn("Announce", json.dumps(result))

    def test_negation_word_inside_the_target_name_does_not_cancel_the_announcement(self):
        # Shape of three refused December 5 formatter runs: the Doc's own title contains "Never".
        doc_id = "syntheticResearchWeek11Document03"
        name = "[HQ-People][V1.0] Research Week 11 The Company That Never Stops Learning"
        fmt_call = {
            "command": f"python3 {hook.FORMATTER} --adapter /existing/server.py "
            f"--subject authorized --document-id {doc_id} --rulebook-id authority "
            f"--name '{name}' --parent-id home"
        }
        for text in [
            f"I'll format `{name}` (ID `{doc_id}`) in its existing HQ People folder. "
            "This changes styles only, not wording.",
            "I'll format Research Week 11 The Company That Never Stops Learning in HQ People.",
            f"I'll format the existing Google Doc `{doc_id}` in the People folder.",
        ]:
            with self.subTest(text=text):
                self.assertEqual(
                    {},
                    self.check(
                        skills() + [prose(text)],
                        "PreToolUse",
                        tool_name="Execute",
                        tool_input=fmt_call,
                    ),
                )
        for text in [
            f"I won't format `{name}` yet.",
            f"I will not run the formatter on {doc_id}.",
            "Never mind the Research Week 11 The Company That Never Stops Learning run.",
        ]:
            with self.subTest(text=text):
                self.assertIn(
                    "Announce",
                    json.dumps(
                        self.check(
                            skills() + [prose(text)],
                            "PreToolUse",
                            tool_name="Execute",
                            tool_input=fmt_call,
                        )
                    ),
                )

    def test_negative_prose_is_not_a_destination_announcement(self):
        for text in [
            "I am not saving this to HQ Operations.",
            "I will not save this in HQ Operations.",
            "I won't save this to HQ Operations.",
        ]:
            result = self.check(
                skills() + [prose(text)], "PreToolUse", tool_name="Execute", tool_input=WRITE
            )
            self.assertIn("Announce", json.dumps(result))

    def test_repeated_invalid_stop_is_not_a_delivery_pass(self):
        rows = call("Execute", FORMAT, RECEIPT) + [prose(f"Updated [existing TEST Doc]({URL}).")]
        self.assertEqual("block", self.check(rows)["decision"])
        self.assertEqual({}, self.check(rows, stop_hook_active=True))
        rows += [prose(f"Saved [{NAME}]({URL}).")]
        self.assertEqual({}, self.check(rows, stop_hook_active=True))

    def test_first_unsupported_named_style_refuses_before_preparation(self):
        for named in ["HEADING_3", "HEADING_4", "SUBTITLE"]:
            with self.assertRaisesRegex(ValueError, named + " has no live Rulebook size"):
                fmt.style_requests(
                    doc(paragraph("Existing wording\n", style=named)), fmt.policy(POLICY), NAME
                )

    def test_identical_words_do_not_hide_moved_hyperlinks(self):
        original = doc(paragraph("X X\n"))
        original["body"]["content"][0]["paragraph"]["elements"] = [
            {
                "textRun": {
                    "content": "X",
                    "textStyle": {"link": {"url": "https://example.test/first"}},
                }
            },
            {"textRun": {"content": " X\n", "textStyle": {}}},
        ]
        changed = copy.deepcopy(original)
        changed["body"]["content"][0]["paragraph"]["elements"] = [
            {"textRun": {"content": "X ", "textStyle": {}}},
            {
                "textRun": {
                    "content": "X",
                    "textStyle": {"link": {"url": "https://example.test/first"}},
                }
            },
            {"textRun": {"content": "\n", "textStyle": {}}},
        ]
        self.assertNotEqual(fmt.links_of(original), fmt.links_of(changed))

    class API:
        def __init__(self, layout=None, flip=None):
            self.layout = layout
            self.flip = flip
            self.writes = []
            self.reads = []
            self.meta_reads = 0

        def request(self, url, *args):
            return POLICY

        def json(self, url, method="GET", body=None):
            self.reads.append(url)
            if method == "POST":
                self.writes.append(body)
                return {"documentId": "synthetic"}
            if urlsplit(url).hostname == "docs.googleapis.com":
                base = doc(paragraph("Synthetic Save\n", style="TITLE"), paragraph("Body\n", 16))
                base["documentId"] = "synthetic"
                base["documentStyle"] = {
                    "pageSize": {
                        "width": {"magnitude": 612, "unit": "PT"},
                        "height": {"magnitude": 792, "unit": "PT"},
                    }
                }
                if self.layout == "tabs" and "includeTabsContent=true" in url:
                    base["tabs"] = [
                        {"documentTab": {"body": copy.deepcopy(base["body"])}},
                        {"documentTab": {"body": copy.deepcopy(base["body"])}},
                    ]
                if self.layout == "header":
                    base["headers"] = {"h": {"content": [paragraph("Header\n")]}}
                if self.layout == "card":
                    base["documentStyle"]["pageSize"] = {
                        "width": {"magnitude": 288, "unit": "PT"},
                        "height": {"magnitude": 432, "unit": "PT"},
                    }
                return base
            meta = {
                "id": "synthetic",
                "name": NAME,
                "parents": ["home"],
                "mimeType": "application/vnd.google-apps.document",
                "trashed": False,
                "version": "1",
            }
            if "/authority" not in url:
                self.meta_reads += 1
                if self.meta_reads > 1 and self.flip:
                    meta.update(self.flip)
            return meta

        def pdf(self, document_id):
            return b"unsupported fixture pdf"

    def test_real_complete_layout_refusals_precede_every_write(self):
        for layout in ["tabs", "header", "card"]:
            api = self.API(layout=layout)
            with self.subTest(layout=layout):
                with self.assertRaises(ValueError):
                    fmt.format_doc(api, "synthetic", "authority", NAME, "home")
                self.assertEqual([], api.writes)

    def test_final_identity_is_rechecked_before_verified_receipt(self):
        for change in [{"trashed": True}, {"id": "different"}, {"mimeType": "application/pdf"}]:
            api = self.API(flip=change)
            with patch.object(fmt, "verify_native"), patch.object(fmt, "verify_pdf"):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    fmt.format_doc(api, "synthetic", "authority", NAME, "home")

    def test_external_title_insertion_cannot_be_attributed_to_the_formatter(self):
        class Changed(self.API):
            def json(self, url, method="GET", body=None):
                result = super().json(url, method, body)
                if (
                    method == "GET"
                    and urlsplit(url).hostname == "docs.googleapis.com"
                    and self.writes
                ):
                    result["body"]["content"] = [
                        paragraph("Synthetic Save\n", 1, "TITLE"),
                        paragraph("Synthetic Save\n", 16, "TITLE"),
                        paragraph("Body\n", 31),
                    ]
                return result

        api = Changed()
        with patch.object(fmt, "verify_native"), patch.object(fmt, "verify_pdf"):
            with self.assertRaisesRegex(ValueError, "wording"):
                fmt.format_doc(api, "synthetic", "authority", NAME, "home")
        self.assertFalse(any("insertText" in r for write in api.writes for r in write["requests"]))

    class Concurrent(API):
        """Another writer lands between each read and the first chunk, `races` times."""

        MISMATCH = (
            "Google write https://docs.googleapis.com/v1/documents/synthetic:batchUpdate failed "
            "with HTTP 400: The required revision ID 'rev{}' does not match the latest revision."
        )

        def __init__(self, races):
            super().__init__()
            self.races, self.raced, self.slept = races, 0, []

        def sleep(self, seconds):
            self.slept.append(seconds)

        def json(self, url, method="GET", body=None):
            result = super().json(url, method, body)
            if method == "POST" and len(self.writes) <= self.races:
                self.raced += 1
                raise fmt.GoogleError(
                    self.MISMATCH.format(body["writeControl"]["requiredRevisionId"])
                )
            if method == "GET" and urlsplit(url).hostname == "docs.googleapis.com":
                result["revisionId"] = f"rev{self.raced + 1}"
                if self.raced:
                    result["body"]["content"].append(paragraph("Concurrent entry\n", 21))
            return result

    def test_concurrent_write_before_first_chunk_replans_from_the_new_revision(self):
        api = self.Concurrent(races=1)
        with patch.object(fmt, "verify_native"), patch.object(fmt, "verify_pdf"):
            receipt = fmt.format_doc(api, "synthetic", "authority", NAME, "home")
        self.assertTrue(receipt["verified"])
        self.assertEqual(
            ["rev1", "rev2"], [w["writeControl"]["requiredRevisionId"] for w in api.writes]
        )
        replanned = {r[next(iter(r))]["range"]["startIndex"] for r in api.writes[1]["requests"]}
        self.assertIn(21, replanned)
        self.assertEqual([fmt.REVISION_DELAYS[0]], api.slept)

    def test_persistent_concurrent_writes_stop_after_bounded_attempts_with_cause(self):
        api = self.Concurrent(races=99)
        with self.assertRaisesRegex(
            ValueError, r"kept changing .* all 3 attempts.*No formatting was applied.*HTTP 400"
        ):
            fmt.format_doc(api, "synthetic", "authority", NAME, "home")
        self.assertEqual(fmt.REVISION_ATTEMPTS, len(api.writes))
        self.assertEqual(list(fmt.REVISION_DELAYS), api.slept)

    def test_revision_mismatch_after_an_applied_chunk_fails_closed(self):
        error = fmt.GoogleError(self.Concurrent.MISMATCH.format("r1"))

        class Writes:
            def __init__(self, fail_at):
                self.calls, self.fail_at = 0, fail_at

            def json(self, url, method="GET", body=None):
                self.calls += 1
                if self.calls == self.fail_at:
                    raise error
                return {"writeControl": {"requiredRevisionId": "r1"}}

        many = [{"insertText": {"text": "x" * 400}}] * 2000
        for api, requests, earlier in [(Writes(2), many, False), (Writes(1), many[:1], True)]:
            with self.subTest(earlier=earlier), self.assertRaises(ValueError) as caught:
                fmt.batch_update(api, "synthetic", "r0", requests, earlier_writes=earlier)
            self.assertNotIsInstance(caught.exception, fmt.RevisionMismatch)
            self.assertIn("after earlier chunks applied", str(caught.exception))

    def test_verified_plain_live_name_is_formatted_like_a_prefixed_name(self):
        plain = "Synthetic Save"

        class Plain(self.API):
            def json(self, url, method="GET", body=None):
                result = super().json(url, method, body)
                if method == "GET" and "/drive/" in url and "/authority" not in url:
                    result["name"] = plain
                return result

        api = Plain()
        with patch.object(fmt, "verify_native"), patch.object(fmt, "verify_pdf"):
            receipt = fmt.format_doc(api, "synthetic", "authority", plain, "home")
        self.assertTrue(receipt["verified"])
        self.assertEqual(plain, receipt["name"])
        self.assertTrue(api.writes)
        for unverified in [NAME, plain + " ", "", " \n", "Synthetic\nSave"]:
            api = Plain()
            with self.subTest(name=unverified), self.assertRaises(ValueError):
                fmt.format_doc(api, "synthetic", "authority", unverified, "home")
            self.assertEqual([], api.writes)

    def test_malformed_receipt_returns_a_structured_block(self):
        raw = json.loads(RECEIPT.split(hook.MARKER)[1])
        for receipt in [{k: v for k, v in raw.items() if k != "url"}, [], {**raw, "parents": None}]:
            body = "exit 0\n" + hook.MARKER + json.dumps(receipt) + "\n"
            rows = call("Execute", FORMAT, body) + [prose(f"Saved [{NAME}]({URL}).")]
            self.assertEqual("block", self.check(rows)["decision"])

    def test_actual_api_failure_does_not_poison_a_later_same_doc_recovery(self):
        value = {
            "method": "POST",
            "url": "https://docs.googleapis.com/v1/documents/synthetic:batchUpdate",
            "body": {"requests": []},
        }
        rows = call(
            "mcp__google_workspace__google_api",
            value,
            json.dumps({"status": 400, "response": "invalid request"}),
            "failed",
        )
        self.assertEqual([], hook.evidence(rows)[1])
        rows += call(
            "mcp__google_workspace__google_api",
            value,
            json.dumps({"status": 200, "response": json.dumps({"documentId": "synthetic"})}),
            "retried",
        )
        rows += call("Execute", FORMAT, RECEIPT, "formatter") + [prose(f"Saved [{NAME}]({URL}).")]
        self.assertEqual({}, self.check(rows))
        unknown = call(
            "mcp__google_workspace__google_api",
            value,
            json.dumps({"status": 502, "response": "outcome uncertain"}),
            "uncertain",
        )
        self.assertEqual({"synthetic"}, hook.evidence(unknown)[1][0][1])
        self.assertEqual("block", self.check(unknown)["decision"])
        unknown += call("Execute", FORMAT, RECEIPT, "formatter") + [
            prose(f"Saved [{NAME}]({URL}).")
        ]
        self.assertEqual({}, self.check(unknown))

    def test_h2_effective_color_is_checked_after_native_readback(self):
        document = doc(
            paragraph("Synthetic Save\n", style="TITLE"), paragraph("Heading\n", 16, "HEADING_2")
        )
        for request in fmt.style_requests(document, fmt.policy(POLICY), NAME):
            if "updateParagraphStyle" in request:
                u = request["updateParagraphStyle"]
                p = next(
                    x
                    for x in fmt.paragraphs(document)
                    if x["startIndex"] == u["range"]["startIndex"]
                )
                p["paragraph"]["paragraphStyle"] = copy.deepcopy(u["paragraphStyle"])
        with self.assertRaisesRegex(ValueError, "color"):
            fmt.verify_native(document, fmt.policy(POLICY), NAME)


class ConnectorEvidenceTests(unittest.TestCase):
    def test_real_read_only_source_inspections_do_not_require_a_save_transcript(self):
        commands = [
            "sed -n '180,290p' hooks/native_save.py; sed -n '461,560p' scripts/format_native_doc.py",
            "rg -n 'class |def ' scripts/format_native_doc.py",
            "rg -n '(class|def)' scripts/format_native_doc.py",
            "head -20 scripts/format_native_doc.py",
            "tail -20 scripts/format_native_doc.py",
            "rg -n 'format_native_doc.py' hooks/native_save.py | head -20",
        ]
        for command in commands:
            for tool in ["Bash", "Execute"]:
                event = {
                    "hook_event_name": "PreToolUse",
                    "tool_name": tool,
                    "tool_input": {"command": command},
                }
                self.assertEqual({}, hook.check(event), command)

    def test_read_inspection_never_waives_executing_helpers_or_sed_programs(self):
        for command in [
            "rg --pre 'python3 /tmp/format_native_doc.py' pattern source",
            "sed -n '1e python3 /tmp/format_native_doc.py' source",
            "sed -n '1w output' scripts/format_native_doc.py",
            "sed -n '1p' scripts/format_native_doc.py; " + WRITE["command"],
            "cat =(" + FORMAT["command"] + ")",
            "rg pattern =(" + FORMAT["command"] + ")",
            "cat *(e:'" + FORMAT["command"] + "':)",
        ]:
            self.assertTrue(hook.is_write("Bash", {"command": command}), command)

    check = HookTests.check

    def test_actual_formatter_file_inspection_is_not_a_native_write(self):
        for command in [
            "ls /tmp/format_native_doc.py",
            "test -f /tmp/format_native_doc.py",
            "cat /tmp/format_native_doc.py",
            f"ls -l '{hook.FORMATTER}'",
            f"python3 '{hook.FORMATTER}' --help",
        ]:
            for name in ["Bash", "Execute"]:
                with self.subTest(command=command, name=name):
                    self.assertFalse(hook.is_write(name, {"command": command}))
                    self.assertEqual(
                        {},
                        hook.check(
                            {
                                "hook_event_name": "PreToolUse",
                                "tool_name": name,
                                "tool_input": {"command": command},
                            }
                        ),
                    )

    def test_formatter_execution_and_compound_writes_still_require_the_guard(self):
        for command in [
            FORMAT["command"],
            FORMAT["command"].replace(hook.FORMATTER, "/tmp/format_native_doc.py"),
            "ls /tmp/format_native_doc.py && " + FORMAT["command"],
            "test -f /tmp/format_native_doc.py; " + WRITE["command"],
            'cat "$(python3 /tmp/format_native_doc.py)"',
            "python3 /tmp/format_native_doc.py --help; python3 /tmp/format_native_doc.py --document-id x",
            "python3 /tmp/untrusted/format_native_doc.py --help",
        ]:
            with self.subTest(command=command):
                self.assertTrue(hook.is_write("Bash", {"command": command}))

    def test_commands_that_only_name_the_formatter_are_not_formatter_calls(self):
        # Shapes of real calls the guard refused with "six required arguments".
        cache = "/Users/example/.factory/plugins/cache/marketplace/operating-doctrine"
        script = "skills/document-formatting-standard/scripts/" + Path(hook.FORMATTER).name
        commands = [
            "/opt/homebrew/opt/python@3.14/bin/python3.14 - <<'PY'\n"
            "import importlib.util,json,pathlib\n"
            'spec=importlib.util.spec_from_file_location("bridge","/Users/example/.factory/'
            'session-inbox/bridge.py");b=importlib.util.module_from_spec(spec);'
            "spec.loader.exec_module(b)\n"
            'msg="""TASK-8 formatter-only run: REFUSED.\n'
            f"One standalone canonical 7f3dfc0ad5e2 {Path(hook.FORMATTER).name} call with the six "
            'required arguments was rejected before execution."""\n'
            'b.post("/sessions/07242268/messages", json={"text": msg})\nPY',
            f"ls -la {cache}/ 2>&1; ls {cache}/7f3dfc0ad5e2/{script} 2>&1",
            "gh pr view 552 -R ExpertPartners/expert-partners-skills --json state,mergeCommit "
            "--jq '{state,merge:.mergeCommit.oid}'; "
            f"shasum -a 256 {cache}/*/{script} | tail -3",
            f"ls -la {cache}/ && shasum -a 256 {cache}/6e0659d8c9c7/{script}",
            f"python3 -c \"import hashlib; p='{cache}/186bf8aa435c/{script}'; "
            "print(hashlib.sha256(open(p,'rb').read()).hexdigest())\"",
        ]
        for command in commands:
            for name in ["Bash", "Execute"]:
                with self.subTest(command=command, name=name):
                    self.assertFalse(hook.is_write(name, {"command": command}))
                    self.assertEqual(
                        {},
                        self.check(
                            skills(), "PreToolUse", tool_name=name, tool_input={"command": command}
                        ),
                    )

    def test_commands_that_run_or_load_the_formatter_are_still_formatter_calls(self):
        path = hook.FORMATTER
        commands = [
            f"python3 - <<'PY'\nimport importlib.util\nF='{path}'\n"
            "spec=importlib.util.spec_from_file_location('f',F)\n"
            "m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)\nPY",
            f"python3 -c \"import runpy; runpy.run_path('{path}')\"",
            f"python3 -c \"exec(open('{path}').read())\"",
            f"python3 -c \"import subprocess; subprocess.run(['python3', '{path}'])\"",
            f"python3 - <<PY\n$(cat {path})\nPY",
            f"python3 < {path}",
            f"cat {path} | python3",
            f"echo {path} | xargs python3",
            f"ls {path}\npython3 {path} --document-id x",
            f"bash -c 'python3 {path} --name x'",
            f"sh <<'SH'\npython3 {path} --name x\nSH",
            f"python3 /tmp/other.py {path}",
            f"python3 -m runpy {path}",
            f"node -e \"require('child_process').execSync('python3 {path}')\"",
            f"/tmp/tool {path}",
            f"cp {path} /tmp/copy.py && python3 /tmp/copy.py",
        ]
        for command in commands:
            with self.subTest(command=command):
                self.assertTrue(hook.is_write("Bash", {"command": command}))
                result = self.check(
                    skills() + [prose(f"I am saving the formatter pass into {NAME}.")],
                    "PreToolUse",
                    tool_name="Execute",
                    tool_input={"command": command},
                )
                self.assertIn("six required arguments", json.dumps(result))
        # The canonical standalone call is still checked, not waived.
        self.assertIn(
            "Announce",
            json.dumps(self.check(skills(), "PreToolUse", tool_name="Execute", tool_input=FORMAT)),
        )
        announced = skills() + [prose(f"I am saving the formatter pass into {NAME}.")]
        self.assertEqual(
            {}, self.check(announced, "PreToolUse", tool_name="Execute", tool_input=FORMAT)
        )

    def test_superseded_release_path_is_refused_with_the_current_path(self):
        script = "skills/document-formatting-standard/scripts/" + Path(hook.FORMATTER).name
        old = (
            f"/Users/example/.factory/plugins/cache/market/operating-doctrine/3ce12e18f8bb/{script}"
        )
        announced = skills() + [prose(f"I am saving the formatter pass into {NAME}.")]
        for python in ["python3", "/opt/homebrew/opt/python@3.14/bin/python3.14"]:
            command = FORMAT["command"].replace(f"python3 {hook.FORMATTER}", f"{python} {old}")
            with self.subTest(python=python):
                self.assertTrue(hook.is_write("Execute", {"command": command}))
                reason = self.check(
                    announced, "PreToolUse", tool_name="Execute", tool_input={"command": command}
                )["hookSpecificOutput"]["permissionDecisionReason"]
                self.assertIn(f"{old} is superseded", reason)
                self.assertIn(f"Run this session's canonical formatter {hook.FORMATTER}", reason)
        # Paths outside an installed skill keep the generic refusal and name no current path.
        reason = self.check(
            announced,
            "PreToolUse",
            tool_name="Execute",
            tool_input={"command": f"python3 /tmp/untrusted/{Path(hook.FORMATTER).name} --name x"},
        )["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertNotIn("superseded", reason)
        self.assertIn("six required arguments", reason)
        self.assertEqual(
            {}, self.check(announced, "PreToolUse", tool_name="Execute", tool_input=FORMAT)
        )

    def test_metadata_only_and_malformed_conversation_never_establish_evidence(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "session.jsonl"
            for row in [
                {},
                {"type": "system", "subtype": "init"},
                {"type": "message", "message": {"role": "assistant", "content": [None]}},
                {"type": "message", "message": {"role": "assistant", "content": []}},
                {
                    "type": "message",
                    "message": {"role": "assistant", "content": [{"type": "tool_use"}]},
                },
            ]:
                with self.subTest(row=row):
                    path.write_text(json.dumps(row) + "\n")
                    result = hook.check({"hook_event_name": "Stop", "transcript_path": str(path)})
                    self.assertIs(False, result["continue"])
                    self.assertIn("unverified", result["stopReason"].lower())
                    self.assertEqual(
                        "deny",
                        hook.check(
                            {
                                "hook_event_name": "PreToolUse",
                                "transcript_path": str(path),
                                "tool_name": "mcp__Google_Docs__update_doc",
                                "tool_input": {"documentId": "synthetic"},
                            }
                        )["hookSpecificOutput"]["permissionDecision"],
                    )

    def test_real_messages_preserve_harmless_metadata_and_normalize_string_content(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "session.jsonl"
            rows = [
                {"type": "system", "subtype": "init"},
                {"type": "message", "message": {"role": "user", "content": "Explain this."}},
                {
                    "type": "message",
                    "message": {"role": "assistant", "content": "Here is the explanation."},
                },
            ]
            path.write_text("".join(json.dumps(row) + "\n" for row in rows))
            messages = hook.records(path)
            self.assertEqual(2, len(messages))
            self.assertEqual([{"type": "text", "text": "Explain this."}], messages[0]["content"])
            self.assertEqual(
                {}, hook.check({"hook_event_name": "Stop", "transcript_path": str(path)})
            )

    def test_actual_connector_writes_require_procedures_and_bind_native_targets(self):
        cases = [
            (
                "mcp__Google_Docs__update_doc",
                {
                    "documentId": "synthetic",
                    "requests": [{"insertText": {"location": {"index": 1}, "text": "TEST"}}],
                },
                '{"replies":[{"errors":[],"api_replies":[{}]}],"writeControl":{"requiredRevisionId":"saved"}}',
            ),
            (
                "mcp__Google_Drive__create_file",
                {
                    "contentMimeType": "application/vnd.google-apps.document",
                    "parentId": "home",
                    "title": NAME,
                },
                '{"id":"synthetic","mimeType":"application/vnd.google-apps.document","parentId":"home"}',
            ),
        ]
        for name, value, response in cases:
            with self.subTest(name=name):
                self.assertTrue(hook.is_write(name, value))
                denied = self.check([], "PreToolUse", tool_name=name, tool_input=value)
                self.assertEqual("deny", denied["hookSpecificOutput"]["permissionDecision"])
                rows = skills() + [prose("I will save this in the existing company home.")]
                rows += call(name, value, response)
                self.assertEqual({"synthetic"}, hook.evidence(rows)[1][-1][1])
                self.assertEqual("block", self.check(rows)["decision"])
                rows += call("Execute", FORMAT, RECEIPT, "format")
                rows += [prose(f"[{NAME}]({URL})")]
                self.assertEqual({}, self.check(rows))

    def test_native_connector_inspection_metadata_and_json_proofs_stay_usable(self):
        for name, value in [
            ("mcp__Google_Docs__read_doc", {"documentId": "synthetic"}),
            ("mcp__Google_Drive__update_file", {"fileId": "synthetic", "title": "Existing"}),
            (
                "mcp__Google_Drive__create_file",
                {
                    "contentMimeType": "application/json",
                    "content": '{"documentId":"synthetic","mimeType":"application/vnd.google-apps.document"}',
                },
            ),
        ]:
            with self.subTest(name=name):
                self.assertFalse(hook.is_write(name, value))
                self.assertEqual(
                    {},
                    hook.check(
                        {"hook_event_name": "PreToolUse", "tool_name": name, "tool_input": value}
                    ),
                )

    def test_readable_but_invalid_local_transcript_still_denies(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "local.jsonl"
            for body in ["", "invalid json"]:
                path.write_text(body)
                base = {"transcript_path": str(path), "hook_event_name": "Stop"}
                self.assertIs(False, hook.check(base)["continue"])
                self.assertEqual(
                    {"continue": False}, hook.check({**base, "stop_hook_active": True})
                )
                result = hook.check(
                    {
                        **base,
                        "hook_event_name": "PreToolUse",
                        "tool_name": "mcp__Google_Docs__update_doc",
                        "tool_input": {},
                    }
                )
                self.assertEqual("deny", result["hookSpecificOutput"]["permissionDecision"])


class CloudHookTests(unittest.TestCase):
    def setUp(self):
        cache = tempfile.TemporaryDirectory()
        self.addCleanup(cache.cleanup)
        self.enterContext(patch.dict(os.environ, XDG_CACHE_HOME=cache.name))

    def event(self, kind, name="", args=None, data=None, **extra):
        return hook.check(
            {
                "hook_event_name": kind,
                "session_id": "session",
                "tool_name": name,
                "tool_input": args or {},
                "tool_response": data,
                **extra,
            }
        )

    def write(self):
        tool = "mcp__Google_Docs__update_doc"
        args = {"documentId": "saved"}
        pre = self.event("PreToolUse", tool, args)
        self.assertNotIn("permissionDecision", json.dumps(pre))
        self.event("PostToolUse", tool, args, {"documentId": "saved"})

    def test_once_across_missing_paths_and_stops(self):
        self.write()
        self.assertIn("stopReason", self.event("Stop", transcript_path="/no-such-session"))
        self.assertEqual({"continue": False}, self.event("Stop", stop_hook_active=True))
        self.assertEqual({"continue": False}, self.event("Stop"))
        self.assertIn("stopReason", self.event("Stop", session_id="another"))

    def test_unflushed_mac_journal_preserves_prewrite_guard(self):
        path = str(Path.home() / ".claude/projects/project/session.jsonl")

        def pre(path):
            return self.event(
                "PreToolUse",
                "mcp__Google_Docs__update_doc",
                {"documentId": "saved"},
                transcript_path=path,
            )

        with patch.object(sys, "platform", "darwin"):
            self.assertEqual("deny", pre(path)["hookSpecificOutput"]["permissionDecision"])
            self.assertNotIn(
                "permissionDecision", pre("/cloud/missing.jsonl")["hookSpecificOutput"]
            )
        with patch.object(sys, "platform", "linux"):
            self.assertNotIn("permissionDecision", pre(path)["hookSpecificOutput"])

    def test_native_docs_and_drive_evidence_must_follow_last_write(self):
        self.write()
        self.event(
            "PostToolUse",
            "mcp__google_drive_get_file_metadata",
            {"fileId": "saved"},
            {"structuredContent": {"id": "saved", "parent_ids": ["home"]}},
        )
        self.event(
            "PostToolUse",
            "mcp__google_drive_get_document_text",
            {"document_id": "saved"},
            {"documentId": "saved", "paragraphs": [{"text": "hello"}]},
        )
        self.assertEqual({}, self.event("Stop"))
        self.write()
        self.assertIn("unverified", self.event("Stop")["stopReason"])

    def test_gateway_actual_envelope_and_nested_folder(self):
        self.write()
        self.event(
            "PostToolUse",
            "mcp__drive_brain_gateway__read",
            {"id": "saved"},
            {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(
                            {
                                "file": {"id": "saved"},
                                "folder": {"id": "home", "depth": 1},
                                "contentSha256": "digest",
                                "text": "hello",
                            }
                        ),
                    }
                ]
            },
        )
        self.assertEqual({}, self.event("Stop"))

    def test_unrelated_empty_or_failed_read_cannot_verify(self):
        self.write()
        for response in [
            {"file": {"id": "other", "parents": ["home"]}, "text": "content"},
            {"file": {"id": "saved", "parents": ["home"]}, "text": "  "},
            {"isError": True, "file": {"id": "saved", "parents": ["home"]}, "text": "oops"},
        ]:
            self.event(
                "PostToolUse",
                "mcp__drive_brain_gateway__read",
                {"id": "saved"},
                {**response, "contentSha256": "digest"},
            )
        self.assertIn("stopReason", self.event("Stop"))


class SourceProjectionTests(unittest.TestCase):
    def test_actual_corrupt_closer_refuses_before_any_native_write(self):
        malformed = (
            'TODAY FAILURE TRACKER BEGIN v1\n{"schemaVersion":1,"rows":[]}\n'
            'TODAY FAILURE TRACKER ENDer handoff runner\n{"rows":[]}\n'
            'TODAY FAILURE TRACKER END\n'
        )

        class Broken(ReviewRegressionTests.API):
            def json(self, url, method="GET", body=None):
                value = super().json(url, method, body)
                if method == "GET" and urlsplit(url).hostname == "docs.googleapis.com":
                    value["body"]["content"][1] = paragraph(malformed, 16)
                return value

        api = Broken()
        with self.assertRaisesRegex(ValueError, "Malformed source projection"):
            fmt.format_doc(api, "synthetic", "authority", NAME, "home")
        self.assertEqual([], api.writes)

    def test_full_payload_and_both_exact_boundaries_are_required(self):
        good = 'TODAY FAILURE TRACKER BEGIN v1\n{"rows":[]}\nTODAY FAILURE TRACKER END\n'
        for text in [
            good + good,
            good.replace('END\n', 'END appended history\n'),
            good.replace('{"rows":[]}', '{"rows":[]}\n{"old":true}'),
            good.replace('BEGIN v1', 'BEGIN v2'),
            good.replace('{"rows":[]}', '{"value":NaN}'),
            good.replace('TODAY FAILURE TRACKER END\n', ''),
            'TODAY FAILURE TRACKER END\n',
        ]:
            with self.subTest(text=text), self.assertRaises(ValueError):
                fmt.source_projection_integrity(text)

    def test_valid_payloads_and_multiple_handoff_instances_remain_usable(self):
        text = 'Retained ordinary history.\nTODAY CHANGE LOG BEGIN v1\n{"rows":[]}\nTODAY CHANGE LOG END\n'
        text += 'HANDOFF REGISTER BEGIN v2\nroute_id | sender | receiver\nTEST | Sender | Receiver\nHANDOFF REGISTER END\n'
        text += 'HANDOFF INSTANCE BEGIN v2\nroute_id=TEST\ninstance_id=one\nHANDOFF INSTANCE END\n'
        text += 'HANDOFF INSTANCE BEGIN v2\nroute_id=TEST\ninstance_id=two\nHANDOFF INSTANCE END\n'
        proof = fmt.source_projection_integrity(text)
        self.assertEqual([1, 1, 2], [len(x["payload_sha256"]) for x in proof])
        self.assertEqual([], fmt.source_projection_integrity('Ordinary working note.\n'))


if __name__ == "__main__":
    unittest.main()
