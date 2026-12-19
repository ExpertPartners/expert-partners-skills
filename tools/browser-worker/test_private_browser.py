"""Private browser launch must never inherit the company tool catalog."""

import json
from pathlib import Path
import runpy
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


if __name__ == "__main__":
    unittest.main()
