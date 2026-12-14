"""Synthetic unit fixtures for the actual Codex journal schema, not native acceptance."""

import importlib.util
import json
from pathlib import Path
import shlex
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("codex_save_hook", ROOT / "hooks/native_save.py")
hook = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hook)

META = {
    "type": "session_meta",
    "payload": {"id": "synthetic-session", "originator": "Codex Desktop", "cli_version": "test"},
}
WRITE = {
    "url": "https://docs.googleapis.com/v1/documents/synthetic:batchUpdate",
    "method": "POST",
    "body": {"requests": []},
}


def command_execution(call_id, command, output, status="completed"):
    """Shape of the December 13 Codex Desktop journal: the host records every executed
    shell command as a completed item with its argv, status and aggregated output."""
    return {
        "type": "event_msg",
        "payload": {
            "type": "item_completed",
            "item": {
                "type": "CommandExecution",
                "id": call_id,
                "command": ["/bin/zsh", "-lc", command],
                "status": status,
                "exit_code": 0 if status == "completed" else 1,
                "aggregated_output": output,
            },
        },
    }


def mcp_tool_call(call_id, server, tool, arguments, result):
    return {
        "type": "event_msg",
        "payload": {
            "type": "item_completed",
            "item": {
                "type": "McpToolCall",
                "id": call_id,
                "server": server,
                "tool": tool,
                "arguments": arguments,
                "status": "completed",
                "result": result,
            },
        },
    }


def skill_source(name):
    return Path(hook.__file__).resolve().parents[1] / "skills" / name / "SKILL.md"


def skill_read_command():
    root = str(Path(hook.__file__).resolve().parents[1])
    return "cat " + root + "/skills/{" + ",".join(sorted(hook.SKILLS)) + "}/SKILL.md"


def drive_write_event(document_id="synthetic-document-0001"):
    return {
        "hook_event_name": "PreToolUse",
        "transcript_path": None,
        "tool_name": "mcp__codex_apps__google_drive__batch_update_document",
        "tool_input": {"document_id": document_id, "requests": []},
    }


def response(kind, **values):
    return {"type": "response_item", "payload": {"type": kind, **values}}


def prose(role, text, **values):
    return response(
        "message",
        role=role,
        content=[{"type": "output_text" if role == "assistant" else "input_text", "text": text}],
        **values,
    )


class CodexTranscriptTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "rollout.jsonl"

    def read(self, rows):
        self.path.write_text("".join(json.dumps(row) + "\n" for row in rows))
        return hook.records(self.path)

    def test_actual_message_shapes_allow_a_no_save_turn_to_stop(self):
        rows = [
            META,
            {"type": "event_msg", "payload": {"type": "task_started"}},
            response("additional_tools", role="developer", tools=[]),
            prose("developer", "Host instructions are not assistant prose."),
            prose("user", "Reply with the no-save diagnostic."),
            response("reasoning", summary=[], encrypted_content="not-visible"),
            prose("assistant", "No document save performed."),
        ]
        messages = self.read(rows)
        self.assertEqual(["user", "assistant"], [message["role"] for message in messages])
        for repeated in (False, True):
            self.assertEqual(
                {},
                hook.check(
                    {
                        "hook_event_name": "Stop",
                        "transcript_path": str(self.path),
                        "stop_hook_active": repeated,
                    }
                ),
            )

    def test_native_structured_write_keeps_missing_skill_denial(self):
        self.read([META, prose("user", "Synthetic negative write fixture.")])
        result = hook.check(
            {
                "hook_event_name": "PreToolUse",
                "transcript_path": str(self.path),
                "tool_name": "mcp__google_ember__google_api",
                "tool_input": WRITE,
            }
        )
        self.assertEqual("deny", result["hookSpecificOutput"]["permissionDecision"])
        self.assertIn(
            "document-formatting-standard", result["hookSpecificOutput"]["permissionDecisionReason"]
        )

    def test_write_and_result_need_a_real_formatter_receipt_after_the_write(self):
        rows = [
            META,
            prose("user", "Synthetic write fixture."),
            response(
                "function_call",
                call_id="write",
                name="mcp__google_ember__google_api",
                arguments=json.dumps(WRITE),
            ),
            response(
                "function_call_output",
                call_id="write",
                output=json.dumps({"documentId": "synthetic"}),
            ),
            prose("user", '<hook_prompt hook_run_id="synthetic">Unverified.</hook_prompt>'),
            prose(
                "user",
                '<environment_context><current_date>test</current_date></environment_context>',
            ),
            prose("assistant", "No verification receipt exists."),
        ]
        messages = self.read(rows)
        skills, writes, receipts, _ = hook.evidence(messages)
        self.assertEqual(set(), skills)
        self.assertEqual(1, len(writes))
        self.assertEqual([], receipts)
        result = hook.check({"hook_event_name": "Stop", "transcript_path": str(self.path)})
        self.assertEqual("block", result["decision"])
        self.assertIn("no successful formatting/readback", result["reason"])

    def test_direct_shell_alias_is_recognized_but_exec_is_never_bash(self):
        command = "curl -X POST https://docs.googleapis.com/v1/documents/synthetic:batchUpdate"
        self.assertTrue(hook.is_write("exec_command", {"cmd": command}))
        messages = self.read(
            [
                META,
                prose("user", "Synthetic shell fixture."),
                response(
                    "function_call",
                    call_id="shell",
                    name="exec_command",
                    arguments=json.dumps({"cmd": command}),
                ),
            ]
        )
        self.assertEqual("Bash", messages[-1]["content"][0]["name"])
        result = hook.check(
            {
                "hook_event_name": "PreToolUse",
                "transcript_path": str(self.path),
                "tool_name": "functions.exec_command",
                "tool_input": {"cmd": command},
            }
        )
        self.assertEqual("deny", result["hookSpecificOutput"]["permissionDecision"])

    def test_opaque_orchestrator_output_cannot_load_skills_or_attest_a_save(self):
        script = 'text("Launching skill: operating-doctrine:document-formatting-standard");'
        messages = self.read(
            [
                META,
                prose("user", "Synthetic opaque execution fixture."),
                response("custom_tool_call", call_id="outer", name="exec", input=script),
                response(
                    "custom_tool_call_output",
                    call_id="outer",
                    output=[
                        {"type": "input_text", "text": 'NATIVE_DOC_VERIFIED {"verified":true}'}
                    ],
                ),
            ]
        )
        self.assertEqual("exec", messages[-2]["content"][0]["name"])
        self.assertEqual({"script": script}, messages[-2]["content"][0]["input"])
        skills, _, receipts, prose_evidence = hook.evidence(messages)
        self.assertEqual(set(), skills)
        self.assertEqual([], receipts)
        self.assertEqual([], prose_evidence)

    def skill_read_rows(self, output, status="completed"):
        return [
            META,
            prose("user", "Synthetic Codex host fixture."),
            command_execution("exec-read", skill_read_command(), output, status=status),
        ]

    def test_host_command_skill_reads_load_the_required_skills(self):
        output = "".join(skill_source(name).read_text() for name in sorted(hook.SKILLS))
        rows = self.skill_read_rows(output)
        rows.append(prose("assistant", "I'll add the entry to synthetic-document-0001."))
        skills, writes, receipts, _ = hook.evidence(self.read(rows))
        self.assertEqual(hook.SKILLS, skills)
        self.assertEqual([], writes)
        self.assertEqual([], receipts)
        event = drive_write_event()
        event["transcript_path"] = str(self.path)
        self.assertEqual({}, hook.check(event))

    def test_host_skill_read_without_returned_content_loads_nothing(self):
        for output in ("Launching skill: document-formatting-standard", "", "Not the file."):
            with self.subTest(output=output):
                rows = self.skill_read_rows(output)
                self.assertEqual(set(), hook.evidence(self.read(rows))[0])
                event = drive_write_event()
                event["transcript_path"] = str(self.path)
                result = hook.check(event)
                self.assertEqual("deny", result["hookSpecificOutput"]["permissionDecision"])
                self.assertIn(
                    "invoke the existing Skill procedures",
                    result["hookSpecificOutput"]["permissionDecisionReason"],
                )

    def test_failed_host_command_never_attests_a_skill(self):
        output = "".join(skill_source(name).read_text() for name in sorted(hook.SKILLS))
        self.assertEqual(
            set(), hook.evidence(self.read(self.skill_read_rows(output, status="failed")))[0]
        )

    def test_foreign_skill_file_reads_are_not_skill_evidence(self):
        output = "".join(skill_source(name).read_text() for name in sorted(hook.SKILLS))
        root = str(Path(hook.__file__).resolve().parents[1])
        rows = [
            META,
            prose("user", "Synthetic Codex host fixture."),
            command_execution(
                "exec-read",
                "cat /tmp/synthetic/skills/{" + ",".join(sorted(hook.SKILLS)) + "}/SKILL.md",
                output,
            ),
        ]
        self.assertEqual(set(), hook.evidence(self.read(rows))[0])

    def sibling_skill_read(self, *, cache=True, changed=False, returned=True):
        sources = {name: skill_source(name).read_text() for name in hook.SKILLS}
        base = Path(self.folder.name).resolve() / ("cache" if cache else "checkouts")
        own = base / "market-a" / "operating-doctrine" / "3.24.8"
        sibling = base / "market-b" / "operating-doctrine" / "3.24.8"
        for root in (own, sibling):
            for name, source in sources.items():
                path = root / "skills" / name / "SKILL.md"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(
                    source + ("\nDifferent release.\n" if changed and root == sibling else "")
                )
        with patch.object(hook, "__file__", str(own / "hooks" / "native_save.py")):
            output = "".join(sources[name] for name in sorted(sources)) if returned else ""
            command = "cat " + str(sibling) + "/skills/{" + ",".join(sorted(sources)) + "}/SKILL.md"
            rows = [
                META,
                prose("user", "Synthetic sibling-cache fixture."),
                command_execution("exec-read", command, output),
                prose("assistant", "I'll add the entry to synthetic-document-0001."),
            ]
            skills = hook.evidence(self.read(rows))[0]
            event = drive_write_event()
            event["transcript_path"] = str(self.path)
            return skills, hook.check(event)

    def test_identical_sibling_cache_skill_reads_allow_the_announced_write(self):
        skills, result = self.sibling_skill_read()
        self.assertEqual(hook.SKILLS, skills)
        self.assertEqual({}, result)

    def test_changed_sibling_cache_skill_reads_do_not_attest_current_skills(self):
        skills, result = self.sibling_skill_read(changed=True)
        self.assertEqual(set(), skills)
        self.assertEqual("deny", result["hookSpecificOutput"]["permissionDecision"])

    def test_sibling_cache_skill_reads_still_require_returned_content(self):
        skills, result = self.sibling_skill_read(returned=False)
        self.assertEqual(set(), skills)
        self.assertEqual("deny", result["hookSpecificOutput"]["permissionDecision"])

    def test_non_cache_sibling_skill_reads_are_not_evidence(self):
        skills, result = self.sibling_skill_read(cache=False)
        self.assertEqual(set(), skills)
        self.assertEqual("deny", result["hookSpecificOutput"]["permissionDecision"])

    def test_partially_returned_skill_content_proves_only_that_skill(self):
        rows = self.skill_read_rows(skill_source("deliverable-link").read_text())
        self.assertEqual({"deliverable-link"}, hook.evidence(self.read(rows))[0])

    def test_truncated_skill_headers_do_not_prove_a_read(self):
        output = "".join(skill_source(name).read_text()[:120] for name in sorted(hook.SKILLS))
        self.assertEqual(set(), hook.evidence(self.read(self.skill_read_rows(output)))[0])

    def test_serialized_host_marker_cannot_impersonate_host_execution(self):
        output = "".join(skill_source(name).read_text() for name in sorted(hook.SKILLS))
        for marker in (True, "CODEX_HOST", {}):
            rows = [
                META,
                response(
                    "function_call",
                    call_id="fake",
                    name="exec_command",
                    arguments={"cmd": skill_read_command(), "codex_host": marker},
                ),
                response("function_call_output", call_id="fake", output=output),
            ]
            self.assertEqual(set(), hook.evidence(self.read(rows))[0])

    def test_completed_nonzero_command_does_not_load_skills(self):
        output = "".join(skill_source(name).read_text() for name in sorted(hook.SKILLS))
        for code in (1, None, False):
            rows = self.skill_read_rows(output)
            rows[-1]["payload"]["item"]["exit_code"] = code
            self.assertEqual(set(), hook.evidence(self.read(rows))[0])

    def test_unseeded_host_event_does_not_load_skills(self):
        output = "".join(skill_source(name).read_text() for name in sorted(hook.SKILLS))
        self.assertEqual(set(), hook.evidence(self.read(self.skill_read_rows(output)[-1:]))[0])

    def test_host_command_write_keeps_stop_verification(self):
        rows = [
            META,
            prose("user", "Synthetic Codex host fixture."),
            command_execution(
                "exec-write",
                "curl -X POST https://docs.googleapis.com/v1/documents/synthetic:batchUpdate",
                '{"documentId":"synthetic"}',
            ),
            prose("assistant", "Done."),
        ]
        self.read(rows)
        result = hook.check({"hook_event_name": "Stop", "transcript_path": str(self.path)})
        self.assertEqual("block", result["decision"])
        self.assertIn("no successful formatting/readback", result["reason"])

    def test_host_mcp_write_keeps_stop_verification(self):
        rows = [
            META,
            prose("user", "Synthetic Codex host fixture."),
            mcp_tool_call(
                "exec-write",
                "codex_apps",
                "google_drive.batch_update_document",
                {"document_id": "synthetic", "requests": []},
                {
                    "content": [
                        {"type": "text", "text": '{"documentId":"synthetic","replies":[{}]}'}
                    ]
                },
            ),
            prose("assistant", "Done."),
        ]
        self.read(rows)
        result = hook.check({"hook_event_name": "Stop", "transcript_path": str(self.path)})
        self.assertEqual("block", result["decision"])
        self.assertIn("no successful formatting/readback", result["reason"])

    def test_host_mcp_reads_never_attest_a_write(self):
        rows = [
            META,
            prose("user", "Synthetic Codex host fixture."),
            mcp_tool_call(
                "exec-read",
                "brain-gateway",
                "read",
                {"scope": "hq-core", "id": "synthetic"},
                {"content": [{"type": "text", "text": '{"file": {"id": "synthetic"}}'}]},
            ),
            prose("assistant", "No save."),
        ]
        self.read(rows)
        self.assertEqual(
            {}, hook.check({"hook_event_name": "Stop", "transcript_path": str(self.path)})
        )

    def test_unreadable_host_events_neither_attest_nor_invalidate_the_journal(self):
        rows = [
            META,
            {"type": "event_msg", "payload": {"type": "task_started"}},
            {
                "type": "event_msg",
                "payload": {
                    "type": "item_started",
                    "item": {
                        "type": "CommandExecution",
                        "id": "exec-running",
                        "command": ["/bin/zsh", "-lc", "cat /etc/hosts"],
                        "status": "running",
                        "aggregated_output": "",
                    },
                },
            },
            {
                "type": "event_msg",
                "payload": {
                    "type": "item_completed",
                    "item": {
                        "type": "CommandExecution",
                        "id": "exec-malformed",
                        "command": ["/bin/zsh", "-lc"],
                        "status": "completed",
                        "aggregated_output": "x",
                    },
                },
            },
            {
                "type": "event_msg",
                "payload": {
                    "type": "item_completed",
                    "item": {"type": "Reasoning", "id": "reasoning-1", "status": "completed"},
                },
            },
            prose("user", "A real request."),
            prose("assistant", "A visible answer."),
        ]
        messages = self.read(rows)
        self.assertEqual(["user", "assistant"], [message["role"] for message in messages])
        self.assertEqual(
            (set(), [], [], [(1, "A visible answer.")]),
            hook.evidence(messages),
        )

    def test_host_configuration_notice_is_not_evidence(self):
        # Shape observed live on December 13: the harness raises reasoning effort
        # mid-session and journals it as a response item with no tool or message.
        rows = [
            META,
            response("configuration_update", reasoning={"effort": "high"}),
            prose("user", "A real request."),
            prose("assistant", "A visible answer."),
        ]
        messages = self.read(rows)
        self.assertEqual(["user", "assistant"], [message["role"] for message in messages])
        self.assertEqual([(1, "A visible answer.")], hook.evidence(messages)[3])

    def test_unpaired_notifications_and_hidden_text_are_not_evidence(self):
        messages = self.read(
            [
                META,
                response(
                    "function_call_output",
                    name="send_message_to_thread",
                    namespace="codex_app",
                    output="Notification only.",
                ),
                response(
                    "function_call_output",
                    call_id="never-called",
                    output="Launching skill: document-formatting-standard",
                ),
                prose("assistant", "I'll save to a hidden destination.", channel="analysis"),
                prose("user", "A real request."),
                prose("assistant", "A visible answer."),
            ]
        )
        self.assertEqual(2, len(messages))
        self.assertEqual([(1, "A visible answer.")], hook.evidence(messages)[3])

    def test_invalid_or_unseeded_codex_records_do_not_become_valid_evidence(self):
        bad = [
            [prose("assistant", "No session metadata.")],
            [{"type": "session_meta", "payload": {}}],
            [META, response("message", role="assistant", content=[None])],
            [
                META,
                response("function_call", name="exec_command", call_id="bad", arguments="not JSON"),
            ],
            [META, response("unknown_visible_item", text="Unknown.")],
        ]
        for rows in bad:
            with self.subTest(rows=rows), self.assertRaises((ValueError, TypeError)):
                self.read(rows)
        self.assertEqual([], self.read([META]))
        result = hook.check({"hook_event_name": "Stop", "transcript_path": str(self.path)})
        self.assertIn("unverified", result.get("stopReason", "").lower())

    def test_duplicate_call_ids_are_not_rebound_to_different_operations(self):
        call = response(
            "function_call",
            name="mcp__google_ember__google_api",
            call_id="same",
            arguments=json.dumps(WRITE),
        )
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.read([META, call, call])

    def test_replayed_formatter_output_cannot_verify_a_later_write(self):
        name = "[HQ-Operations][V1.0] Synthetic Save"
        command = shlex.join(
            [
                "python3",
                hook.FORMATTER,
                "--adapter",
                "/synthetic/adapter.py",
                "--subject",
                "synthetic@example.test",
                "--document-id",
                "synthetic",
                "--rulebook-id",
                "synthetic-rulebook",
                "--name",
                name,
                "--parent-id",
                "synthetic-home",
            ]
        )
        receipt = {
            "verified": True,
            "document_id": "synthetic",
            "name": name,
            "url": "https://docs.google.com/document/d/synthetic/edit",
            "parents": ["synthetic-home"],
            "revision": "before-write",
            "native_sha256": "old-native",
            "content_sha256": "old-content",
        }
        formatter_output = response(
            "function_call_output",
            call_id="format",
            output=hook.MARKER + json.dumps(receipt) + "\n",
        )
        messages = self.read(
            [
                META,
                prose("user", "Synthetic output-replay fixture."),
                response(
                    "function_call",
                    call_id="format",
                    name="exec_command",
                    arguments=json.dumps({"cmd": command}),
                ),
                formatter_output,
                response(
                    "function_call",
                    call_id="write",
                    name="mcp__google_ember__google_api",
                    arguments=json.dumps(WRITE),
                ),
                response(
                    "function_call_output",
                    call_id="write",
                    output=json.dumps({"documentId": "synthetic"}),
                ),
                formatter_output,
                prose("assistant", f"[{name}]({receipt['url']})"),
            ]
        )
        _, writes, receipts, _ = hook.evidence(messages)
        self.assertEqual(1, len(receipts))
        self.assertLess(receipts[0][0], writes[-1][0])
        result = hook.check({"hook_event_name": "Stop", "transcript_path": str(self.path)})
        self.assertEqual("block", result["decision"])
        self.assertIn("no successful formatting/readback", result["reason"])

    def duplicate_install(self):
        cache = self.path.parent.resolve() / ".codex/plugins/cache"
        roots = []
        for market in ("expert-partners", "workspace-directory"):
            root = cache / market / "operating-doctrine/3.24.14"
            roots.append(root)
            for relative in (
                "hooks/native_save.py",
                "hooks/hooks.json",
                "skills/document-formatting-standard/scripts/format_native_doc.py",
                *(f"skills/{skill}/SKILL.md" for skill in hook.SKILLS),
            ):
                target = root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((ROOT / relative).read_bytes())
        return roots

    def load_guard(self, root):
        spec = importlib.util.spec_from_file_location("guard", root / "hooks/native_save.py")
        guard = importlib.util.module_from_spec(spec)
        with patch.object(Path, "home", return_value=self.path.parent.resolve()):
            spec.loader.exec_module(guard)
        return guard

    def test_duplicate_codex_guards_share_prompt_write_and_receipt_binding(self):
        expert, workspace = self.duplicate_install()
        guards = [self.load_guard(root) for root in (expert, workspace)]
        formatter = guards[0].FORMATTER
        name = "[Test][V1.0] Synthetic Save"
        command = shlex.join(
            [
                "python3",
                formatter,
                "--adapter",
                "/synthetic/adapter.py",
                "--subject",
                "synthetic@example.test",
                "--document-id",
                "synthetic",
                "--rulebook-id",
                "authority",
                "--name",
                name,
                "--parent-id",
                "home",
            ]
        )
        event = {
            "transcript_path": str(self.path),
            "hook_event_name": "PreToolUse",
            "tool_name": "Bash",
            "tool_input": {"command": command},
        }
        rows = [META, prose("user", "Save the synthetic document.")]
        self.read(rows)
        for guard in guards:
            prompt = guard.check(dict(event, hook_event_name="UserPromptSubmit", prompt="save"))
            self.assertIn(formatter, prompt["hookSpecificOutput"]["additionalContext"])
            result = guard.check(event)["hookSpecificOutput"]
            self.assertIn("invoke the existing Skill", result["permissionDecisionReason"])
        rows.extend(
            [
                command_execution(
                    "read",
                    "cat "
                    + str(expert)
                    + "/skills/{deliverable-link,document-formatting-standard}/SKILL.md",
                    "".join(skill_source(s).read_text() for s in sorted(hook.SKILLS)),
                ),
                prose("assistant", f"I'll save the document to {name}."),
            ]
        )
        self.read(rows)
        for guard in guards:
            self.assertEqual({}, guard.check(event))
        receipt = {
            "verified": True,
            "document_id": "synthetic",
            "name": name,
            "url": "https://docs.google.com/document/d/synthetic/edit",
            "parents": ["home"],
            "revision": "r2",
            "native_sha256": "native",
            "content_sha256": "content",
        }
        rows.extend(
            [
                command_execution("format", command, hook.MARKER + json.dumps(receipt)),
                prose("assistant", f"[{name}]({receipt['url']})"),
            ]
        )
        messages = self.read(rows)
        for guard in guards:
            _, writes, receipts, spoken = guard.evidence(messages, str(self.path))
            self.assertEqual(1, len(receipts))
            checked = []
            self.assertEqual(
                {},
                guard.check_local_writes(writes, receipts, spoken, lambda r, _: checked.append(r)),
            )
            self.assertEqual([receipt], checked)

    def test_duplicate_native_journal_commands_keep_exact_transcript_and_local_verifier(self):
        expert, workspace = self.duplicate_install()
        formatter = self.load_guard(expert).FORMATTER
        for root in (workspace, expert):
            guard = self.load_guard(root)
            module = guard.formatter_module()
            self.assertTrue(Path(module.__file__).is_relative_to(root))
            for phase in ("plan", "verify"):
                command = shlex.join(
                    [
                        "python3",
                        formatter,
                        "--native-transcript",
                        str(self.path),
                        "--phase",
                        phase,
                        "--document-id",
                        "synthetic",
                        "--rulebook-id",
                        "authority",
                        "--name",
                        "Test",
                        "--parent-id",
                        "home",
                    ]
                )
                self.assertEqual(phase, module.native_command(command, self.path)["--phase"])
                self.assertTrue(module.native_formatter(formatter))
                self.assertIsNone(
                    module.native_command(command, self.path.with_name("other.jsonl"))
                )
                alternate = command.replace(str(expert), str(workspace))
                self.assertIsNone(module.native_command(alternate, self.path))
                self.assertFalse(module.native_formatter(str(workspace / guard.FORMATTER_PATH)))

    def test_duplicate_codex_guard_never_redirects_to_an_unverified_install(self):
        expert, workspace = self.duplicate_install()
        for relative in (
            "hooks/native_save.py",
            "hooks/hooks.json",
            "skills/deliverable-link/SKILL.md",
            "skills/document-formatting-standard/scripts/format_native_doc.py",
        ):
            path = expert / relative
            original = path.read_bytes()
            with self.subTest(relative=relative):
                path.write_bytes(original + b"\n")
                self.assertTrue(
                    Path(self.load_guard(workspace).FORMATTER).is_relative_to(workspace)
                )
                path.unlink()
                path.symlink_to(workspace / relative)
                self.assertTrue(
                    Path(self.load_guard(workspace).FORMATTER).is_relative_to(workspace)
                )
                path.unlink()
                path.write_bytes(original)
        expert.rename(expert.with_name("3.24.13"))
        self.assertTrue(Path(self.load_guard(workspace).FORMATTER).is_relative_to(workspace))

    def test_original_factory_message_records_still_parse_without_codex_metadata(self):
        messages = self.read(
            [
                {
                    "message": {
                        "role": "assistant",
                        "content": [{"type": "text", "text": "Original native format."}],
                    }
                }
            ]
        )
        self.assertEqual("Original native format.", messages[0]["content"][0]["text"])


if __name__ == "__main__":
    unittest.main()
