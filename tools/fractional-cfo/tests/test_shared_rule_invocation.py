"""Synthetic source-contract check that callers load the shared rules, not a runtime test."""

import os
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
ROOT = Path(os.environ.get("CFO_CONTRACT_ROOT", REPO))
PLUGIN = ROOT / "plugins/fractional-cfo"
CALLERS = ("weekly-cash-flow-review", "runway-and-burn", "monthly-close-review")
RULES = ("entity-separation", "canonical-categories")


def skill(name):
    return (PLUGIN / "skills" / name / "SKILL.md").read_text()


class SharedRuleInvocationTest(unittest.TestCase):
    def test_callers_invoke_both_shared_rules_with_the_skill_tool_first(self):
        for name in CALLERS:
            with self.subTest(caller=name):
                body = skill(name)
                start = body.index("Shared rules load first.")
                self.assertLess(start, body.index("Business boundary."))
                self.assertLess(start, body.index("## Steps"))
                clause = body[start : body.index("\n", start)]
                self.assertIn(
                    "use the Skill tool to invoke entity-separation, then canonical-categories",
                    clause,
                )
                self.assertIn("Before any source access or calculation", clause)
                self.assertIn("Listing them under calls does not load them", clause)
                self.assertIn("stop before source access and report that blocker", clause)
                self.assertIn("never apply a remembered or paraphrased version", clause)

    def test_every_caller_report_has_confidence_notes_naming_both_rules(self):
        for name in CALLERS:
            with self.subTest(caller=name):
                body = skill(name)
                report = body[body.index("## Report format") : body.index("## Guardrails")]
                line = next(
                    (row for row in report.splitlines() if row.startswith("Confidence notes:")),
                    None,
                )
                self.assertIsNotNone(line)
                for rule in RULES:
                    self.assertIn(rule, line)

    def test_callers_still_declare_both_rules_in_calls_metadata(self):
        for name in CALLERS:
            with self.subTest(caller=name):
                front = skill(name).split("\n---\n")[0]
                for rule in RULES:
                    self.assertIn(f"  - {rule}", front)


if __name__ == "__main__":
    unittest.main()
