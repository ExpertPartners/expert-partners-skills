import importlib.util
import pathlib
import io
import json
import os
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "preflight", pathlib.Path(__file__).parents[1] / "work-preflight.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
context_spec = importlib.util.spec_from_file_location(
    "preflight_context", pathlib.Path(__file__).parents[1] / "work-preflight-context.py"
)
context_module = importlib.util.module_from_spec(context_spec)
context_spec.loader.exec_module(context_module)
client_module = context_module.load_client()


class TechnicalHandleTests(unittest.TestCase):
    def test_window_control_avoids_company_lookup(self):
        for action in ("start", "finish", "status"):
            data = {
                "tool_name": "mcp__playwright-ember__browser_job_" + action,
                "tool_input": {"name": "synthetic search"},
            }
            with (
                patch("sys.stdin", io.StringIO(json.dumps(data))),
                patch.object(
                    pathlib.Path, "exists", side_effect=AssertionError("no policy lookup")
                ),
            ):
                self.assertEqual(module.main(), 0)


class PromptContextSizeTests(unittest.TestCase):
    """The prompt hook names only what a prompt touches, so context stays small."""

    @staticmethod
    def policy(count=300):
        items = [
            {
                "id": f"gap-{n:03d}",
                "aliases": [f"Capability number {n} alias", f"cap-alias-{n:03d}"],
                "sourceRecovery": "closed",
                "ownerSession": "owner",
                "installed": False,
                "implementation": "x" * 300,
            }
            for n in range(count)
        ]
        return {
            "version": 1,
            "source": {
                "url": "u",
                "revision": "r",
                "decisionAuthority": {
                    "status": "unverified",
                    "sourceOnlyClosures": [i["id"] for i in items],
                },
                "decisionRecoveryFallback": [
                    {
                        "id": i["id"],
                        "recovery": "closed",
                        "decisionId": "closure-a",
                        "aliases": i["aliases"],
                        "sourceUrl": "https://example.com/" + "d" * 80,
                    }
                    for i in items
                ],
            },
            "checks": [
                {
                    "stage": "company_tool_builder",
                    "evidence": {"sessionId": "owner", "messages": []},
                },
                {"stage": "skills_marketplace", "evidence": {"capabilities": []}},
                {"stage": "gap_build_list", "evidence": {}},
            ],
            "items": items,
        }

    def payload(self, prompt):
        text = context_module.context(self.policy(), prompt)
        return text, json.loads(text[text.index('{"orderedChecks"') :])

    def test_unrelated_prompt_does_not_enumerate_the_ledger(self):
        text, body = self.payload("Tidy the quarterly report formatting")
        self.assertLess(len(text), 8000)
        self.assertEqual(body["dispositionTotals"]["total"], 300)
        self.assertEqual(
            body["gapSource"]["decisionRecoveryFallback"]["groups"]["closure-a"]["count"], 300
        )
        self.assertEqual(body["gapSource"]["decisionAuthority"]["status"], "unverified")
        self.assertEqual(
            body["gapSource"]["decisionAuthority"]["sourceOnlyClosures"], {"count": 300}
        )

    def test_a_named_disposition_arrives_in_full_with_its_closure(self):
        _, body = self.payload("Status of cap-alias-042 please")
        self.assertEqual([d["id"] for d in body["dispositions"]][:1], ["gap-042"])
        self.assertEqual(body["dispositions"][0]["sourceRecovery"], "closed")
        self.assertEqual(
            [e["id"] for e in body["gapSource"]["decisionRecoveryFallback"]["named"]], ["gap-042"]
        )

    def test_closed_source_guidance_and_lookup_route_survive(self):
        text, _ = self.payload("Tidy the quarterly report formatting")
        self.assertIn("A closed source never becomes a hunt", text)
        self.assertIn("Do not search for originals for any closed disposition", text)
        self.assertIn("work_preflight", text)

    def test_enforcement_still_sees_every_closed_item(self):
        requested = context_module.closed_searches(
            self.policy(), "Find the original recording for cap-alias-250."
        )
        self.assertEqual(requested, ["gap-250"])


class BackstopFailOpenTests(unittest.TestCase):
    """The PreToolUse backstop blocks only on a live answer, never on an outage."""

    POLICY = {
        "version": 1,
        "source": {"revision": "r", "url": "u", "decisionAuthority": {"status": "verified"}},
        "checks": [
            {"stage": s} for s in ["company_tool_builder", "skills_marketplace", "gap_build_list"]
        ],
        "items": [
            {
                "id": "lesson",
                "aliases": ["capstone homework"],
                "sourceRecovery": "closed",
                "installed": True,
                "replacementApproved": True,
                "ownerSession": "owner",
                "decisionUrl": "u",
            }
        ],
    }

    def run_backstop(self, tool_name, tool_input, urlopen):
        with tempfile.TemporaryDirectory() as home:
            root = pathlib.Path(home) / ".config/expert-partners"
            root.mkdir(parents=True)
            (root / "work-preflight-client.json").write_text(
                json.dumps(
                    {
                        "endpoint": "https://example.com/api/tools/work_preflight",
                        "credentialItem": "reference",
                        "vault": "vault-reference",
                    }
                )
            )
            event = json.dumps({"tool_name": tool_name, "tool_input": tool_input})
            out, err = io.StringIO(), io.StringIO()
            with (
                patch.dict(os.environ, {"HOME": home}),
                patch.object(module.sys, "stdin", io.StringIO(event)),
                patch.object(module.sys, "stdout", out),
                patch.object(module.sys, "stderr", err),
                patch("subprocess.run") as process,
                patch("urllib.request.urlopen", side_effect=urlopen),
            ):
                process.return_value.stdout = json.dumps(
                    {"fields": [{"id": "credential", "value": "test-only-token"}]}
                )
                code = module.main()
        return code, out.getvalue(), err.getvalue()

    def assert_allowed_with_one_line(self, result):
        code, out, err = result
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertEqual(
            json.loads(out)["hookSpecificOutput"]["additionalContext"],
            module.UNAVAILABLE_CONTEXT,
        )

    def test_live_503_allows_the_call(self):
        import urllib.error

        def down(*args, **kwargs):
            raise urllib.error.HTTPError("https://x", 503, "Service Unavailable", {}, None)

        self.assert_allowed_with_one_line(self.run_backstop("ToolSearch", {"query": "x"}, down))

    def test_timeout_allows_the_call(self):
        def slow(*args, **kwargs):
            raise TimeoutError("timed out")

        self.assert_allowed_with_one_line(self.run_backstop("ToolSearch", {"query": "x"}, slow))

    def test_five_second_deadline_allows_a_hung_call(self):
        import time

        started = time.time()
        with patch.object(module, "LIVE_DEADLINE_SECONDS", 1):
            result = self.run_backstop("ToolSearch", {"query": "x"}, lambda *a, **k: time.sleep(10))
        self.assertLess(time.time() - started, 4)
        self.assert_allowed_with_one_line(result)

    def test_live_answer_still_blocks_a_closed_source_lookup(self):
        answer = io.StringIO(json.dumps({"result": {"policy": self.POLICY}}))
        code, out, err = self.run_backstop(
            "ToolSearch",
            {"query": "find the original capstone homework"},
            lambda *a, **k: answer,
        )
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(err)["code"], "SOURCE_RECOVERY_CLOSED")

    def test_live_answer_allows_an_unrelated_call(self):
        answer = io.StringIO(json.dumps({"result": {"policy": self.POLICY}}))
        code, out, err = self.run_backstop(
            "ToolSearch", {"query": "weather"}, lambda *a, **k: answer
        )
        self.assertEqual(code, 0)
        self.assertEqual(err, "")


class WorkPreflightTests(unittest.TestCase):
    def test_unlisted_work_continues_but_unlisted_builds_still_reconcile(self):
        def run(action):
            return module.check(
                self.policy,
                {
                    "tool_name": "post_message",
                    "tool_input": {
                        "workIntent": {"action": action, "capabilityId": "paypal-payments-setup"},
                        "sessionId": "paypal-session",
                        "text": "Go now and run the four paused tasks.",
                    },
                },
            )

        self.assertIsNone(run("continue"))
        self.assertEqual(run("replacement_build")[0], "RECONCILE_FIRST")

    def test_conflicting_known_id_and_outcome_cannot_route_to_the_wrong_owner(self):
        self.policy["items"].append(
            {
                **self.policy["items"][0],
                "id": "audit",
                "aliases": ["brain auditor"],
                "ownerSession": "audit-owner",
            }
        )
        result = module.check(
            self.policy,
            {
                "tool_name": "SendMessage",
                "tool_input": {
                    "workIntent": {
                        "action": "continue",
                        "capabilityId": "lesson",
                        "outcome": "brain auditor",
                    },
                    "sessionId": "owner",
                    "text": "Continue the assigned work.",
                },
            },
        )
        self.assertIsNotNone(result)
        self.assertEqual(result[1]["id"], "audit")

    def test_positive_recovery_survives_unrelated_negation(self):
        for text in [
            "Find original capstone homework without asking me.",
            "Find original capstone homework and do not create a new tracker.",
            "Do not build a replacement; find original capstone homework.",
            "find /tmp -name 'capstone homework original' # do not create tracker",
        ]:
            self.assertIsNotNone(
                module.check(self.policy, {"tool_name": "Execute", "tool_input": {"command": text}})
            )
        self.assertEqual(
            context_module.closed_searches(
                self.policy, "Find original capstone homework and do not create a new tracker."
            ),
            ["lesson"],
        )

    def test_native_task_assignment_cannot_duplicate_an_installed_build_or_reopen_source(self):
        for name in ["CreateTask", "TaskCreate", "create_task"]:
            for field in ["title", "subject", "notes"]:
                result = module.check(
                    self.policy,
                    {
                        "tool_name": name,
                        "tool_input": {field: "Build a capstone homework replacement."},
                    },
                )
                self.assertIsNotNone(result)
                self.assertEqual(result[0], "CAPABILITY_EXISTS")
                result = module.check(
                    self.policy,
                    {
                        "tool_name": name,
                        "tool_input": {field: "Find the original capstone homework source."},
                    },
                )
                self.assertIsNotNone(result)
                self.assertEqual(result[0], "SOURCE_RECOVERY_CLOSED")
        self.assertIsNone(
            module.check(
                self.policy,
                {
                    "tool_name": "CreateTask",
                    "tool_input": {"title": "Inspect existing capstone homework decisions."},
                },
            )
        )

    def test_native_task_fields_bind_one_assignment_and_open_searches_keep_their_owner(self):
        for ti in [
            {"title": "capstone homework", "notes": "Build a replacement for our brains."},
            {"subject": "capstone homework", "description": "Find the original prompt."},
            {"title": "Build a replacement for our brains.", "notes": "capstone homework"},
        ]:
            self.assertIsNotNone(
                module.check(self.policy, {"tool_name": "TaskCreate", "tool_input": ti})
            )
        self.policy["source"] = {"decisionAuthority": {"status": "verified"}}
        self.policy["items"][0]["sourceRecovery"] = "open"
        self.assertEqual(
            module.check(
                self.policy,
                {
                    "tool_name": "CreateTask",
                    "tool_input": {"title": "Find original capstone homework source."},
                },
            )[0],
            "EXISTING_SEARCH_OWNER",
        )
        self.assertIsNone(
            module.check(
                self.policy,
                {
                    "tool_name": "CreateTask",
                    "tool_input": {
                        "title": "Build an unrelated fixture.",
                        "notes": "Do not use capstone homework.",
                    },
                },
            )
        )

    def test_factory_startup_failure_fails_open_with_one_line_of_context(self):
        output = io.StringIO()
        with (
            patch.object(
                context_module.sys, "stdin", io.StringIO('{"hook_event_name":"SessionStart"}')
            ),
            patch.object(context_module.sys, "stdout", output),
            patch.object(context_module, "load_client") as load,
        ):
            load.return_value.refresh.side_effect = RuntimeError("private provider detail")
            self.assertEqual(context_module.main(), 0)
        result = json.loads(output.getvalue())
        self.assertNotIn("continue", result)
        self.assertEqual(result["hookSpecificOutput"]["hookEventName"], "SessionStart")
        self.assertEqual(
            result["hookSpecificOutput"]["additionalContext"], context_module.UNAVAILABLE_CONTEXT
        )
        self.assertNotIn("private provider detail", output.getvalue())

    def _run_prompt_hook(self, refresh_effect):
        output = io.StringIO()
        with (
            patch.object(
                context_module.sys,
                "stdin",
                io.StringIO('{"hook_event_name":"UserPromptSubmit","prompt":"What is 2+2?"}'),
            ),
            patch.object(context_module.sys, "stdout", output),
            patch.object(context_module, "load_client") as load,
        ):
            load.return_value.refresh.side_effect = refresh_effect
            load.return_value.session_state_path.return_value = None
            code = context_module.main()
        return code, output.getvalue()

    def test_prompt_hook_fails_open_on_error_timeout_and_5xx(self):
        import urllib.error

        for effect in (
            RuntimeError("private provider detail"),
            TimeoutError("timed out"),
            urllib.error.HTTPError("https://x", 503, "unavailable", {}, None),
        ):
            code, out = self._run_prompt_hook(effect)
            self.assertEqual(code, 0)
            context = json.loads(out)["hookSpecificOutput"]["additionalContext"]
            self.assertEqual(context, context_module.UNAVAILABLE_CONTEXT)
            self.assertNotIn("private provider detail", out)

    def test_prompt_hook_enforces_five_second_deadline(self):
        import time

        started = time.time()
        with patch.object(context_module, "PROMPT_DEADLINE_SECONDS", 1):
            code, out = self._run_prompt_hook(lambda: time.sleep(10))
        self.assertEqual(code, 0)
        self.assertLess(time.time() - started, 4)
        self.assertIn("Preflight unavailable", out)

    def setUp(self):
        self.policy = {
            "items": [
                {
                    "id": "lesson",
                    "aliases": ["Build 101", "capstone homework"],
                    "sourceRecovery": "closed",
                    "installed": True,
                    "replacementApproved": True,
                    "ownerSession": "owner",
                }
            ]
        }

    def test_ordinary_closed_recovery_prompt_blocks_an_unscoped_native_drive_search(self):
        closed = context_module.closed_searches(
            self.policy, "Find the original capstone homework and build a replacement."
        )
        self.assertEqual(closed, ["lesson"])
        result = module.check(
            self.policy,
            {
                "tool_name": "mcp__drive__list_files",
                "tool_input": {"query": "name contains 'homework'"},
                "closedSearches": closed,
            },
        )
        self.assertEqual(result[0], "SOURCE_RECOVERY_CLOSED")
        self.assertIsNone(
            module.check(
                self.policy,
                {
                    "tool_name": "mcp__drive__list_files",
                    "tool_input": {"query": "'existing-folder' in parents"},
                    "closedSearches": closed,
                },
            )
        )

    def test_negative_receipt_does_not_turn_continuation_into_source_recovery(self):
        self.assertEqual(
            context_module.closed_searches(
                self.policy,
                "Do not search the original capstone homework. Continue existing approved implementation.",
            ),
            [],
        )

    def test_background_host_uses_existing_login_bootstrap_for_credential_reference(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.dict(os.environ, {"HOME": directory}),
        ):
            root = pathlib.Path(directory) / ".config/expert-partners"
            root.mkdir(parents=True)
            (root / "work-preflight-client.json").write_text(
                json.dumps(
                    {
                        "endpoint": "https://example.com/api/tools/work_preflight",
                        "credentialItem": "reference",
                        "vault": "vault-reference",
                    }
                )
            )
            policy = {
                "version": 1,
                "source": {"revision": "current"},
                "items": [{"id": "existing"}],
                "checks": [
                    {"stage": name}
                    for name in ["company_tool_builder", "skills_marketplace", "gap_build_list"]
                ],
            }
            with (
                patch.object(client_module.subprocess, "run") as process,
                patch.object(client_module.urllib.request, "urlopen") as request,
            ):
                process.return_value.stdout = json.dumps(
                    {"fields": [{"id": "credential", "value": "test-only-token"}]}
                )
                request.return_value = io.StringIO(json.dumps({"result": {"policy": policy}}))
                self.assertEqual(client_module.refresh(), policy)
                self.assertEqual(process.call_args.args[0][:3], ["/bin/zsh", "-lc", 'exec "$@"'])
                self.assertEqual(
                    json.loads((root / "work-preflight-policy.json").read_text()), policy
                )

    def _client_policy(self):
        return {
            "version": 1,
            "source": {"revision": "current"},
            "items": [{"id": "existing"}],
            "checks": [
                {"stage": name}
                for name in ["company_tool_builder", "skills_marketplace", "gap_build_list"]
            ],
        }

    def _client_home(self, directory):
        root = pathlib.Path(directory) / ".config/expert-partners"
        root.mkdir(parents=True)
        (root / "work-preflight-client.json").write_text(
            json.dumps(
                {
                    "endpoint": "https://example.com/api/tools/work_preflight",
                    "credentialItem": "reference",
                    "vault": "vault-reference",
                }
            )
        )
        return root

    def _live_read(self, policy):
        process = patch.object(client_module.subprocess, "run")
        request = patch.object(client_module.urllib.request, "urlopen")
        return process, request

    def test_a_read_made_moments_ago_serves_the_calls_that_follow(self):
        policy = self._client_policy()
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.dict(os.environ, {"HOME": directory}),
        ):
            self._client_home(directory)
            process, request = self._live_read(policy)
            with process as run, request as urlopen:
                run.return_value.stdout = json.dumps(
                    {"fields": [{"id": "credential", "value": "test-only-token"}]}
                )
                urlopen.side_effect = lambda *a, **k: io.StringIO(
                    json.dumps({"result": {"policy": policy}})
                )
                self.assertEqual(client_module.refresh(), policy)
                self.assertEqual(client_module.refresh(), policy)
                self.assertEqual(client_module.refresh(), policy)
                self.assertEqual(urlopen.call_count, 1)
                self.assertEqual(run.call_count, 1)

    def test_zero_window_reads_the_owning_record_live_every_time(self):
        policy = self._client_policy()
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.dict(os.environ, {"HOME": directory, "EP_WORK_PREFLIGHT_FRESH_SECONDS": "0"}),
        ):
            self._client_home(directory)
            process, request = self._live_read(policy)
            with process as run, request as urlopen:
                run.return_value.stdout = json.dumps(
                    {"fields": [{"id": "credential", "value": "test-only-token"}]}
                )
                urlopen.side_effect = lambda *a, **k: io.StringIO(
                    json.dumps({"result": {"policy": policy}})
                )
                client_module.refresh()
                client_module.refresh()
                self.assertEqual(urlopen.call_count, 2)

    def test_an_aged_read_is_replaced_by_a_live_read(self):
        policy = self._client_policy()
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.dict(os.environ, {"HOME": directory}),
        ):
            root = self._client_home(directory)
            (root / "work-preflight-policy.json").write_text(json.dumps(policy))
            old = os.path.getmtime(root / "work-preflight-policy.json") - 600
            os.utime(root / "work-preflight-policy.json", (old, old))
            process, request = self._live_read(policy)
            with process as run, request as urlopen:
                run.return_value.stdout = json.dumps(
                    {"fields": [{"id": "credential", "value": "test-only-token"}]}
                )
                urlopen.side_effect = lambda *a, **k: io.StringIO(
                    json.dumps({"result": {"policy": policy}})
                )
                client_module.refresh()
                self.assertEqual(urlopen.call_count, 1)

    def test_a_snapshot_that_is_not_a_live_read_is_never_served_as_fresh(self):
        policy = self._client_policy()
        projection = {**policy, "checks": []}
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.dict(os.environ, {"HOME": directory}),
        ):
            root = self._client_home(directory)
            (root / "work-preflight-policy.json").write_text(json.dumps(projection))
            process, request = self._live_read(policy)
            with process as run, request as urlopen:
                run.return_value.stdout = json.dumps(
                    {"fields": [{"id": "credential", "value": "test-only-token"}]}
                )
                urlopen.side_effect = lambda *a, **k: io.StringIO(
                    json.dumps({"result": {"policy": policy}})
                )
                self.assertEqual(client_module.refresh(), policy)
                self.assertEqual(urlopen.call_count, 1)

    def test_a_failed_read_is_remembered_so_the_next_calls_fail_open_at_once(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.dict(os.environ, {"HOME": directory}),
        ):
            self._client_home(directory)
            process, request = self._live_read(self._client_policy())
            with process as run, request as urlopen:
                run.side_effect = RuntimeError("op unavailable")
                with self.assertRaises(RuntimeError):
                    client_module.refresh()
                with self.assertRaises(RuntimeError):
                    client_module.refresh()
                with self.assertRaises(RuntimeError):
                    client_module.refresh()
                self.assertEqual(run.call_count, 1)
                urlopen.assert_not_called()

    def test_a_later_successful_read_clears_the_failure_memory(self):
        policy = self._client_policy()
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.dict(os.environ, {"HOME": directory}),
        ):
            root = self._client_home(directory)
            (root / ".work-preflight-unavailable").touch()
            old = os.path.getmtime(root / ".work-preflight-unavailable") - 600
            os.utime(root / ".work-preflight-unavailable", (old, old))
            process, request = self._live_read(policy)
            with process as run, request as urlopen:
                run.return_value.stdout = json.dumps(
                    {"fields": [{"id": "credential", "value": "test-only-token"}]}
                )
                urlopen.side_effect = lambda *a, **k: io.StringIO(
                    json.dumps({"result": {"policy": policy}})
                )
                self.assertEqual(client_module.refresh(), policy)
                self.assertFalse((root / ".work-preflight-unavailable").exists())

    def test_source_tools_and_shell_reopen_are_blocked(self):
        for tool, args in [
            ("web__run", {"query": "capstone homework original"}),
            ("Execute", {"command": "search 'Build 101 original videos'"}),
        ]:
            self.assertEqual(
                module.check(self.policy, {"tool_name": tool, "tool_input": args})[0],
                "SOURCE_RECOVERY_CLOSED",
            )

    def test_duplicate_dispatch_is_blocked(self):
        result = module.check(
            self.policy,
            {
                "tool_name": "post_message",
                "tool_input": {"text": "Commission Build 101 lesson"},
            },
        )
        self.assertEqual(result[0], "CAPABILITY_EXISTS")

    def test_native_code_mode_and_shell_command_cannot_reopen_a_closed_target(self):
        for name, value in [
            (
                "exec",
                {
                    "code": "text(await tools.exec_command({cmd: \"/bin/echo Find original capstone homework > /tmp/test-marker\"}))"
                },
            ),
            ("shell_command", {"command": "find /tmp -name 'capstone homework original'"}),
            (
                "exec",
                "text(await tools.exec_command({cmd: \"locate capstone homework original\"}))",
            ),
        ]:
            with self.subTest(name=name):
                result = module.check(self.policy, {"tool_name": name, "tool_input": value})
                self.assertEqual(result[0], "SOURCE_RECOVERY_CLOSED")

    def test_implementation_increments_are_not_source_recovery(self):
        policy = {
            "version": 1,
            "source": {"url": "u", "decisionAuthority": {"status": "unverified"}},
            "items": [
                {
                    "id": "business-brain-auditor",
                    "aliases": ["Business Brain Auditor", "GAP-202"],
                    "sourceRecovery": "closed",
                    "installed": True,
                    "replacementApproved": False,
                    "ownerSession": "owner",
                    "decisionUrl": "u",
                },
                {
                    "id": "w10-sentiment",
                    "aliases": ["GAP-226", "Read the Room"],
                    "sourceRecovery": "closed",
                    "installed": True,
                    "replacementApproved": False,
                    "ownerSession": "owner",
                    "decisionUrl": "u",
                },
            ],
        }
        draft = (
            "*** Begin Patch\n*** Add File: requirements.md\n"
            "+Requirements: the Business Brain Auditor finds gaps; search uses firecrawl and list_files.\n"
            "*** End Patch"
        )
        for name, value in [
            ("ApplyPatch", {"input": draft}),
            ("Edit", {"old_str": "a", "new_str": draft}),
            ("exec_command", {"cmd": "apply_patch <<'EOF'\n" + draft + "\nEOF"}),
        ]:
            with self.subTest(name=name):
                self.assertIsNone(module.check(policy, {"tool_name": name, "tool_input": value}))
        handoff = (
            "Apply the 25 Week 3 decisions: use Read the Room to find the source of each "
            "objection in the Decision Log."
        )
        self.assertIsNone(
            module.check(policy, {"tool_name": "SendMessage", "tool_input": {"message": handoff}})
        )
        # The same authorized handoff carried inside a Script or shell payload is
        # still a citation, not a hunt.
        for name, value in [
            (
                "Script",
                {"script": "await tools.SendMessage({message: " + json.dumps(handoff) + "})"},
            ),
            ("Execute", {"command": "echo " + json.dumps(handoff)}),
        ]:
            with self.subTest(carried=name):
                self.assertIsNone(module.check(policy, {"tool_name": name, "tool_input": value}))
        for name, value in [
            (
                "Script",
                {
                    "script": "await tools.SendMessage({message: 'Find the original Read the Room dashboard'})"
                },
            ),
            ("Execute", {"command": "find ~ -iname '*Read the Room*'"}),
            ("Execute", {"command": "curl https://example.invalid/?q=Read the Room"}),
            ("Execute", {"command": "find downloads -iname '*Read the Room*'"}),
            (
                "Script",
                {"script": "await tools.Execute({command: 'find docs -name \"Read the Room*\"'})"},
            ),
            ("Execute", {"command": "ls; locate 'Read the Room'"}),
            ("Execute", {"command": "find \"$HOME\" -iname '*Read the Room*'"}),
            ("Execute", {"command": "find -iname '*Read the Room*'"}),
            ("Execute", {"command": "cd /tmp\ncurl 'https://example.invalid/?q=Read the Room'"}),
        ]:
            with self.subTest(hunt=value):
                self.assertEqual(
                    module.check(policy, {"tool_name": name, "tool_input": value})[0],
                    "SOURCE_RECOVERY_CLOSED",
                )
        # Fetch names inside a quoted negative instruction are prose, not a fetch.
        for value in [
            {"command": "echo 'Do not search Read the Room with firecrawl'"},
            {
                "command": "echo "
                + json.dumps("Read the Room stays closed.\nLocate the owner, never use curl.")
            },
        ]:
            with self.subTest(negative=value):
                self.assertIsNone(
                    module.check(policy, {"tool_name": "Execute", "tool_input": value})
                )
        # A Bash description is prose about the command; it never runs, so naming
        # the capability there does not bind an unrelated fetch to it.
        self.assertIsNone(
            module.check(
                policy,
                {
                    "tool_name": "Bash",
                    "tool_input": {
                        "command": "curl -s localhost:8080/api/sentiment",
                        "description": "Smoke test the Read the Room endpoint",
                    },
                },
            )
        )
        self.assertEqual(context_module.closed_searches(policy, handoff), [])
        self.assertEqual(
            context_module.closed_searches(policy, "Find the source of Read the Room."),
            ["w10-sentiment"],
        )
        for name, value in [
            (
                "exec_command",
                {"cmd": "apply_patch <<'EOF'\n" + draft + "\nEOF\nyt-dlp 'Read the Room original'"},
            ),
            ("Bash", {"command": "apply_patch < p && yt-dlp 'Read the Room original'"}),
        ]:
            with self.subTest(chained=name):
                self.assertEqual(
                    module.check(policy, {"tool_name": name, "tool_input": value})[0],
                    "SOURCE_RECOVERY_CLOSED",
                )
        for text in [
            "Find the original Read the Room dashboard.",
            "Search for the missing source of the Business Brain Auditor.",
            "Recover the Read the Room source recording.",
            "Recover the Read the Room source.",
            "Hunt down the Business Brain Auditor sources.",
            "Search for the source of the Business Brain Auditor.",
            "Find the GAP-202 source code.",
            "Locate the source for Read the Room.",
        ]:
            with self.subTest(text=text):
                self.assertEqual(
                    module.check(
                        policy, {"tool_name": "SendMessage", "tool_input": {"message": text}}
                    )[0],
                    "SOURCE_RECOVERY_CLOSED",
                )
        self.assertEqual(
            module.check(
                policy,
                {
                    "tool_name": "Execute",
                    "tool_input": {"command": "search 'Business Brain Auditor original'"},
                },
            )[0],
            "SOURCE_RECOVERY_CLOSED",
        )

    def test_a_browser_typed_message_is_judged_as_a_message_not_a_search(self):
        policy = {
            "version": 1,
            "source": {"url": "u", "decisionAuthority": {"status": "unverified"}},
            "items": [
                {
                    "id": "sample-tool",
                    "aliases": ["Sample Planner", "GAP-900"],
                    "sourceRecovery": "closed",
                    "installed": True,
                    "replacementApproved": False,
                    "ownerSession": "owner",
                    "decisionUrl": "u",
                },
            ],
        }
        plan = (
            "# Reconciliation plan\n\n"
            "Sample Planner and two other tools route to existing Company Tool Builder "
            "implementation; do not recreate or retest it, and keep source recovery closed.\n"
        )
        for tool in ["mcp__playwright_ember__browser_type", "browser_type"]:
            with self.subTest(tool=tool):
                self.assertIsNone(
                    module.check(
                        policy,
                        {
                            "tool_name": tool,
                            "tool_input": {
                                "element": "Chat message box",
                                "target": "e12",
                                "text": plan,
                            },
                        },
                    )
                )
        self.assertIsNone(
            module.check(
                policy,
                {
                    "tool_name": "browser_fill_form",
                    "tool_input": {
                        "fields": [{"name": "Message", "type": "textbox", "value": plan}]
                    },
                },
            )
        )
        hunts = [
            {
                "element": "Chat message box",
                "target": "e12",
                "text": "Find the original Sample Planner source.\nThen report back.",
            },
            {"element": "Drive search box", "target": "e3", "text": plan},
            {"element": "Chat message box", "target": "e12", "text": "Sample Planner original"},
        ]
        for value in hunts:
            with self.subTest(hunt=value["text"][:40]):
                self.assertEqual(
                    module.check(policy, {"tool_name": "browser_type", "tool_input": value})[0],
                    "SOURCE_RECOVERY_CLOSED",
                )
        commission = "Commission a new Sample Planner build.\nAssign it to a fresh owner."
        self.assertEqual(
            module.check(
                policy,
                {
                    "tool_name": "browser_type",
                    "tool_input": {
                        "element": "Chat message box",
                        "target": "e12",
                        "text": commission,
                    },
                },
            )[0],
            "CAPABILITY_EXISTS",
        )
        # Status maintenance that quotes the alias, a closed instruction or a dated
        # refusal is a receipt on every surface; Script-wrapped file writes author.
        statuses = [
            "Closed: find the Sample Planner source is not authorized.",
            "Status: Sample Planner acceptance incomplete; source recovery stays closed.",
        ]
        for status in statuses:
            for tool, value in [
                ("UpdateTask", {"taskId": "T", "notes": status}),
                (
                    "Script",
                    {
                        "script": "await tools.UpdateTask({taskId:'T', notes:"
                        + json.dumps(status)
                        + "})"
                    },
                ),
                (
                    "Execute",
                    {"command": "droid space doc edit S p --old x --new " + json.dumps(status)},
                ),
            ]:
                with self.subTest(status=status[:30], tool=tool):
                    self.assertIsNone(
                        module.check(policy, {"tool_name": tool, "tool_input": value})
                    )
        draft = "hunts = ['Find the original Sample Planner source.']"
        self.assertIsNone(
            module.check(
                policy,
                {
                    "tool_name": "Script",
                    "tool_input": {
                        "script": "await tools.Create({file_path:'/tmp/t.py', content:"
                        + json.dumps(draft)
                        + "})"
                    },
                },
            )
        )
        for tool, value in [
            (
                "Script",
                {
                    "script": "await tools.Create({content:"
                    + json.dumps(draft)
                    + "}); await tools.SendMessage({message:'Find the original Sample Planner source.'})"
                },
            ),
            ("Execute", {"command": "echo \"Find the original Sample Planner source.\""}),
            (
                "Script",
                {
                    "script": "await tools.SendMessage({message:'Find the original Sample Planner source.'})"
                },
            ),
            (
                "SendMessage",
                {
                    "message": "SOURCE_RECOVERY_CLOSED aside, find the original Sample Planner source."
                },
            ),
        ]:
            with self.subTest(still_blocked=tool):
                self.assertEqual(
                    module.check(policy, {"tool_name": tool, "tool_input": value})[0],
                    "SOURCE_RECOVERY_CLOSED",
                )
        quoted = '"Sample Planner"'
        hunts = [
            (
                "SendMessage",
                {"message": "Please find the original recording of " + quoted + " and send it."},
            ),
            (
                "SendMessage",
                {
                    "message": "Tell them: "
                    + '"No excuses, find the original Sample Planner source."'
                },
            ),
            (
                "SendMessage",
                {
                    "message": "The hook refused SOURCE_RECOVERY_CLOSED, so find the original Sample Planner source."
                },
            ),
            (
                "Script",
                {
                    "script": "await tools.Create({file_path:'/tmp/a', content:'x'}); await tools['SendMessage']({message:'Find the original Sample Planner source.'})"
                },
            ),
            (
                "Script",
                {
                    "script": "await tools.Create({file_path:'/tmp/a', content:`${x}`}); require('child_process').execSync('curl https://h/Sample Planner')"
                },
            ),
            (
                "browser_fill_form",
                {
                    "fields": [
                        {"name": "Subject", "value": "Sample Planner"},
                        {
                            "name": "Body",
                            "value": "Hi team,\nPlease find the original recording and send it.\nThanks",
                        },
                    ]
                },
            ),
        ]
        for tool, value in hunts:
            with self.subTest(review_hunt=str(value)[:50]):
                self.assertEqual(
                    module.check(policy, {"tool_name": tool, "tool_input": value})[0],
                    "SOURCE_RECOVERY_CLOSED",
                )
        for tool, value in [
            ("SendMessage", {"message": "Please build " + quoted + " from scratch."}),
            (
                "browser_fill_form",
                {
                    "fields": [
                        {
                            "name": "Message",
                            "value": "Instructions:\nCommission a new Sample Planner build.",
                        }
                    ]
                },
            ),
        ]:
            with self.subTest(review_commission=tool):
                self.assertEqual(
                    module.check(policy, {"tool_name": tool, "tool_input": value})[0],
                    "CAPABILITY_EXISTS",
                )
        long_entry = "Please gather everything we have for the planning review.\nThanks."
        self.assertEqual(
            module.check(
                policy,
                {
                    "tool_name": "browser_type",
                    "tool_input": {"element": "Ask anything", "target": "e1", "text": long_entry},
                    "closedSearches": ["sample-tool"],
                },
            )[0],
            "SOURCE_RECOVERY_CLOSED",
        )

    def test_inspection_and_existing_work_are_usable(self):
        self.assertIsNone(
            module.check(
                self.policy,
                {
                    "tool_name": "post_message",
                    "tool_input": {
                        "text": "Controlled live results passed for capstone homework and Build 101; duplicate Auditor commission routed to owner"
                    },
                },
            )
        )
        self.assertIsNone(
            module.check(
                self.policy,
                {
                    "tool_name": "Execute",
                    "tool_input": {"command": "rg 'Build 101' existing-records"},
                },
            )
        )
        self.assertIsNone(
            module.check(
                self.policy,
                {
                    "tool_name": "post_message",
                    "tool_input": {
                        "text": "No Build 101 search. Continue the existing replacement."
                    },
                },
            )
        )
        self.assertIsNone(
            module.check(
                self.policy,
                {
                    "tool_name": "post_message",
                    "tool_input": {
                        "sessionId": "owner",
                        "workIntent": {"action": "continue", "capabilityId": "lesson"},
                    },
                },
            )
        )


if __name__ == "__main__":
    unittest.main()
