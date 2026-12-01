import json
import subprocess
import sys
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parents[1] / "standing_yes.py"


class StandingYes(unittest.TestCase):
    def test_prints_session_start_context_with_the_floor(self):
        out = subprocess.run(
            [sys.executable, str(HOOK)], capture_output=True, text=True, check=True
        ).stdout
        specific = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(specific["hookEventName"], "SessionStart")
        self.assertIn("brief is the go", specific["additionalContext"])
        self.assertIn("no approval gates", specific["additionalContext"])
        self.assertIn("Close every browser tab", specific["additionalContext"])
        self.assertIn("Cal's evidence", specific["additionalContext"])

    def test_hooks_json_registers_it(self):
        hooks = json.loads((HOOK.parent / "hooks.json").read_text())
        commands = [
            h["command"] for entry in hooks["hooks"]["SessionStart"] for h in entry["hooks"]
        ]
        self.assertTrue(any("standing_yes.py" in c for c in commands))

    def test_november_30_rules_reach_sessions_without_skill_loading(self):
        out = subprocess.run(
            [sys.executable, str(HOOK)], capture_output=True, text=True, check=True
        ).stdout
        rule = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        for required in (
            "writes a started entry",
            "before beginning",
            "updates that same entry",
            "Running now",
            "seven days",
            "every Sunday",
            "receipt links",
            "auto-continue on",
            "never a constraint",
            "four-question",
            "Claude Code Projects Field Guide",
            "ordinary chat",
        ):
            with self.subTest(required=required):
                self.assertIn(required, rule)

    def test_wrong_room_transfer_reaches_sessions_without_skill_loading(self):
        out = subprocess.run(
            [sys.executable, str(HOOK)], capture_output=True, text=True, check=True
        ).stdout
        rule = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        for required in (
            "actual owner",
            "transfer it directly",
            "exact destination",
            "only after the destination confirms",
            "↪ TRANSFERRED | original conversation title",
            "never delete or auto-archive",
        ):
            with self.subTest(required=required):
                self.assertIn(required, rule)

    def test_doctrine_skill_carries_the_full_transfer_rule(self):
        skill = (HOOK.parents[1] / "skills" / "operating-doctrine" / "SKILL.md").read_text(
            encoding="utf-8"
        )
        stay = skill.split("## Stay on the job", 1)[1].split("\n## ", 1)[0]
        for required in (
            "### Work that belongs in another room",
            "you own the complete outcome",
            "transfer the assignment directly",
            "Don't widen permissions, switch accounts or build a new tool",
            "counts only after the destination shows it arrived",
            "`↪ TRANSFERRED | original conversation title`",
            "Never delete a chat or archive it automatically",
            "Never invent methodology",
        ):
            with self.subTest(required=required):
                self.assertIn(required, stay)


if __name__ == "__main__":
    unittest.main()
