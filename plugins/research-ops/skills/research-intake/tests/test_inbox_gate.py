import json
from pathlib import Path
import subprocess
import sys
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "inbox_gate.py"
FOLDER = "application/vnd.google-apps.folder"


class InboxGateTest(unittest.TestCase):
    def setUp(self):
        self.data = {
            "inbox_id": "inbox",
            "drive_id": "drive",
            "held_ids": ["held"],
            "source": {
                "id": "inbox",
                "name": "Deep Research",
                "drive_id": "drive",
                "parents": ["drive"],
                "mime_type": FOLDER,
                "trashed": False,
            },
            "listing": {
                "success": True,
                "incomplete_search": False,
                "next_page_token": None,
                "files": [
                    {"id": "new", "mime_type": "text/plain", "parents": ["inbox"]},
                    {"id": "held", "mime_type": "text/plain", "parents": ["inbox"]},
                    {"id": "archive", "mime_type": FOLDER, "parents": ["inbox"]},
                    {
                        "id": "link",
                        "mime_type": "application/vnd.google-apps.shortcut",
                        "parents": ["inbox"],
                    },
                    {
                        "id": "receipt",
                        "mime_type": "text/plain",
                        "parents": ["inbox"],
                        "properties": {"epResearchIntakeV1": "receipt"},
                    },
                ],
            },
        }

    def run_gate(self):
        run = subprocess.run(
            [sys.executable, str(SCRIPT)],
            input=json.dumps(self.data),
            text=True,
            capture_output=True,
            check=False,
        )
        return run.returncode, json.loads(run.stdout)

    def test_exact_name_and_non_actionable_entries(self):
        self.assertEqual(self.run_gate(), (0, {"expected": 3, "held": 2, "candidate_ids": ["new"]}))

    def test_bracketed_name_fails_closed(self):
        self.data["source"]["name"] = "[Deep Research]"
        self.assert_failed()

    def test_unknown_page_is_not_zero(self):
        self.data["listing"]["next_page_token"] = "another-page"
        self.assert_failed()

    def test_duplicate_id_fails_closed(self):
        self.data["listing"]["files"].append(self.data["listing"]["files"][0])
        self.assert_failed()

    def test_off_inbox_child_fails_closed(self):
        self.data["listing"]["files"][0]["parents"] = ["elsewhere"]
        self.assert_failed()

    def test_empty_inbox(self):
        self.data["listing"]["files"] = []
        self.assertEqual(self.run_gate(), (0, {"expected": 0, "held": 0, "candidate_ids": []}))

    def assert_failed(self):
        self.assertEqual(
            self.run_gate(), (1, {"error": "inbox_verification_failed", "expected": None})
        )
