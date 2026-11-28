import copy
import datetime as dt
import hashlib
import importlib.util
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import patch


PATH = Path(__file__).resolve().parents[1] / "watcher.py"
spec = importlib.util.spec_from_file_location("experience_watcher_under_test", PATH)
watcher = importlib.util.module_from_spec(spec)
with patch.dict(sys.modules, {"gws": types.ModuleType("gws")}):
    spec.loader.exec_module(watcher)


def parse(text):
    with patch.object(watcher.gws, "export_text", return_value=text, create=True):
        return watcher.entries()


class HeadingTests(unittest.TestCase):
    def test_pipe_heading_is_its_own_entry(self):
        entries = parse(
            "November 24, 2026. Earlier experience decision\nEarlier body.\n"
            "November 24, 2026 | New experience decision\nNew body.\n"
            "November 25, 2026. Later decision\nLater body.\n"
        )
        self.assertEqual(len(entries), 3)
        self.assertEqual(entries[0]["body"], "Earlier body.")
        self.assertEqual(entries[1]["title"], "New experience decision")
        self.assertEqual(entries[1]["body"], "New body.")
        self.assertEqual(entries[1]["date"], dt.date(2026, 11, 24))
        self.assertTrue(watcher.is_experience(entries[1]))

    def test_existing_dot_heading_identity_is_unchanged(self):
        heading = "November 24, 2026. Existing experience decision"
        entry = parse(heading + "\nBody.\n")[0]
        self.assertEqual(entry["heading"], heading)
        self.assertEqual(entry["key"], hashlib.sha1(heading.encode()).hexdigest()[:16])

    def test_pipe_author_and_title_are_preserved(self):
        heading = "November 24, 2026 | Author | Experience decision"
        entry = parse("\ufeff" + heading + "\r\nBody.\r\n")[0]
        self.assertEqual(entry["heading"], heading)
        self.assertEqual(entry["title"], "Author | Experience decision")
        self.assertEqual(entry["body"], "Body.")

    def test_embedded_date_and_unsupported_separator_are_not_headings(self):
        text = (
            "November 24, 2026. Experience decision\n"
            "Quote November 25, 2026 | body text\n"
            "November 25, 2026: not a heading\n"
        )
        entries = parse(text)
        self.assertEqual(len(entries), 1)
        self.assertIn("not a heading", entries[0]["body"])

    def test_known_entries_do_not_send_or_mutate_state(self):
        entry = parse("November 24, 2026 | Experience decision\nBody.")[0]
        for status in ("sent", "baseline"):
            with self.subTest(status=status):
                state = {"entries": {entry["key"]: {"status": status, "instances": {}}}}
                before = copy.deepcopy(state)
                with patch.object(
                    watcher, "affected_workstreams", side_effect=AssertionError("no dispatch")
                ):
                    watcher.send(entry, state, dt.datetime(2026, 11, 28, tzinfo=watcher.CT))
                self.assertEqual(state, before)


if __name__ == "__main__":
    unittest.main()
