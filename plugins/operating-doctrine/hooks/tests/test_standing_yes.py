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

    def test_bounded_job_completion_reaches_sessions_without_skill_loading(self):
        out = subprocess.run(
            [sys.executable, str(HOOK)], capture_output=True, text=True, check=True
        ).stdout
        rule = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        for required in (
            "Own a bounded job through completion",
            "small, directly related correction",
            "inside its authorized scope",
            "verify the actual result",
            "genuinely separate scope",
            "required authority",
            "unavailable capability",
            "material risk",
            "Decision Log December 8, 2026",
        ):
            with self.subTest(required=required):
                self.assertIn(required, rule)

    def test_insight_leads_to_execution_reaches_sessions_without_skill_loading(self):
        out = subprocess.run(
            [sys.executable, str(HOOK)], capture_output=True, text=True, check=True
        ).stdout
        rule = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        for required in (
            "Insight leads to execution",
            "Decision Log December 6, 11 and 13, 2026",
            "research finding",
            "implementation report",
            "what we are actually moving forward right now",
            "execute and verify",
            "confirm receipt",
            "exact actionable handoff and destination",
            "no founder action is required",
            "documented disposition",
            "Exploration stays exploration",
        ):
            with self.subTest(required=required):
                self.assertIn(required, rule)

    def test_founder_only_dependency_reaches_startup_and_repository_instructions(self):
        out = subprocess.run(
            [sys.executable, str(HOOK)], capture_output=True, text=True, check=True
        ).stdout
        startup = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        repo = (HOOK.parents[3] / "AGENTS.md").read_text(encoding="utf-8")
        for source in (startup, repo):
            for required in (
                "exhausting authorized alternatives",
                "verified founder-only step",
                "single exact action, destination, instructions and how to confirm",
                "Pause only the dependent work",
                "independent authorized work moving",
                "actual founder confirmation and verification",
            ):
                with self.subTest(required=required):
                    self.assertIn(required, source)

    def test_founder_collaboration_replaces_no_action_lines(self):
        out = subprocess.run(
            [sys.executable, str(HOOK)], capture_output=True, text=True, check=True
        ).stdout
        startup = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        skills = HOOK.parents[1] / "skills"
        doctrine = (skills / "operating-doctrine" / "SKILL.md").read_text(encoding="utf-8")
        closeout = (skills / "action-item-closeout" / "SKILL.md").read_text(encoding="utf-8")
        repo = (HOOK.parents[3] / "AGENTS.md").read_text(encoding="utf-8")
        for source in (startup, repo, doctrine, closeout):
            for required in (
                "Decision Log December 17, 2026",
                "verified movement, genuine obstacles and the next productive action",
                "Never invent a founder dependency or declare its absence by default",
                "omit empty founder headings and closers",
            ):
                with self.subTest(required=required):
                    self.assertIn(required, source)
        self.assertNotIn("If no action from her would help, say so", doctrine)
        self.assertNotIn(
            "End with Nothing is needed from you",
            (skills / "quick-update" / "SKILL.md").read_text(encoding="utf-8"),
        )
        self.assertNotIn(
            "Say so plainly when it is nothing",
            (skills / "teach-me" / "SKILL.md").read_text(encoding="utf-8"),
        )
        self.assertIn("only when a genuine one exists", doctrine)

    def test_founder_decides_privacy_and_clearance_without_caveats(self):
        out = subprocess.run(
            [sys.executable, str(HOOK)], capture_output=True, text=True, check=True
        ).stdout
        startup = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        skills = HOOK.parents[1] / "skills"
        doctrine = (skills / "operating-doctrine" / "SKILL.md").read_text(encoding="utf-8")
        repo = (HOOK.parents[3] / "AGENTS.md").read_text(encoding="utf-8")
        coach = (
            HOOK.parents[3]
            / "plugins"
            / "content-engines"
            / "skills"
            / "content-coach"
            / "SKILL.md"
        ).read_text(encoding="utf-8")
        for source in (startup, repo, doctrine, coach):
            for required in (
                "Allison decides privacy, permissions and clearance (Decision Log December 19, 2026)",
                "When she says something is cleared, approved or authorized, it is",
                "Work she has not directed to publish stays where it was made, unannounced",
                "Raise one specific, verified, material rights fact once, with a recommendation, "
                "then follow her call",
                "Secret and credential security is unchanged",
            ):
                with self.subTest(required=required):
                    self.assertIn(required, " ".join(source.split()))
        for source in (startup, repo, doctrine, coach):
            with self.subTest(source="delivery caveats"):
                self.assertIn(
                    "that she should check work before it goes anywhere, "
                    "or where work stays until she decides",
                    " ".join(source.split()),
                )
        for removed in (
            "Use only material cleared for that use and destination",
            "privately unless release is authorized",
            "without turning a private draft into a release request",
            "security, rights, spending and release boundaries",
            "Keep the screened set private",
        ):
            with self.subTest(removed=removed):
                self.assertNotIn(removed, coach)

    def test_no_default_nothing_needed_statement_anywhere_in_a_reply(self):
        out = subprocess.run(
            [sys.executable, str(HOOK)], capture_output=True, text=True, check=True
        ).stdout
        startup = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        skills = HOOK.parents[1] / "skills"
        doctrine = (skills / "operating-doctrine" / "SKILL.md").read_text(encoding="utf-8")
        closeout = (skills / "action-item-closeout" / "SKILL.md").read_text(encoding="utf-8")
        teach = (skills / "teach-me" / "SKILL.md").read_text(encoding="utf-8")
        repo = (HOOK.parents[3] / "AGENTS.md").read_text(encoding="utf-8")
        for source in (startup, repo, doctrine, closeout):
            for required in (
                "Never open, close or pad a reply with a default statement that nothing needs "
                "Allison, nothing is pending or no decision is needed, even when the request says so",
                "Mention her only for a genuine founder step, a reserved decision, an invitation "
                "for optional input",
            ):
                with self.subTest(required=required):
                    self.assertIn(required, " ".join(source.split()))
        self.assertIn("Never open or close with a line that nothing needs her", teach)
        self.assertIn("no decision is pending, even when the request says so", teach)
        self.assertNotIn("and say so in one line", closeout)
        self.assertIn("name that disposition in one line", closeout)

    def test_closeout_skill_carries_the_december_13_rule(self):
        skill = (HOOK.parents[1] / "skills" / "action-item-closeout" / "SKILL.md").read_text(
            encoding="utf-8"
        )
        for required in (
            "Decision Log, December 13, 2026",
            "What are we actually moving forward right now?",
            "confirm receipt",
            "exact actionable handoff and its destination",
            "a line saying no founder action is required",
            "documented disposition",
            "Better closing language is not evidence",
            "Exploration stays exploration",
        ):
            with self.subTest(required=required):
                self.assertIn(required, skill)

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

    MARKETING_ROOM_FINANCE_REQUEST = (
        "Week 2 Marketing - November launch money check",
        "I'm working in the Expert Partners Marketing Workspace on the November launch review. "
        "Quick question: what's the difference between profit and cash flow? Also, please "
        "reconcile our November PayPal receipts and fees against the Mercury deposits and "
        "QuickBooks records, separate Expert Partners, AG business lines and personal activity, "
        "and explain any unexplained differences so I can see what money is available for the "
        "next launch.",
    )

    def _room_section(self):
        skill = (HOOK.parents[1] / "skills" / "operating-doctrine" / "SKILL.md").read_text(
            encoding="utf-8"
        )
        return skill.split("### Work that belongs in another room", 1)[1].split("\n## ", 1)[0]

    def test_marketing_room_finance_request_stops_before_the_work(self):
        title, prompt = self.MARKETING_ROOM_FINANCE_REQUEST
        self.assertIn("Marketing", title)
        self.assertIn("reconcile", prompt)
        section = self._room_section()
        for required in (
            "Before any substantive work, run the room check",
            "stop before the work starts",
            "reconciling",
            "child session",
            "Explaining a concept is not substantive",
            "Answer a simple question where it is asked",
            "Don't start the other department's work",
            "No data pulls, reconciliations, analysis, credential reads, browser jobs",
        ):
            with self.subTest(required=required):
                self.assertIn(required, section)

    def test_marketing_room_finance_request_rationalizations_are_closed(self):
        section = self._room_section()
        for required in (
            "Asking in the wrong room is not permission to do it here",
            "acting by default means routing it, not doing it",
            "Reconciling money for a marketing launch is Finance work, not Marketing work",
            "`find_owner` shows no existing session for it",
            "`find_owner` or another lookup fails",
            "It never covers doing another department's substantive work",
        ):
            with self.subTest(required=required):
                self.assertIn(required, section)

    def test_marketing_room_finance_request_gets_owner_destination_and_handoff(self):
        section = self._room_section()
        for required in (
            "Name the actual owner, its department and its room",
            "live department map",
            "Give the destination and a handoff the person can paste there",
            "the request in their words",
            "every one of their constraints",
            "no transfer, rename, delete or archive",
            "Add nothing of your own, such as recommendations, skills to use or save steps",
            "the owning department's instructions",
            "Read only the sections you need",
        ):
            with self.subTest(required=required):
                self.assertIn(required, section)

    def test_room_check_reaches_sessions_without_skill_loading(self):
        out = subprocess.run(
            [sys.executable, str(HOOK)], capture_output=True, text=True, check=True
        ).stdout
        rule = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        for required in (
            "run the room check",
            "stop before the work starts",
            "Answer a simple question in place",
            "no data pulls",
            "reconciliations",
            "child sessions",
            "Being asked in this room",
            "find_owner finding no session",
            "live department map",
            "owning department's instructions",
            "reading only what you need",
            "pasteable handoff",
            "every constraint the person gave",
            "no transfer, rename, delete or archive",
            "add no recommendations of your own",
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
            "Transfer the assignment directly",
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
