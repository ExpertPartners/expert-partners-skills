"""Private browser launch must never inherit the company tool catalog."""

import contextlib
import io
import json
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

SOURCE = (
    Path(__file__).resolve().parents[2]
    / "plugins/operating-doctrine/skills/browser-automation/scripts/codex-private-browser.py"
)
launch = runpy.run_path(str(SOURCE))


class PrivateBrowserTests(unittest.TestCase):
    def config(self, root, extra=""):
        p = root / ".codex" / "config.toml"
        p.parent.mkdir()
        p.write_text(
            '''model="unsupported-fixture"
[mcp_servers.company]
command = "unrelated"
[mcp_servers.playwright-ember]
command = "ssh"
args = ["-T", "ember", "/Users/ember/maintenance/chrome-signed-in-mcp.sh"]
'''
            + extra
        )

    def test_scoped_command(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            self.config(home)
            args = launch["command"](home, temp)
            self.assertEqual(args[-1], "-")
            self.assertIn("--ephemeral", args)
            self.assertEqual(args[args.index("skip_host_skill_discovery") - 1], "--enable")
            self.assertIn("skills.include_instructions=false", args)
            self.assertIn("log_dir=" + json.dumps(temp), args)
            self.assertIn("--ignore-user-config", args)
            self.assertIn("read-only", args)
            self.assertNotIn("unrelated", str(args))
            self.assertNotIn("unsupported-fixture", str(args))
            self.assertIn("env EP_PRIVATE_BROWSER=1 ", str(args))
            options = dict(arg.split("=", 1) for arg in args if "=" in arg)
            prefix = "mcp_servers.playwright-ember."
            allowed = json.loads(options[prefix + "enabled_tools"])
            self.assertIn("browser_job_finish", allowed)
            for tool in ("browser_run_code_unsafe", "browser_evaluate", "browser_file_upload"):
                self.assertNotIn(tool, allowed)
            for tool in allowed:
                self.assertEqual(
                    json.loads(options[prefix + "tools." + tool + ".approval_mode"]), "approve"
                )
            for flag in ("apps", "shell_tool", "hooks", "plugins", "memories"):
                self.assertEqual(args[args.index(flag) - 1], "--disable")

    def test_company_skill_home_is_outside_the_run(self):
        with tempfile.TemporaryDirectory() as user, tempfile.TemporaryDirectory() as cwd:
            home = Path(user)
            company = home / ".agents/skills/intake"
            company.mkdir(parents=True)
            (company / "SKILL.md").touch()
            env = launch["environment"](home, cwd)
            self.assertEqual(env["HOME"], cwd)
            self.assertFalse((Path(env["HOME"]) / ".agents").exists())
            self.assertEqual(env["CODEX_HOME"], str(home / ".codex"))
            self.assertFalse((Path(cwd) / ".codex").exists())

    def test_do_not_override_an_existing_restriction(self):
        for option in ("enabled=false", 'disabled_tools=["browser_click"]'):
            with tempfile.TemporaryDirectory() as temp:
                home = Path(temp)
                self.config(home, option)
                with self.assertRaises(ValueError):
                    launch["command"](home, temp)

    def test_explicit_allison_profile_keeps_configured_macos_transport(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            self.config(home)
            path = home / ".codex/config.toml"
            path.write_text(
                path.read_text()
                + '''
[mcp_servers.playwright-allison]
command = "ssh"
args = ["-T", "ember", "/Users/ember/maintenance/chrome-allison-mcp.sh"]
'''
            )
            args = launch["command"](home, temp, "allison")
            options = dict(arg.split("=", 1) for arg in args if "=" in arg)
            ssh = json.loads(options["mcp_servers.playwright-allison.args"])
            self.assertEqual(ssh[-2], "ember")
            self.assertEqual(
                ssh[-1], "env EP_PRIVATE_BROWSER=1 /Users/ember/maintenance/chrome-allison-mcp.sh"
            )
            self.assertNotIn("mcp_servers.playwright-ember.command", options)
            for name in ("unknown", "allison; echo bad"):
                with self.assertRaises(ValueError):
                    launch["command"](home, temp, name)


class FailureStatusTests(unittest.TestCase):
    """Synthetic outcomes only. No browser, network or real child process runs."""

    REQUEST = b"synthetic private request marker-7f3a"
    CLOSURE_CLAIMS = ("closed", "finished", "clean", "success")

    def outcome(self, returncode=0, final=None, raises=None):
        calls = []

        def runner(cmd, **kwargs):
            calls.append((cmd, kwargs))
            if raises:
                raise raises
            if final is not None:
                (Path(kwargs["cwd"]) / launch["FINAL_MESSAGE"]).write_text(final)
            return subprocess.CompletedProcess(cmd, returncode)

        with tempfile.TemporaryDirectory() as cwd:
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = launch["run"](["codex", "exec", "-"], cwd, {}, self.REQUEST, runner)
        return code, err.getvalue(), calls

    def assert_safe_failure(self, message, calls, status):
        # Exactly one invocation: a failure is never replayed.
        self.assertEqual(len(calls), 1)
        self.assertIn("Private browser status: " + status + ".", message)
        self.assertIn("Browser cleanup was not confirmed.", message)
        self.assertIn("The run was not repeated.", message)
        self.assertNotIn("marker-7f3a", message)
        lowered = message.lower().replace("browser cleanup was not confirmed.", "")
        for claim in self.CLOSURE_CLAIMS:
            self.assertNotIn(claim, lowered)

    def test_success_keeps_delivery_and_adds_nothing(self):
        code, message, calls = self.outcome(final="synthetic result")
        self.assertEqual(code, 0)
        self.assertEqual(message, "")
        self.assertEqual(len(calls), 1)
        kwargs = calls[0][1]
        self.assertEqual(kwargs["stderr"], subprocess.DEVNULL)
        self.assertEqual(kwargs["input"], self.REQUEST)
        # stdout is inherited so the result reaches only the caller's terminal.
        self.assertNotIn("stdout", kwargs)
        self.assertNotIn("capture_output", kwargs)

    def test_lost_final_output_is_not_a_clean_finish(self):
        for final in (None, ""):
            code, message, calls = self.outcome(returncode=0, final=final)
            self.assertEqual(code, launch["LOST_FINAL_OUTPUT"])
            self.assert_safe_failure(message, calls, "lost_final_output")

    def test_transport_lost_after_browser_generation_change(self):
        # A restarted browser drops the route; the child exits without a result.
        code, message, calls = self.outcome(returncode=1)
        self.assertEqual(code, 1)
        self.assert_safe_failure(message, calls, "failed")

    def test_signal_from_logout_or_restart_is_interrupted(self):
        code, message, calls = self.outcome(returncode=-15)
        self.assertEqual(code, 143)
        self.assert_safe_failure(message, calls, "interrupted")

    def test_keyboard_interrupt_is_interrupted(self):
        code, message, calls = self.outcome(raises=KeyboardInterrupt())
        self.assertEqual(code, 130)
        self.assert_safe_failure(message, calls, "interrupted")

    def test_failure_status_never_echoes_result_text(self):
        code, message, calls = self.outcome(returncode=1, final="private result marker-7f3a")
        self.assertEqual(code, 1)
        self.assert_safe_failure(message, calls, "failed")

    def test_last_message_stays_inside_the_temporary_run(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp) / "home"
            home.mkdir()
            PrivateBrowserTests.config(None, home)
            cwd = Path(temp) / "run"
            args = launch["command"](home, cwd)
            target = Path(args[args.index("--output-last-message") + 1])
            self.assertEqual(target.parent, cwd)
            self.assertLess(args.index("--output-last-message"), len(args) - 1)
            self.assertEqual(args[-1], "-")


if __name__ == "__main__":
    unittest.main()
