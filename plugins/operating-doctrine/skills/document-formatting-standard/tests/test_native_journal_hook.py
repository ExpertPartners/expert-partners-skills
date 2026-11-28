"""Synthetic hook-boundary checks, not Cloud provider or native-runtime acceptance."""

import copy
import importlib.util
import json
from pathlib import Path
import shlex
import tempfile
import types
import unittest
from unittest.mock import Mock, patch


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


TESTS = Path(__file__).resolve().parent
old = load("save_hook_fixtures", TESTS / "test_native_save.py")
hook, fmt = old.hook, old.fmt


class NativeJournalHookTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "host.jsonl"
        self.save([])

    def save(self, rows):
        self.path.write_text("".join(json.dumps({"message": row}) + "\n" for row in rows))

    def command(self, phase="verify", transcript=None):
        return shlex.join(
            [
                "python3",
                hook.FORMATTER,
                "--native-transcript",
                str(transcript or self.path),
                "--phase",
                phase,
                "--document-id",
                "synthetic",
                "--rulebook-id",
                "authority",
                "--name",
                old.NAME,
                "--parent-id",
                "home",
            ]
        )

    def candidate(self):
        return {
            "verified": True,
            "transport": "native_journal",
            "host_bound": False,
            "native_transcript": str(self.path.resolve()),
            "document_id": "synthetic",
            "name": old.NAME,
            "url": old.URL,
            "parents": ["home"],
            "revision": "revision",
            "native_sha256": "native",
            "content_sha256": "content",
            "pdf_sha256": "pdf",
        }

    def rows(self, command=None, receipt=None):
        result = "exit 0\n" + hook.NATIVE_MARKER + json.dumps(receipt or self.candidate()) + "\n"
        return (
            old.cloud_skills()
            + [old.prose("I am saving this note in the existing HQ Operations document.")]
            + old.call(
                "mcp__Google_Docs__update_doc",
                {"documentId": "synthetic", "requests": []},
                '{"documentId":"synthetic"}',
                "write",
            )
            + old.call("Bash", {"command": command or self.command()}, result, "native-verify")
            + [old.prose(f"[{old.NAME}]({old.URL})")]
        )

    def check(self, kind="Stop", **extra):
        return hook.check({"hook_event_name": kind, "transcript_path": str(self.path), **extra})

    def test_cloud_skill_load_does_not_erase_an_earlier_announcement(self):
        announce = {
            "role": "assistant",
            "content": [
                {"type": "text", "text": "Saving this to HQ Operations as the Daily Receipt."}
            ],
        }
        skill_text = {
            "role": "user",
            "content": [
                {
                    "type": "text",
                    "text": "Base directory for this skill: /plugins/x/skills/y\n# Skill",
                }
            ],
        }
        prompt = {"role": "user", "content": [{"type": "text", "text": "Run the daily check."}]}
        _, _, _, prose = hook.evidence([prompt, announce, skill_text])
        self.assertEqual(len(prose), 1)
        self.assertTrue(hook.announcement(prose[0][1]))
        # A real new user request still starts a fresh turn.
        _, _, _, prose = hook.evidence([prompt, announce, prompt])
        self.assertEqual(prose, [])
        # Text that merely mentions the phrase mid-message is a real request.
        spoof = {
            "role": "user",
            "content": [{"type": "text", "text": "please see Base directory for this skill: x"}],
        }
        _, _, _, prose = hook.evidence([prompt, announce, spoof])
        self.assertEqual(prose, [])

    def test_only_exact_host_bound_readonly_command_skips_write_preflight(self):
        for phase in ("plan", "verify"):
            self.assertEqual(
                {},
                self.check(
                    "PreToolUse", tool_name="Bash", tool_input={"command": self.command(phase)}
                ),
            )
        for command in (
            self.command(transcript=self.path.with_name("other.jsonl")),
            self.command() + "; echo changed",
            self.command().replace("python3 ", "/tmp/python3 ", 1),
        ):
            with self.subTest(command=command):
                result = self.check("PreToolUse", tool_name="Bash", tool_input={"command": command})
                self.assertEqual("deny", result["hookSpecificOutput"]["permissionDecision"])

    def test_readonly_plan_does_not_relax_native_writer_guard(self):
        self.assertEqual(
            {},
            self.check(
                "PreToolUse", tool_name="Bash", tool_input={"command": self.command("plan")}
            ),
        )
        result = self.check(
            "PreToolUse",
            tool_name="mcp__Google_Docs__update_doc",
            tool_input={"documentId": "synthetic", "requests": []},
        )
        self.assertEqual("deny", result["hookSpecificOutput"]["permissionDecision"])

    def test_candidate_alone_does_not_establish_native_verification(self):
        self.save(self.rows())
        self.assertEqual("block", self.check()["decision"])

    def test_stop_recomputes_candidate_against_actual_host_journal(self):
        receipt = self.candidate()
        verify = Mock(return_value={**receipt, "host_bound": True})
        module = types.SimpleNamespace(native_command=fmt.native_command, native_verify=verify)
        self.save(self.rows())
        with patch.object(hook, "formatter_module", return_value=module):
            self.assertEqual({}, self.check())
        verify.assert_called_once_with(
            str(self.path),
            "synthetic",
            "authority",
            old.NAME,
            "home",
            expected_transcript=str(self.path),
        )
        verify.return_value = {**receipt, "host_bound": True, "revision": "changed"}
        with patch.object(hook, "formatter_module", return_value=module):
            self.assertEqual("block", self.check()["decision"])

    def test_fake_echo_wrong_transcript_and_plan_candidate_are_rejected(self):
        cases = [
            (
                "echo " + shlex.quote(hook.NATIVE_MARKER + json.dumps(self.candidate())),
                self.candidate(),
            ),
            (self.command(), {**self.candidate(), "native_transcript": "/other/host.jsonl"}),
            (self.command("plan"), self.candidate()),
        ]
        for command, receipt in cases:
            with self.subTest(command=command):
                self.save(self.rows(command, receipt))
                self.assertEqual("block", self.check()["decision"])

    def test_replayed_candidate_cannot_cover_a_later_write(self):
        rows = self.rows()
        replay = rows[-2]
        rows += old.call(
            "mcp__Google_Docs__update_doc",
            {"documentId": "synthetic", "requests": []},
            '{"documentId":"synthetic"}',
            "later-write",
        ) + [replay, old.prose(f"[{old.NAME}]({old.URL})")]
        self.save(rows)
        self.assertEqual("block", self.check()["decision"])

    def test_failed_canonical_call_cannot_be_promoted_by_replayed_success(self):
        rows = self.rows()
        replay = copy.deepcopy(rows[-2])
        rows[-2]["content"][0]["is_error"] = True
        rows[-2]["content"][0]["content"] = "actual native verification failed"
        rows += [replay, old.prose(f"[{old.NAME}]({old.URL})")]
        self.save(rows)
        _, _, receipts, _ = hook.evidence(hook.records(self.path), str(self.path))
        self.assertEqual([], receipts)
        self.assertEqual("block", self.check()["decision"])


if __name__ == "__main__":
    unittest.main()
