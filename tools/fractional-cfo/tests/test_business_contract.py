"""Synthetic source-contract regressions, not financial or AI runtime tests."""

import json
import os
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
ROOT = Path(os.environ.get("CFO_CONTRACT_ROOT", REPO))
PLUGIN = ROOT / "plugins/fractional-cfo"
NAMES = ("entity-separation", "canonical-categories")
CALLERS = ("weekly-cash-flow-review", "runway-and-burn", "monthly-close-review")


def skill(name):
    return (PLUGIN / "skills" / name / "SKILL.md").read_text()


def treatment_rows():
    """Read the shipped instruction table, not a duplicate classifier."""
    rows = {}
    for line in skill("canonical-categories").splitlines():
        if not line.startswith("| ") or line.startswith("| Business event"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) == 4:
            rows[cells[0]] = cells[1:]
    return rows


class BusinessContractTest(unittest.TestCase):
    def test_one_entity_three_lines_and_dormant_brand(self):
        for name in NAMES:
            with self.subTest(skill=name):
                body = skill(name)
                for clause in (
                    "One legal entity: **Expert Partners LLC**",
                    "Three business lines: **EP, AGRE and AGI**",
                    "One HQ Finance department",
                    "Moxie Signature Group is dormant",
                    "website stays live",
                    "not a current business line or entity",
                ):
                    self.assertIn(clause, body)
        self.assertIn("account names do not create entities", skill(NAMES[0]))
        self.assertIn("do not add the line subtotals", skill(NAMES[0]))

    def test_all_instruction_surfaces_remove_obsolete_personal_dependency(self):
        for name in NAMES + CALLERS:
            for path in (PLUGIN / "skills" / name).rglob("*"):
                if path.is_file():
                    with self.subTest(path=path):
                        self.assertNotIn("monarch", path.read_text().lower())
        description = json.loads((PLUGIN / ".claude-plugin/plugin.json").read_text())["description"]
        self.assertNotIn("monarch", description.lower())
        self.assertNotIn("Moxie Signature Group", description)
        self.assertNotIn("blended owner", description)
        self.assertIn("EP, AGRE and AGI business lines", description)
        self.assertIn("No personal-account inputs or bookkeeping writes", description)

    def test_both_entrypoints_are_business_only_and_read_only(self):
        for name in NAMES:
            with self.subTest(skill=name):
                body = skill(name)
                for clause in (
                    "Strictly read-only",
                    "Mercury, PayPal and the business ledger only",
                    "QuickBooks is the current authoritative business ledger",
                    "Never read or touch personal accounts or statements",
                    "request personal inputs",
                    "Do not create or change ledger entries, journals, source categories",
                    "account mappings, project memory or the category map",
                    "Do not connect a source, change an account, move money",
                    "migrate data or purchase a system",
                    "Return findings and review proposals only",
                ):
                    self.assertIn(clause, body)
                for old_action in (
                    "Scan the newest",
                    "Record the account-to-entity mapping in project memory",
                    "apply the recommended assignment",
                    "Add the proposed mapping to canonical-categories.md",
                ):
                    self.assertNotIn(old_action, body)

    def test_synthetic_internal_transfer_and_equity_cases(self):
        # Arbitrary synthetic amounts, no live accounts or financial inputs.
        cases = (
            ("Mercury-to-Mercury internal transfer", 137, "Internal transfer"),
            (
                "Business-to-owner draw/distribution",
                59,
                "Equity distribution, never expense",
            ),
            (
                "Owner-to-business contribution",
                83,
                "Equity contribution, never revenue",
            ),
        )
        rows = treatment_rows()
        for event, amount, expected in cases:
            with self.subTest(event=event, amount=amount):
                treatment, totals, evidence = rows[event]
                self.assertEqual(treatment, expected)
                self.assertEqual(totals, "Excluded")
                self.assertIn("business", evidence.lower())

    def test_synthetic_original_expense_then_reimbursement(self):
        rows = treatment_rows()
        expense = rows["Business expense paid personally"]
        settlement = rows["Reimbursement to owner"]
        self.assertEqual(expense[0], "Business expense plus due to owner")
        self.assertEqual(expense[1], "Expense once")
        self.assertEqual(expense[2], "Authorized business reimbursement evidence")
        self.assertEqual(
            settlement[0],
            "Clears due-to-owner payable, no second expense or revenue",
        )
        self.assertEqual(settlement[1], "Excluded")
        self.assertIn("linked to the original payable", settlement[2])
        self.assertIn("An unmatched payment stays unresolved", skill(NAMES[0]))
        self.assertIn("Missing evidence stays unresolved", skill(NAMES[0]))

    def test_synthetic_unknown_payee_and_missing_evidence(self):
        rows = treatment_rows()
        for event in (
            "eXp commission/revenue-share with unanswered payee-of-record",
            "Unsupported category or missing reimbursement evidence",
        ):
            with self.subTest(event=event):
                treatment, totals, _ = rows[event]
                self.assertTrue(treatment.startswith("Unresolved;"))
                self.assertTrue(totals.startswith("Unresolved, excluded pending"))
        for name in NAMES:
            body = skill(name)
            self.assertIn("payee-of-record is unanswered", body)
            self.assertIn("existing CPA determination", body)
            self.assertIn("not guess the entity, classification or payee", body)

    def test_unmapped_proposal_never_becomes_an_applied_or_saved_map(self):
        body = skill("canonical-categories")
        for clause in (
            "map is an input, not a file this skill maintains",
            "do not create it or invent mappings",
            "Do not guess, apply a proposal",
            "Do not add it to `canonical-categories.md`",
            "Keep the transaction unresolved and excluded",
        ):
            self.assertIn(clause, body)
        self.assertIn("Do not apply a proposed assignment", skill(NAMES[0]))
        self.assertIn("Exclude unresolved rows from assigned-line totals", skill(NAMES[0]))

    def test_ledger_miscodes_and_duplicate_observations_do_not_override_rules(self):
        body = skill("canonical-categories")
        for clause in (
            "A source label cannot override these rules",
            "One underlying transaction, one reporting event",
            "A processor payout or internal account movement is not additional revenue",
            "First apply the owner-flow, reimbursement, internal-transfer",
            "A miscode in QuickBooks is a discrepancy to flag",
            "otherwise keep the discrepancy unresolved",
        ):
            self.assertIn(clause, body)

    def test_composed_callers_apply_business_boundaries_before_source_access(self):
        for name in CALLERS:
            with self.subTest(caller=name):
                body = skill(name)
                for clause in (
                    "One legal entity, Expert Partners LLC, with EP, AGRE and AGI business lines",
                    "only authorized Mercury, PayPal and business ledger evidence",
                    "Never read or touch personal accounts or statements or request personal inputs",
                    "Apply entity-separation and canonical-categories before source access",
                    "Moxie Signature Group is dormant",
                    "not a current line or entity",
                    "Do not write ledger entries, journals, source categories",
                    "payee-of-record remains unanswered for the existing CPA determination",
                    "never guess its entity, classification or payee",
                ):
                    self.assertIn(clause, body)

    def test_composed_callers_keep_synthetic_unmapped_items_unresolved(self):
        for name in CALLERS:
            with self.subTest(caller=name):
                body = skill(name)
                self.assertIn("assignments unresolved", body)
                self.assertIn("proposals are report-only, never applied or saved", body)
                self.assertIn("never add line subtotals to LLC totals", body)
                for stale in (
                    "across both entities",
                    "Moxie Signature Group: same structure",
                    "proposed mappings added to the map",
                    "tag it by best judgment",
                    "record the tag in project memory",
                    "per entity",
                ):
                    self.assertNotIn(stale, body)

    def test_composed_callers_preserve_synthetic_equity_and_reimbursement_treatments(self):
        for name in CALLERS:
            with self.subTest(caller=name):
                body = skill(name)
                for clause in (
                    "draws/distributions and contributions are equity, never expense or revenue",
                    "authorized business reimbursement evidence",
                    "expense plus due to owner",
                    "reimbursement clears the payable without a second expense or revenue",
                ):
                    self.assertIn(clause, body)

    def test_runway_unknown_role_does_not_become_spendable_cash_or_persistent_mapping(self):
        body = skill("runway-and-burn")
        for clause in (
            "only from documented business account-purpose evidence",
            "keep it unresolved, show the balance separately",
            "exclude it from assigned available cash",
            "do not guess, apply a proposal or record a tag in project memory",
            "excluding internal transfers and equity draws/distributions",
            "excluding internal transfers and equity contributions",
            "Do not imply each line is a separate legal entity",
            "allocate shared cash without evidence",
        ):
            self.assertIn(clause, body)

    def test_synthetic_missing_account_attribution_does_not_create_balances(self):
        # Bench supplied 60,000 opening cash and +5,850 external net movement.
        # It did not assign the sales, equity, reimbursement or vendor to a bank account.
        for name in ("runway-and-burn", "monthly-close-review"):
            with self.subTest(caller=name):
                body = skill(name)
                for clause in (
                    "Transaction classification does not establish bank-account attribution",
                    "Never assign an unspecified transaction to Operating",
                    "65,850 consolidated known-account cash",
                    "not a supported 53,850 Operating ending balance",
                    "current available cash remains unverified",
                    "unresolved purpose still changes cash",
                    "not a reconciled QuickBooks P&L or verified net income",
                ):
                    self.assertIn(clause, body)

    def test_close_reimbursement_cash_does_not_become_period_expense(self):
        body = skill("monthly-close-review")
        self.assertIn("supported cash outflow 1,900", body)
        self.assertIn("not period expense evidence", body)
        self.assertIn("only in its supported accounting period", body)
        self.assertNotIn("supported expense evidence 1,900", body)

    def test_synthetic_business_grocery_charge_is_flagged_without_personal_inputs(self):
        # Bench's fictional business-account grocery charge has no purpose evidence.
        # Check the shipped instructions, not a second invented classifier.
        for name in NAMES + CALLERS:
            with self.subTest(skill=name, merchant="Whole Foods", amount=250):
                body = skill(name).lower()
                for clause in (
                    "personal-pattern charges on business accounts",
                    "entity review",
                    "authorized business evidence only",
                    "business-purpose evidence",
                    "unresolved",
                ):
                    self.assertIn(clause, body)
        for name in NAMES:
            body = skill(name)
            self.assertIn("grocery charge", body.lower())
            self.assertIn(
                "not proven personal use"
                if name == "canonical-categories"
                else "not a proven personal expense",
                body,
            )
            self.assertIn("automatically classify it as a draw or expense", body)
            self.assertIn("request personal inputs or inspect personal accounts", body)

    def test_synthetic_reimbursement_is_cash_burn_once_not_zero_or_twice(self):
        body = skill("runway-and-burn")
        # Expected amounts come from the Bench's 400 original + 400 settlement case.
        for clause in (
            "Include supported owner-reimbursement cash outflows once",
            "Exclude the original personally paid expense from business cash burn",
            "P&L expense 400 and cash burn 400, not cash burn 0 or 800",
            "If unpaid, cash burn is 0 and due to owner is 400",
            "later period has cash burn 400 and no second P&L expense",
            "Deduplicate Mercury and ledger observations of the same payment",
            "An unmatched owner payment remains unresolved",
            "Itemize supported owner-reimbursement cash within gross burn",
        ):
            self.assertIn(clause, body)
        for stale in (
            "payable settlements already represented by the original expense",
            "payable settlement cash effects separately from operating burn",
        ):
            self.assertNotIn(stale, body)
        categories = skill("canonical-categories")
        self.assertIn("not cash-burn exclusions", categories)
        self.assertIn("cash outflow counted once in cash burn when paid", categories)
        self.assertIn("original personally paid expense is not a business cash outflow", categories)


if __name__ == "__main__":
    unittest.main()
