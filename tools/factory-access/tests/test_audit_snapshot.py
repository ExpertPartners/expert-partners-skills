"""Snapshot regressions, including the batch of 41 rate-limited documents."""

import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
SOURCE = ROOT / "plugins/operating-doctrine/skills/business-brain-foundations/references"
SPEC = importlib.util.spec_from_file_location(
    "audit_validator", SOURCE / "validate-audit-evidence.py"
)
VALIDATOR = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(VALIDATOR)
M = VALIDATOR._snapshot


class ReadError(Exception):
    def __init__(self, code, message="fixture failure", headers=None):
        super().__init__(message)
        self.code = code
        self.headers = headers or {}


def row(file_id):
    return {"id": file_id, "version": "1", "modifiedTime": "2026-01-01T00:00:00Z"}


def snapshot(count=41):
    ids = [f"doc-{i}" for i in range(count)]
    side = {
        "capturedAt": "2026-01-01T00:00:00Z",
        "items": [row(i) for i in ids],
        "scopes": {"core": ids, "private": [], "outputs": []},
        "errors": [],
        "scopeErrors": [],
    }
    return {"expectedIds": ids, "before": side, "after": copy.deepcopy(side)}


class SnapshotTests(unittest.TestCase):
    def test_all_41_rate_limited_docs_retried_and_compared(self):
        calls, sleeps = {}, []

        def read(file_id):
            calls[file_id] = calls.get(file_id, 0) + 1
            if calls[file_id] < 3:
                raise ReadError(429, "Too many requests", {"Retry-After": "3"})
            return row(file_id)

        s = snapshot()
        result = M.collect_metadata(s["expectedIds"], read, sleep=sleeps.append)
        self.assertEqual(41, len(result["items"]))
        self.assertEqual(82, result["retries"])
        self.assertFalse(result["errors"])
        self.assertTrue(all(n == 3 for n in calls.values()))
        self.assertEqual(82, sleeps.count(3))
        self.assertEqual(123, sleeps.count(0.25))
        s["after"]["items"] = result["items"]
        self.assertEqual("UNCHANGED", M.compare_snapshots(s)["verdict"])

    def test_exhausted_41_are_named_unverified_not_dropped(self):
        def read(_):
            raise ReadError(429, "quota")

        s = snapshot()
        got = M.collect_metadata(s["expectedIds"], read, sleep=lambda _: None)
        self.assertEqual(41, len(got["errors"]))
        self.assertTrue(all(e["attempts"] == 7 for e in got["errors"]))
        s["after"].update(got)
        result = M.compare_snapshots(s)
        self.assertEqual("NO UNCHANGED PROOF", result["verdict"])
        self.assertEqual(set(s["expectedIds"]), {e["id"] for e in result["unreadable"]})
        self.assertFalse(result["unchanged"])
        self.assertTrue(VALIDATOR.validate({"sourceUnchanged": True, "sourceSnapshots": s}))
        self.assertFalse(VALIDATOR.validate({"sourceUnchanged": False, "sourceSnapshots": s}))

    def test_one_persistent_failure_does_not_skip_remaining_sources(self):
        def read(file_id):
            if file_id == "doc-0":
                raise ReadError(403, "denied")
            return row(file_id)

        got = M.collect_metadata(snapshot()["expectedIds"], read, sleep=lambda _: None)
        self.assertEqual(40, len(got["items"]))
        self.assertEqual(1, got["errors"][0]["attempts"])
        self.assertIn("HTTP 403", got["errors"][0]["error"])

    def test_5xx_backoff_and_duplicate_inventory_ids(self):
        calls, delays = [], []

        def read(file_id):
            calls.append(file_id)
            if len(calls) < 4:
                raise ReadError(503, "busy")
            return row(file_id)

        got = M.collect_metadata(["a", "a"], read, sleep=delays.append)
        self.assertEqual(1, len(got["items"]))
        self.assertEqual([0.25, 1, 0.25, 2, 0.25, 4, 0.25], delays)

    def test_wrong_id_or_missing_metadata_is_unverified(self):
        for value in ({}, {"id": "wrong"}, {"id": "a", "version": "1"}):
            got = M.collect_metadata(["a"], lambda _: value, sleep=lambda _: None)
            self.assertFalse(got["items"])
            self.assertEqual("a", got["errors"][0]["id"])

    def test_missing_baseline_cannot_be_reconstructed_from_after(self):
        s = snapshot(1)
        s["before"]["items"] = []
        self.assertEqual("NO UNCHANGED PROOF", M.compare_snapshots(s)["verdict"])

    def test_forgotten_41_still_covered_by_expected_and_listed_ids(self):
        s = snapshot()
        s["after"]["items"] = []
        got = M.compare_snapshots(s)
        self.assertEqual(41, len(got["coveredIds"]))
        self.assertEqual(41, len(got["unreadable"]))

    def test_changed_version_or_time_prevents_clean_verdict(self):
        for field in ("version", "modifiedTime"):
            s = snapshot(1)
            s["after"]["items"][0][field] = "changed"
            got = M.compare_snapshots(s)
            self.assertEqual(["doc-0"], got["changed"])
            self.assertEqual("NO UNCHANGED PROOF", got["verdict"])

    def test_inventory_same_count_different_ids_or_scope_is_not_unchanged(self):
        s = snapshot(2)
        s["after"]["scopes"]["core"] = ["doc-0", "new"]
        got = M.compare_snapshots(s)
        self.assertEqual(["new"], got["added"])
        self.assertEqual(["doc-1"], got["removed"])
        s = snapshot(2)
        s["after"]["scopes"]["core"] = ["doc-0"]
        s["after"]["scopes"]["private"] = ["doc-1"]
        self.assertEqual("NO UNCHANGED PROOF", M.compare_snapshots(s)["verdict"])

    def test_omitted_private_or_outputs_and_listing_errors_prevent_proof(self):
        for scope in ("private", "outputs"):
            s = snapshot(1)
            del s["after"]["scopes"][scope]
            self.assertEqual("NO UNCHANGED PROOF", M.compare_snapshots(s)["verdict"])
        s = snapshot(1)
        s["after"]["scopeErrors"] = ["HTTP 429 at next page"]
        self.assertEqual("NO UNCHANGED PROOF", M.compare_snapshots(s)["verdict"])

    def test_same_id_multiple_scopes_not_double_counted(self):
        s = snapshot(1)
        for side in ("before", "after"):
            s[side]["scopes"]["private"] = ["doc-0"]
            s[side]["items"].append(row("doc-0"))
        self.assertEqual(["doc-0"], M.compare_snapshots(s)["unchanged"])
        s["after"]["items"][-1]["version"] = "2"
        self.assertEqual("NO UNCHANGED PROOF", M.compare_snapshots(s)["verdict"])

    def test_empty_or_missing_evidence_never_proves_unchanged(self):
        self.assertTrue(VALIDATOR.validate({"sourceUnchanged": True}))
        self.assertEqual("NO UNCHANGED PROOF", M.compare_snapshots(snapshot(0))["verdict"])

    def test_output_exclusion_does_not_hide_read_source(self):
        s = snapshot(1)
        s["excludedIds"] = ["report"]
        s["after"]["items"].append(row("report"))
        s["after"]["scopes"]["outputs"].append("report")
        self.assertEqual("UNCHANGED", M.compare_snapshots(s)["verdict"])
        s["expectedIds"].append("unread-source")
        self.assertEqual("NO UNCHANGED PROOF", M.compare_snapshots(s)["verdict"])
        s["excludedIds"].append("unread-source")
        self.assertEqual("NO UNCHANGED PROOF", M.compare_snapshots(s)["verdict"])

    def test_real_cli_rejects_unproved_claim_but_delivers_honest_incomplete_result(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "evidence.json"
            s = snapshot()
            s["after"]["items"] = []
            for claim, expected_exit in ((True, 1), (False, 0)):
                path.write_text(json.dumps({"sourceUnchanged": claim, "sourceSnapshots": s}))
                got = subprocess.run(
                    [sys.executable, str(SOURCE / "validate-audit-evidence.py"), str(path)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(expected_exit, got.returncode, got.stderr)
                result = json.loads(got.stdout)
                self.assertEqual(41, len(result["sourceComparison"]["unreadable"]))


if __name__ == "__main__":
    unittest.main()
