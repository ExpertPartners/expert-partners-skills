import json
import os
import runpy
import subprocess
import tempfile
import unittest
from pathlib import Path

repair = runpy.run_path(str(Path(__file__).resolve().parents[1] / "gemini-links.py"))["repair"]


class GeminiLinks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.root = self.home / ".claude/plugins/marketplaces/expert-partners"
        self.links = self.home / ".gemini/skills"
        self.links.mkdir(parents=True)
        self.old = self.home / ".agents/skills/expert-partners-skills"
        self.rel = Path("plugins/demo/skills/one")
        self.source = self.root / self.rel
        self.source.mkdir(parents=True)
        (self.source / "SKILL.md").write_text("current")
        manifest = self.root / ".claude-plugin/marketplace.json"
        manifest.parent.mkdir()
        manifest.write_text(json.dumps({"plugins": [{"name": "demo", "source": "./plugins/demo"}]}))
        self.link = self.links / "one"
        self.link.symlink_to(self.old / self.rel)
        self.git("init", "-q", "-b", "main")
        self.git(
            "remote",
            "add",
            "origin",
            "https://github.com/ExpertPartners/expert-partners-skills.git",
        )
        self.git("add", ".")
        self.git(
            "-c",
            "user.name=Test",
            "-c",
            "user.email=t@example.invalid",
            "commit",
            "--no-gpg-sign",
            "-qm",
            "published",
        )
        self.head = self.git("rev-parse", "HEAD")
        self.git("update-ref", "refs/remotes/origin/main", self.head)

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.root), *args], text=True).strip()

    def test_repair_live_and_broken_links_and_repeat(self):
        other = self.links / "other"
        other.symlink_to(self.home / "someone-else")
        local = self.links / "local"
        local.mkdir()
        for live in (False, True):
            if live:
                self.link.unlink()
                (self.old / self.rel).mkdir(parents=True)
                self.link.symlink_to(self.old / self.rel)
            self.assertEqual(repair(self.root, self.home, self.head), ["one"])
            self.assertTrue(self.link.samefile(self.source))
            self.assertEqual(repair(self.root, self.home, self.head), [])
            self.assertEqual(os.readlink(other), str(self.home / "someone-else"))
            self.assertTrue(local.is_dir())

    def test_unmanaged_or_absent_stays_untouched(self):
        self.link.unlink()
        self.link.mkdir()
        self.assertEqual(repair(self.root, self.home, self.head), [])
        self.assertTrue(self.link.is_dir())
        self.assertEqual(repair(self.root, self.home / "other", self.head), [])

    def test_dirty_wrong_commit_and_unknown_target_stop_before_writing(self):
        with self.assertRaises(ValueError):
            repair(self.root, self.home, "other")
        (self.source / "SKILL.md").write_text("edited")
        with self.assertRaises(ValueError):
            repair(self.root, self.home, self.head)
        self.git("restore", "plugins")
        (self.links / "two").symlink_to(self.old / self.rel)
        with self.assertRaises(ValueError):
            repair(self.root, self.home, self.head)
        self.assertEqual(os.readlink(self.link), str(self.old / self.rel))

    def test_wrong_source_fails_closed(self):
        with self.assertRaises(ValueError):
            repair(self.old, self.home, self.head)
        self.git("remote", "set-url", "origin", "other")
        with self.assertRaises(ValueError):
            repair(self.root, self.home, self.head)
