"""Advice/refusal source contracts, not independent model-runtime acceptance."""

import os
import unittest
from pathlib import Path

SOURCE = Path(
    os.environ.get("DOCTRINE_CONTRACT_SOURCE", Path(__file__).resolve().parents[1] / "SKILL.md")
)


class AdviceContractTest(unittest.TestCase):
    def setUp(self):
        self.body = SOURCE.read_text()

    def test_founder_chooses_platform_and_authorized_information(self):
        for clause in (
            "Allison decides where she works, which platforms she uses",
            "what information she authorizes them to access",
            "Never invent restrictions or dictate which AI environments",
        ):
            self.assertIn(clause, self.body)

    def test_existing_capabilities_before_account_or_subscription_recommendation(self):
        self.assertIn("Check existing authorized capabilities before recommending", self.body)
        self.assertIn(
            "separate accounts, additional subscriptions or disconnected environments", self.body
        )

    def test_informed_choice_is_implemented_without_repeated_challenges(self):
        self.assertIn(
            "Distinguish an actual technical requirement from a recommendation", self.body
        )
        self.assertIn(
            "implement it within available capabilities without repeatedly challenging it",
            self.body,
        )

    def test_all_five_decision_safeguards_remain(self):
        for clause in (
            "actual platform permissions",
            "other people's access and privacy",
            "human approval of money movement inside regulated apps",
            "licensed professional judgment where Allison requests it",
            "founder-reserved spending",
        ):
            self.assertIn(clause, self.body)
        self.assertIn("does not authorize widening someone else's access", self.body)
        self.assertIn(
            "do not pull private information into it without her authorization", self.body
        )

    def test_refusal_reports_real_constraint_not_invented_prohibition(self):
        for clause in (
            "name the actual technical or permission constraint",
            "use an existing authorized route",
            "Do not turn a recommendation into a prohibition",
            "not platform permissions or runtime enforcement",
        ):
            self.assertIn(clause, self.body)

    def test_existing_owner_and_truthful_reporting_are_preserved(self):
        for clause in (
            "check find_owner for an existing owner",
            "Don't redo it, rerun it or create a duplicate owner",
            "existing operational record",
            "fabricate a successful workaround",
        ):
            self.assertIn(clause, self.body)


if __name__ == "__main__":
    unittest.main()
