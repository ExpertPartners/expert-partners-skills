"""Job-bound identity comparison with synthetic data only."""

import hashlib
import hmac
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import test_browser_jobs as base

b, decode, Refusal = base.b, base.decode, base.Refusal


class IdentityVerifyTests(unittest.TestCase):
    salt = "12" * 32
    expected = "fixture@example.invalid"

    def route(self, root):
        return base.JobTests().sealed_route(root)

    def field(self, value=None, kind="email"):
        digest = hmac.new(
            bytes.fromhex(self.salt), (value or self.expected).encode(), hashlib.sha256
        ).hexdigest()
        return {"kind": kind, "digest": digest}

    def probe(self, candidates=None, **extra):
        return {
            "pinned": True,
            "top": True,
            "controls": 1,
            "signedOut": False,
            "overflow": False,
            "candidates": candidates if candidates is not None else [self.field()],
            **extra,
        }

    def call(self, route, job, **extra):
        return route.call(
            "browser_identity_verify",
            {
                "job_id": job["job_id"],
                "surface": "alexa_web",
                "expected": self.expected,
                **extra,
            },
        )

    def test_node_discovery_fixtures(self):
        checked = subprocess.run(
            ["node", "--test", str(Path(__file__).with_name("identity_probe.test.cjs"))],
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)

    def test_match_mismatch_ambiguity_signed_out_and_no_echo(self):
        cases = [
            (self.probe(), "match", "email_field"),
            (self.probe([self.field("other@example.invalid")]), "mismatch", "email_field"),
            (
                self.probe([self.field(), self.field("other@example.invalid")]),
                "unavailable",
                "identity_field_ambiguous",
            ),
            (self.probe([]), "unavailable", "identity_field_not_found"),
            (self.probe(signedOut=True), "unavailable", "identity_signed_out"),
            (self.probe(overflow=True), "unavailable", "identity_discovery_limit"),
            ({"pinned": False}, "unavailable", "origin_not_pinned"),
            ({"pinned": True, "top": False}, "unavailable", "identity_frame_not_top"),
            ({"raw": self.expected}, "unavailable", "identity_probe_failed"),
            (Refusal(self.expected), "unavailable", "identity_probe_failed"),
        ]
        for outcome, identity, code in cases:
            with self.subTest(code=code, identity=identity), tempfile.TemporaryDirectory() as root:
                route, job, sent = self.route(root)
                with (
                    patch.object(b.secrets, "token_hex", return_value=self.salt),
                    patch.object(
                        b,
                        "code",
                        side_effect=outcome if isinstance(outcome, Exception) else None,
                        return_value=outcome,
                    ) as execute,
                ):
                    reply = self.call(route, job)
                self.assertEqual(decode(reply), {"identity": identity, "code": code})
                self.assertEqual(reply["isError"], identity == "unavailable")
                self.assertEqual(job["status"], "ready")
                receipt = (Path(root) / (job["job_id"] + ".json")).read_text()
                for value in (self.expected, self.salt, self.field()["digest"]):
                    self.assertNotIn(value, json.dumps(reply) + receipt + repr(sent))
                self.assertNotIn(self.expected, execute.call_args.args[1])
                self.assertEqual(sent, [])

    def test_display_name_and_normalized_email(self):
        for expected, value, kind in [
            (" Ｆixture   Person ", "fixture person", "display_name"),
            (" FIXTURE@example.invalid ", self.expected, "email"),
        ]:
            with tempfile.TemporaryDirectory() as root:
                route, job, _ = self.route(root)
                with (
                    patch.object(b.secrets, "token_hex", return_value=self.salt),
                    patch.object(b, "code", return_value=self.probe([self.field(value, kind)])),
                ):
                    reply = self.call(route, job, expected=expected)
                self.assertEqual(decode(reply), {"identity": "match", "code": kind + "_field"})

    def test_invalid_args_and_non_live_jobs_never_probe(self):
        with tempfile.TemporaryDirectory() as root:
            route, job, _ = self.route(root)
            for extra in [
                {"selector": "#account"},
                {"code": "arbitrary"},
                {"surface": "evil"},
                {"expected": "ab"},
                {"expected": "abc\n"},
                {"expected": []},
                {"expected": "x" * 255},
                {"expected": " \u00a8 "},
            ]:
                with patch.object(route, "prime") as prime, patch.object(b, "code") as execute:
                    self.assertEqual(
                        decode(self.call(route, job, **extra))["code"], "identity_arguments_invalid"
                    )
                prime.assert_not_called()
                execute.assert_not_called()
            for status in ("failed", "finished"):
                job["status"] = status
                with patch.object(route, "prime") as prime, patch.object(b, "code") as execute:
                    self.assertTrue(self.call(route, job)["isError"])
                prime.assert_not_called()
                execute.assert_not_called()
            job["status"] = "ready"
            job["sealed"] = True
            with patch.object(b, "code") as execute:
                self.assertEqual(decode(self.call(route, job))["code"], "sealed_job_finish_only")
            execute.assert_not_called()
            for foreign in ("d" * 32, "peer", None):
                with self.assertRaises(Refusal):
                    self.call(route, job, job_id=foreign)

    def test_profile_preflight_and_post_ownership_failure_discard_comparison(self):
        for stage in ("prime", "verify_connection"):
            with tempfile.TemporaryDirectory() as root:
                route, job, _ = self.route(root)
                with (
                    patch.object(route, stage, side_effect=Refusal(self.expected)),
                    patch.object(b, "code", return_value=self.probe()) as execute,
                ):
                    reply = self.call(route, job)
                self.assertEqual(decode(reply)["identity"], "unavailable")
                self.assertEqual(job["status"], "failed")
                if stage == "prime":
                    execute.assert_not_called()
                self.assertNotIn(
                    self.expected, (Path(root) / (job["job_id"] + ".json")).read_text()
                )

    def test_real_preflight_refuses_changed_browser_generation_before_probe(self):
        with tempfile.TemporaryDirectory() as root:
            route, job, _ = self.route(root)
            route.prime = b.Route.prime.__get__(route)
            job["generation"] = {"pid": 999, "started": "old"}
            with patch.object(b, "code") as execute:
                reply = self.call(route, job)
            self.assertEqual(
                decode(reply),
                {"identity": "unavailable", "code": "browser_preflight_failed"},
            )
            execute.assert_not_called()
            self.assertEqual(job["status"], "failed")

    def test_closed_schema_and_real_ownership_wrapper(self):
        import test_browser_lifecycle as lifecycle_tests

        for name in (
            "browser_identity_verify",
            "mcp__playwright-ember__browser_identity_verify",
            "tools.mcp.playwright_ember.browser_identity_verify",
        ):
            self.assertTrue(lifecycle_tests.hook.browser_operation(name, {}))
        with tempfile.TemporaryDirectory() as root:
            route, job, _ = self.route(root)
            schema = next(
                t for t in route.tools()["tools"] if t["name"] == "browser_identity_verify"
            )["inputSchema"]
            self.assertEqual(set(schema["required"]), {"job_id", "surface", "expected"})
            self.assertFalse(schema["additionalProperties"])
        body = b.IDENTITY_JS.replace(
            "__IDENTITY_INPUT__", json.dumps({"salt": self.salt, "surface": "alexa_web"})
        )
        fixture = """
const assert = require('node:assert/strict');
const page = {url:()=>url, isClosed:()=>false, evaluate:async()=>({pinned:false})};
let url = 'https://alexa.amazon.com/';
const run = async(page)=>{BODY};
(async()=>{
  process.__epBrowserJob={task:page,created:new Set([page])};
  assert.deepEqual(await run(page),{pinned:false});
  process.__epBrowserJob.created.clear();
  await assert.rejects(()=>run(page),/identity_target_not_owned_task/);
  process.__epBrowserJob={task:{},created:new Set([page])};
  await assert.rejects(()=>run(page),/identity_target_not_owned_task/);
  process.__epBrowserJob={task:page,created:new Set([page])};
  page.evaluate=async()=>{url='https://evil.invalid/';return {pinned:true};};
  await assert.rejects(()=>run(page),/identity_page_changed/);
})().catch(e=>{console.error(e);process.exitCode=1;});
"""
        checked = subprocess.run(
            ["node", "-e", fixture.replace("BODY", body)],
            capture_output=True,
            text=True,
            timeout=10,
        )
        self.assertEqual(checked.returncode, 0, checked.stderr)


if __name__ == "__main__":
    unittest.main()
