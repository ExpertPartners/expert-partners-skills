"""Synthetic contract cases, never live client content."""

import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import unittest

SCRIPT = Path(__file__).parents[1] / "scripts" / "capture.py"
SPEC = importlib.util.spec_from_file_location("capture", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class CaptureTests(unittest.TestCase):
    def setUp(self):
        self.data = {
            "sources": [{"id": "synthetic", "status": "ok", "complete": True}],
            "destinations": [
                {
                    "company": "EP",
                    "folder": "private-test-folder",
                    "verified": True,
                    "private": True,
                    "access_preserved": True,
                }
            ],
            "records": [
                {
                    "source": "synthetic",
                    "id": "example-1",
                    "company": "EP",
                    "date": "2026-11-27",
                    "url": "https://example.invalid/win/1",
                    "person": "Synthetic participant",
                    "quote": "Synthetic contract example, not a testimonial.",
                    "kind": "client_win",
                    "case_access": {
                        "company": "EP",
                        "folder": "private-test-folder",
                        "verified": True,
                        "source_access_preserved": True,
                        "confidentiality": "internal_only",
                        "evidence": "Synthetic source and destination access comparison",
                    },
                }
            ],
            "files": [],
        }

    def run_capture(self):
        return MODULE.capture(self.data)

    def receipt(self):
        action = self.run_capture()["actions"][0]
        self.data["files"] = [
            {
                "id": "test-file",
                "folder": action["folder"],
                "key": action["key"],
                "revision": action["revision"],
                "verified": True,
                "company": action["case"]["company"],
                "private": self.data["destinations"][0]["private"],
                "access_preserved": True,
                "visibility": action["case"]["visibility"],
                "consent": action["case"]["consent"],
            }
        ]

    def test_create_requires_real_arrival(self):
        before = self.run_capture()
        self.assertFalse(before["complete"])
        self.assertEqual(before["actions"][0]["case"]["visibility"], "internal_only")
        self.assertEqual(before["actions"][0]["case"]["quote"], self.data["records"][0]["quote"])
        self.receipt()
        after = self.run_capture()
        self.assertTrue(after["complete"])
        self.assertEqual(after["missing_arrivals"], [])
        self.assertEqual(len(after["unchanged"]), 1)

    def test_changed_quote_updates_in_place(self):
        self.receipt()
        self.data["records"][0]["quote"] += " Revised evidence."
        action = self.run_capture()["actions"][0]
        self.assertEqual(action["action"], "update")
        self.assertEqual(action["file_id"], "test-file")

    def test_consent_revoked_updates_private_case(self):
        self.data["records"][0].update(consent="granted", consent_evidence="Synthetic scope")
        self.receipt()
        self.data["records"][0]["consent"] = "revoked"
        action = self.run_capture()["actions"][0]
        self.assertEqual(action["action"], "update")
        self.assertEqual(action["case"]["visibility"], "internal_only")

    def test_public_or_unverified_destination_blocks_even_granted(self):
        self.data["records"][0].update(consent="granted", consent_evidence="Synthetic scope")
        for field in ("private", "verified", "access_preserved"):
            with self.subTest(field=field):
                self.data["destinations"][0][field] = False
                result = self.run_capture()
                self.assertEqual(result["actions"], [])
                self.assertEqual(result["blocked"][0]["reason"], "destination_unsafe")
                self.data["destinations"][0][field] = True

    def test_failed_and_paginated_incomplete_source_never_zero_success(self):
        for status, complete in (("failed", True), ("ok", False)):
            self.data["sources"][0].update(status=status, complete=complete)
            result = self.run_capture()
            self.assertFalse(result["complete"])
            self.assertEqual(result["failed_sources"], ["synthetic"])
            self.assertEqual(result["actions"], [])

    def test_missing_fields_block(self):
        original = copy.deepcopy(self.data["records"][0])
        for field in ("id", "person", "quote", "date", "url"):
            with self.subTest(field=field):
                self.data["records"][0] = copy.deepcopy(original)
                del self.data["records"][0][field]
                self.assertEqual(self.run_capture()["actions"], [])
                self.assertEqual(len(self.run_capture()["blocked"]), 1)

    def test_fixture_and_sales_are_not_testimonials(self):
        original = copy.deepcopy(self.data["records"][0])
        for updates in (
            {"fixture": True},
            {"quote": "Lorem ipsum text"},
            {"kind": "won_opportunity"},
        ):
            self.data["records"][0] = copy.deepcopy(original)
            self.data["records"][0].update(updates)
            result = self.run_capture()
            self.assertEqual(result["actions"], [])
            self.assertEqual(len(result["excluded"]), 1)

    def test_consent_needs_evidence_and_is_not_truthy(self):
        for consent in ("granted", True, "yes"):
            self.data["records"][0]["consent"] = consent
            self.assertEqual(self.run_capture()["actions"], [])

    def test_duplicate_keys_and_wrong_parent_block(self):
        self.receipt()
        self.data["files"].append(copy.deepcopy(self.data["files"][0]))
        self.assertEqual(self.run_capture()["blocked"][0]["reason"], "duplicate_destination_key")
        self.data["files"].pop()
        self.data["files"][0]["folder"] = "wrong-parent"
        self.assertEqual(self.run_capture()["blocked"][0]["reason"], "unverified_existing_file")

    def test_repeat_source_is_deduplicated_but_conflicts_fail(self):
        self.data["records"].append(copy.deepcopy(self.data["records"][0]))
        self.assertEqual(len(self.run_capture()["actions"]), 1)
        self.data["records"][1]["quote"] = "Conflicting synthetic revision"
        with self.assertRaises(ValueError):
            self.run_capture()

    def test_company_is_never_guessed(self):
        self.data["records"][0]["company"] = "AG"
        self.assertEqual(self.run_capture()["blocked"][0]["reason"], "destination_missing")

    def test_empty_source_configuration_is_not_complete(self):
        self.assertFalse(MODULE.capture({})["complete"])

    def test_zero_wins_does_not_hide_destination_gap(self):
        self.data["records"] = []
        self.data["destinations"][0]["private"] = False
        result = self.run_capture()
        self.assertFalse(result["complete"])
        self.assertEqual(result["destination_gaps"], ["EP"])
        self.data["destinations"] = []
        self.assertFalse(self.run_capture()["complete"])

    def test_real_entry_point_and_malformed_input(self):
        result = subprocess.run(
            [sys.executable, str(SCRIPT)],
            input=json.dumps(self.data),
            text=True,
            capture_output=True,
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout), self.run_capture())
        result = subprocess.run(
            [sys.executable, str(SCRIPT)], input="{", text=True, capture_output=True
        )
        self.assertEqual(result.returncode, 1)
        self.assertFalse(json.loads(result.stdout)["complete"])

    def public_ep(self):
        destination = self.data["destinations"][0]
        destination.update(
            private=False,
            owner_reconciliation={
                "company": "EP",
                "folder": destination["folder"],
                "authority": "company_ceo",
                "reference": "https://example.invalid/owner-decision",
                "verified": True,
                "private_precondition_reconciled": True,
            },
        )
        self.data["records"][0].update(
            consent="granted", consent_evidence="Synthetic permission for this destination audience"
        )
        self.data["records"][0]["case_access"].update(
            confidentiality="cleared_for_destination", consent_covers_destination=True
        )

    def test_business_lines_have_distinct_destinations(self):
        original = copy.deepcopy(self.data["records"][0])
        for company in ("AGI", "AGRE"):
            destination = copy.deepcopy(self.data["destinations"][0])
            destination.update(company=company, folder=f"synthetic-{company}")
            self.data["destinations"].append(destination)
            record = copy.deepcopy(original)
            record.update(id=company, company=company)
            record["case_access"].update(company=company, folder=destination["folder"])
            self.data["records"].append(record)
        result = self.run_capture()
        self.assertEqual(len(result["actions"]), 3)
        self.assertEqual(
            {a["case"]["company"]: a["folder"] for a in result["actions"]},
            {"EP": "private-test-folder", "AGI": "synthetic-AGI", "AGRE": "synthetic-AGRE"},
        )

    def test_legacy_ag_never_redirects_to_personal(self):
        self.data["destinations"][0]["company"] = "AGI"
        self.data["records"][0]["company"] = "AG"
        result = self.run_capture()
        self.assertEqual(result["actions"], [])
        self.assertEqual(result["blocked"][0]["reason"], "destination_missing")
        self.data["destinations"][0]["company"] = "AG"
        self.assertEqual(self.run_capture()["destination_gaps"], ["AG"])

    def test_unbound_agre_does_not_fall_back_to_agi(self):
        self.data["destinations"][0]["company"] = "AGI"
        self.data["records"][0]["company"] = "AGRE"
        self.assertEqual(self.run_capture()["actions"], [])

    def test_owner_reconciliation_allows_honest_public_ep_metadata(self):
        self.public_ep()
        result = self.run_capture()
        self.assertEqual(result["destination_gaps"], [])
        self.assertEqual(len(result["actions"]), 1)
        self.assertFalse(self.data["destinations"][0]["private"])
        self.receipt()
        self.assertTrue(self.run_capture()["complete"])

    def test_reconciliation_is_exact_verified_ep_only(self):
        self.public_ep()
        original = copy.deepcopy(self.data)
        for updates in (
            {"company": "AGI"},
            {"folder": "wrong-folder"},
            {"authority": "executor"},
            {"reference": ""},
            {"reference": "http://example.invalid/decision"},
            {"verified": False},
            {"verified": "true"},
            {"private_precondition_reconciled": False},
        ):
            with self.subTest(updates=updates):
                self.data = copy.deepcopy(original)
                self.data["destinations"][0]["owner_reconciliation"].update(updates)
                self.assertEqual(self.run_capture()["actions"], [])
        for company in ("AGI", "AGRE"):
            self.data = copy.deepcopy(original)
            self.data["destinations"][0]["company"] = company
            self.data["destinations"][0]["owner_reconciliation"]["company"] = company
            self.data["records"][0]["company"] = company
            self.data["records"][0]["case_access"]["company"] = company
            self.assertEqual(self.run_capture()["actions"], [])

    def test_owner_decision_is_not_case_permission(self):
        self.public_ep()
        original = copy.deepcopy(self.data)
        for updates in (
            {"consent": "unknown"},
            {"consent": "internal_only"},
            {"consent": "revoked"},
            {"consent_evidence": ""},
        ):
            with self.subTest(updates=updates):
                self.data = copy.deepcopy(original)
                self.data["records"][0].update(updates)
                self.assertEqual(self.run_capture()["actions"], [])
        for updates in (
            {"confidentiality": "internal_only"},
            {"consent_covers_destination": False},
            {"source_access_preserved": False},
            {"verified": False},
            {"evidence": ""},
            {"folder": "another-folder"},
            {"company": "AGI"},
        ):
            with self.subTest(updates=updates):
                self.data = copy.deepcopy(original)
                self.data["records"][0]["case_access"].update(updates)
                self.assertEqual(self.run_capture()["actions"], [])

    def test_case_source_restrictions_apply_to_private_destinations(self):
        for field in ("verified", "source_access_preserved"):
            with self.subTest(field=field):
                original = self.data["records"][0]["case_access"][field]
                self.data["records"][0]["case_access"][field] = False
                self.assertEqual(self.run_capture()["actions"], [])
                self.data["records"][0]["case_access"][field] = original
        del self.data["records"][0]["case_access"]
        self.assertEqual(self.run_capture()["actions"], [])

    def test_public_revocation_blocks_write_and_requires_review(self):
        self.public_ep()
        self.receipt()
        key = self.data["files"][0]["key"]
        self.data["records"][0]["consent"] = "revoked"
        result = self.run_capture()
        self.assertFalse(result["complete"])
        self.assertEqual(result["actions"], [])
        self.assertEqual(result["review_required"], [key])

    def test_existing_nonprivate_case_losing_clearance_requires_review(self):
        self.public_ep()
        self.receipt()
        original = copy.deepcopy(self.data)
        for field, value in (
            ("consent", "unknown"),
            ("consent", "internal_only"),
            ("confidentiality", "internal_only"),
            ("consent_covers_destination", False),
        ):
            with self.subTest(field=field, value=value):
                self.data = copy.deepcopy(original)
                record = self.data["records"][0]
                target = record if field == "consent" else record["case_access"]
                target[field] = value
                result = self.run_capture()
                self.assertEqual(result["actions"], [])
                self.assertEqual(result["review_required"], [self.data["files"][0]["key"]])

    def test_malformed_access_blocks_only_affected_record(self):
        healthy = copy.deepcopy(self.data["records"][0])
        healthy["id"] = "healthy-record"
        self.data["records"].append(healthy)
        original = copy.deepcopy(self.data)
        for value in (None, [], "invalid", 7):
            with self.subTest(value=value):
                self.data = copy.deepcopy(original)
                self.data["records"][0]["case_access"] = value
                result = self.run_capture()
                self.assertEqual(len(result["blocked"]), 1)
                self.assertEqual(result["actions"][0]["case"]["id"], "healthy-record")
        for value in ([], {}):
            with self.subTest(confidentiality=value):
                self.data = copy.deepcopy(original)
                self.data["records"][0]["case_access"]["confidentiality"] = value
                self.assertEqual(len(self.run_capture()["blocked"]), 1)

    def test_malformed_fields_preserve_healthy_actions_through_cli(self):
        private_data = copy.deepcopy(self.data)
        self.public_ep()
        public_data = copy.deepcopy(self.data)
        for baseline in (private_data, public_data):
            healthy = copy.deepcopy(baseline["records"][0])
            healthy["id"] = "healthy-02"
            control = dict(baseline, records=[healthy])
            healthy_result = MODULE.capture(control)
            control_cli = subprocess.run(
                [sys.executable, "-I", "-B", str(SCRIPT)],
                input=json.dumps(control),
                text=True,
                capture_output=True,
            )
            self.assertEqual(control_cli.returncode, 0)
            self.assertEqual(json.loads(control_cli.stdout), healthy_result)
            self.assertEqual(len(healthy_result["actions"]), 1)
            for field, value, reason in (
                ("consent", [], "invalid_consent"),
                ("consent", {}, "invalid_consent"),
                ("date", None, "invalid_date"),
                ("quote", 7, "missing_attribution"),
            ):
                malformed = copy.deepcopy(baseline["records"][0])
                malformed[field] = value
                key = MODULE.digest([malformed["source"], malformed["id"]])
                for records in ([malformed, healthy], [healthy, malformed]):
                    with self.subTest(
                        private=baseline["destinations"][0]["private"],
                        field=field,
                        value=value,
                        healthy_first=records[0] == healthy,
                    ):
                        data = dict(baseline, records=records)
                        result = subprocess.run(
                            [sys.executable, "-I", "-B", str(SCRIPT)],
                            input=json.dumps(data),
                            text=True,
                            capture_output=True,
                        )
                        self.assertEqual(result.returncode, 0, result.stdout)
                        actual = json.loads(result.stdout)
                        self.assertEqual(actual, MODULE.capture(data))
                        self.assertFalse(actual["complete"])
                        self.assertEqual(actual["blocked"], [{"key": key, "reason": reason}])
                        self.assertEqual(actual["actions"], healthy_result["actions"])
                        self.assertEqual(actual["eligible"], 1)
                        self.assertEqual(actual["failed_sources"], [])

    def test_record_field_types_are_checked_before_use(self):
        baseline = copy.deepcopy(self.data)
        healthy = copy.deepcopy(baseline["records"][0])
        healthy["id"] = "healthy-02"
        for field in ("quote", "date", "consent", "company", "kind", "source", "id"):
            for value in (None, [], {}, 7, True):
                for healthy_first in (False, True):
                    with self.subTest(field=field, value=value, healthy_first=healthy_first):
                        malformed = copy.deepcopy(baseline["records"][0])
                        malformed[field] = value
                        records = [healthy, malformed] if healthy_first else [malformed, healthy]
                        actual = MODULE.capture(dict(baseline, records=records))
                        self.assertFalse(actual["complete"])
                        self.assertEqual(len(actual["blocked"]) + len(actual["excluded"]), 1)
                        self.assertEqual(len(actual["actions"]), 1)
                        self.assertEqual(actual["actions"][0]["case"]["id"], "healthy-02")

    def test_malformed_fields_do_not_bypass_source_or_access_restrictions(self):
        self.public_ep()
        self.receipt()
        baseline = copy.deepcopy(self.data)
        for field, value in (("consent", []), ("consent", {}), ("date", None), ("quote", 7)):
            with self.subTest(field=field, value=value):
                self.data = copy.deepcopy(baseline)
                self.data["records"][0][field] = value
                self.data["records"][0]["case_access"]["verified"] = False
                self.data["sources"][0]["status"] = "failed"
                actual = self.run_capture()
                self.assertFalse(actual["complete"])
                self.assertEqual(actual["failed_sources"], ["synthetic"])
                self.assertEqual(actual["actions"], [])
                self.assertEqual(actual["unchanged"], [])
                self.assertEqual(actual["review_required"], [self.data["files"][0]["key"]])

    def test_malformed_reconciliation_blocks_destination_without_crashing(self):
        self.public_ep()
        for value in (None, [], "invalid", 7):
            with self.subTest(value=value):
                self.data["destinations"][0]["owner_reconciliation"] = value
                result = self.run_capture()
                self.assertEqual(result["destination_gaps"], ["EP"])
                self.assertEqual(result["actions"], [])

    def test_private_history_cannot_be_broadened_by_owner_decision(self):
        self.receipt()
        self.public_ep()
        result = self.run_capture()
        self.assertEqual(result["actions"], [])
        self.assertEqual(result["unchanged"], [])
        self.assertEqual(result["blocked"][0]["reason"], "unverified_existing_file")

    def test_legacy_or_other_company_file_is_not_rehomed(self):
        self.receipt()
        for company in ("AG", "AGI", "AGRE", None):
            with self.subTest(company=company):
                self.data["files"][0]["company"] = company
                result = self.run_capture()
                self.assertEqual(result["actions"], [])
                self.assertEqual(result["unchanged"], [])
                self.assertEqual(result["blocked"][0]["reason"], "unverified_existing_file")

    def test_readback_requires_actual_access_not_only_content_revision(self):
        self.receipt()
        original = copy.deepcopy(self.data["files"][0])
        for updates in (
            {"private": False},
            {"private": None},
            {"access_preserved": False},
            {"verified": False},
        ):
            with self.subTest(updates=updates):
                self.data["files"][0] = dict(original, **updates)
                result = self.run_capture()
                self.assertFalse(result["complete"])
                self.assertEqual(result["unchanged"], [])

    def test_stable_key_survives_contract_and_permission_changes(self):
        key = MODULE.digest(["synthetic", "example-1"])
        before = self.run_capture()["actions"][0]
        self.assertEqual(before["key"], key)
        self.receipt()
        self.data["records"][0]["case_access"]["evidence"] += " Rechecked."
        action = self.run_capture()["actions"][0]
        self.assertEqual(action["key"], key)
        self.assertEqual(action["file_id"], "test-file")
        self.assertNotEqual(before["revision"], action["revision"])

    def test_honest_access_booleans_and_duplicate_routes_fail_closed(self):
        for private in (None, "true", 1, 0):
            with self.subTest(private=private):
                self.data["destinations"][0]["private"] = private
                self.assertEqual(self.run_capture()["actions"], [])
        self.data["destinations"][0]["private"] = True
        self.data["destinations"].append(copy.deepcopy(self.data["destinations"][0]))
        with self.assertRaises(ValueError):
            self.run_capture()

    def test_public_owner_decision_never_hides_source_failure(self):
        self.public_ep()
        self.data["sources"][0]["status"] = "failed"
        result = self.run_capture()
        self.assertEqual(result["actions"], [])
        self.assertEqual(result["failed_sources"], ["synthetic"])

    def test_confidentiality_restriction_is_independent_of_granted_consent(self):
        self.data["records"][0].update(consent="granted", consent_evidence="Synthetic scope")
        action = self.run_capture()["actions"][0]
        self.assertEqual(action["case"]["visibility"], "internal_only")

    def test_nonprivate_readback_with_internal_restrictions_is_not_arrival(self):
        self.public_ep()
        self.receipt()
        original = copy.deepcopy(self.data["files"][0])
        for updates in (
            {"visibility": "internal_only"},
            {"visibility": None},
            {"consent": "revoked"},
            {"consent": "unknown"},
            {"consent": None},
        ):
            with self.subTest(updates=updates):
                self.data["files"][0] = dict(original, **updates)
                result = self.run_capture()
                self.assertFalse(result["complete"])
                self.assertEqual(result["unchanged"], [])
                self.assertEqual(result["actions"], [])

    def test_unknown_and_revoked_remain_internal_on_private_readback(self):
        for consent in ("unknown", "internal_only", "revoked"):
            with self.subTest(consent=consent):
                self.data["files"] = []
                self.data["records"][0]["consent"] = consent
                self.assertEqual(
                    self.run_capture()["actions"][0]["case"]["visibility"], "internal_only"
                )
                self.receipt()
                self.assertTrue(self.run_capture()["complete"])

    def test_unbound_configured_line_is_a_gap_without_wins(self):
        self.data["records"] = []
        self.data["destinations"].append({"company": "AGRE"})
        result = self.run_capture()
        self.assertFalse(result["complete"])
        self.assertEqual(result["destination_gaps"], ["AGRE"])

    def test_reconciliation_does_not_override_observed_destination_access(self):
        self.public_ep()
        original = copy.deepcopy(self.data["destinations"][0])
        for updates in (
            {"private": "false"},
            {"private": None},
            {"verified": False},
            {"access_preserved": False},
        ):
            with self.subTest(updates=updates):
                self.data["destinations"][0] = dict(original, **updates)
                self.assertEqual(self.run_capture()["actions"], [])


if __name__ == "__main__":
    unittest.main()
