import hashlib
import importlib.util
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock
from test_local_sync import Machine


HERE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "compatibility_source", HERE / "compatibility-source.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class CompatibilitySource(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.fixture = Machine(temporary.name)
        self.home = Path(temporary.name).resolve()
        self.root = self.home / ".claude/plugins/marketplaces/expert-partners"
        self.old = self.home / ".agents/skills/expert-partners-skills"
        self.root.mkdir(parents=True)
        self.git(self.root, "init", "-q", "-b", "main")
        self.git(
            self.root,
            "remote",
            "add",
            "origin",
            "https://github.com/ExpertPartners/expert-partners-skills.git",
        )
        self.doctrine = Path("plugins/operating-doctrine/skills/operating-doctrine/SKILL.md")
        (self.root / self.doctrine).parent.mkdir(parents=True)
        (self.root / self.doctrine).write_text("old doctrine\n")
        plugin = self.root / "plugins/operating-doctrine/.claude-plugin/plugin.json"
        plugin.parent.mkdir()
        plugin.write_text(json.dumps({"version": "1.0.0"}))
        marketplace = self.root / ".claude-plugin/marketplace.json"
        marketplace.parent.mkdir()
        marketplace.write_text(
            json.dumps({"plugins": [{"name": "operating-doctrine", "version": "1.0.0"}]})
        )
        (self.root / ".gitignore").write_text("ignored\n")
        self.commit("initial published source")
        self.before = self.git(self.root, "rev-parse", "HEAD")
        self.old.parent.mkdir(parents=True)
        self.git(self.home, "clone", "-q", str(self.root), str(self.old))
        self.git(
            self.old,
            "remote",
            "set-url",
            "origin",
            "https://github.com/ExpertPartners/expert-partners-skills.git",
        )
        (self.root / self.doctrine).write_text("released doctrine with current clause\n")
        self.commit("current published source")
        self.head = self.git(self.root, "rev-parse", "HEAD")
        self.git(self.root, "update-ref", "refs/remotes/origin/main", self.head)
        self.real_git = module.git

    def git(self, root, *args):
        return subprocess.check_output(
            ["git", "-C", str(root), *args],
            stderr=subprocess.PIPE,
            text=True,
            env=self.fixture.git_env,
        ).strip()

    def commit(self, message):
        self.git(self.root, "add", ".")
        self.git(self.root, "commit", "-qm", message)

    def reconcile(self):
        def local_fetch(root, *args):
            if root == self.old and args[:1] == ("fetch",):
                return self.git(root, "fetch", "--quiet", "--no-tags", str(self.root), args[-1])
            return self.real_git(root, *args)

        with mock.patch.object(module, "git", side_effect=local_fetch):
            return module.reconcile(self.root, self.home, self.head)

    def trash(self, body=b"audited obsolete company procedure\n"):
        path = self.home / ".agents/skills/.trash/audited/canon-sync-protocol/SKILL.md"
        path.parent.mkdir(parents=True)
        path.write_bytes(body)
        return path

    def test_fast_forward_preserves_peer_worktree_personal_files_and_repeat(self):
        peer = self.home / "peer"
        self.git(self.old, "worktree", "add", "-qb", "peer", str(peer))
        (peer / "unfinished").write_text("peer work")
        personal = self.home / ".agents/skills/personal/SKILL.md"
        personal.parent.mkdir()
        personal.write_text("personal")
        settings = self.home / ".codex/config.toml"
        settings.parent.mkdir()
        settings.write_text("unchanged")
        before_peer = self.git(peer, "status", "--porcelain")
        result = self.reconcile()
        self.assertEqual(result["checkout"]["before"], self.before)
        self.assertEqual(self.git(self.old, "rev-parse", "HEAD"), self.head)
        self.assertEqual(self.git(peer, "rev-parse", "HEAD"), self.before)
        self.assertEqual(self.git(peer, "status", "--porcelain"), before_peer)
        self.assertEqual(personal.read_text(), "personal")
        self.assertEqual(settings.read_text(), "unchanged")
        self.assertEqual(self.reconcile()["checkout"]["before"], self.head)

    def test_existing_configured_source_location_is_supported(self):
        configured = self.home / "Developer/company skills"
        configured.parent.mkdir()
        self.root.rename(configured)
        self.root = configured
        self.assertEqual(self.reconcile()["checkout"]["after"], self.head)
        self.assertEqual(
            (self.old / self.doctrine).read_bytes(), (self.root / self.doctrine).read_bytes()
        )

    def test_company_origin_spellings_are_supported(self):
        for origin in (
            "https://github.com/ExpertPartners/expert-partners-skills",
            "https://github.com/ExpertPartners/expert-partners-skills.git/",
            "ssh://git@github.com/ExpertPartners/expert-partners-skills.git",
            "git@github.com:ExpertPartners/expert-partners-skills",
        ):
            with self.subTest(origin=origin):
                self.git(self.root, "remote", "set-url", "origin", origin)
                self.git(self.old, "remote", "set-url", "origin", origin)
                self.assertEqual(self.reconcile()["checkout"]["after"], self.head)

    def test_shallow_source_does_not_need_compatibility_history(self):
        original = self.home / "history"
        self.root.rename(original)
        self.git(self.home, "clone", "-q", "--depth=1", original.as_uri(), str(self.root))
        self.git(
            self.root,
            "remote",
            "set-url",
            "origin",
            "https://github.com/ExpertPartners/expert-partners-skills.git",
        )
        with self.assertRaises(subprocess.SubprocessError):
            self.git(self.root, "cat-file", "-e", self.before)
        self.assertEqual(self.reconcile()["checkout"]["after"], self.head)

    def test_company_origin_lookalikes_are_rejected(self):
        for origin in (
            "https://github.com.evil.example/ExpertPartners/expert-partners-skills.git",
            "https://example.com/ExpertPartners/expert-partners-skills.git",
            "https://github.com/Other/expert-partners-skills.git",
        ):
            with self.subTest(origin=origin):
                self.git(self.root, "remote", "set-url", "origin", origin)
                with self.assertRaisesRegex(ValueError, "unexpected source origin"):
                    self.reconcile()
                self.assertEqual(self.git(self.old, "rev-parse", "HEAD"), self.before)

    def test_dirty_untracked_wrong_branch_origin_symlink_and_divergence_refuse(self):
        cases = ("dirty", "untracked", "branch", "origin", "divergence", "symlink")
        for case in cases:
            with self.subTest(case=case):
                if case == "dirty":
                    target = self.old / self.doctrine
                    target.write_text("personal edit")
                elif case == "untracked":
                    target = self.old / "unfinished"
                    target.write_text("work")
                elif case == "branch":
                    self.git(self.old, "checkout", "-qb", "local")
                elif case == "origin":
                    self.git(self.old, "remote", "set-url", "origin", "other")
                elif case == "divergence":
                    (self.old / "local").write_text("work")
                    self.git(self.old, "add", ".")
                    self.git(self.old, "commit", "-qm", "local unpublished work")
                elif case == "symlink":
                    moved = self.home / "preserved"
                    self.old.rename(moved)
                    self.old.symlink_to(moved)
                before = self.git(self.old, "rev-parse", "HEAD")
                with self.assertRaises((ValueError, subprocess.SubprocessError)):
                    self.reconcile()
                self.assertEqual(self.git(self.old, "rev-parse", "HEAD"), before)
                if case in {"dirty", "untracked"}:
                    self.assertTrue(target.exists())
                # Each refusal case starts again from the untouched original fixture.
                if self.old.is_symlink():
                    self.old.unlink()
                else:
                    shutil.rmtree(self.old)
                self.git(self.home, "clone", "-q", str(self.root), str(self.old))
                self.git(self.old, "checkout", "-q", "-B", "main", self.before)
                self.git(
                    self.old,
                    "remote",
                    "set-url",
                    "origin",
                    "https://github.com/ExpertPartners/expert-partners-skills.git",
                )

    def test_unrelated_ignored_work_is_preserved_and_collision_refuses(self):
        ignored = self.old / "ignored"
        ignored.write_text("private work")
        self.reconcile()
        self.assertEqual(ignored.read_text(), "private work")
        (self.root / "ignored").write_text("new tracked file")
        self.git(self.root, "add", "-f", "ignored")
        self.git(self.root, "commit", "-qm", "publish tracked file")
        self.head = self.git(self.root, "rev-parse", "HEAD")
        self.git(self.root, "update-ref", "refs/remotes/origin/main", self.head)
        before = self.git(self.old, "rev-parse", "HEAD")
        with self.assertRaises(subprocess.SubprocessError):
            self.reconcile()
        self.assertEqual(self.git(self.old, "rev-parse", "HEAD"), before)
        self.assertEqual(ignored.read_text(), "private work")

    def test_exact_fingerprint_archive_has_durable_restore_and_repeat(self):
        path = self.trash()
        data = path.read_bytes()
        with mock.patch.object(module, "RETIRED_CANON_SHA256", hashlib.sha256(data).hexdigest()):
            result = self.reconcile()
        backup = result["backups"][0]
        self.assertFalse(path.exists())
        self.assertEqual(Path(backup["archive"]).read_bytes(), data)
        self.assertEqual(json.loads(Path(backup["manifest"]).read_text()), backup)
        self.assertEqual(self.reconcile()["retired"], [])
        self.assertTrue(Path(backup["manifest"]).is_file())
        legacy = runpy.run_path(str(HERE / "legacy-skills.py"))
        legacy["restore_archive"](backup)
        self.assertEqual(path.read_bytes(), data)

    def test_unknown_modified_and_symlink_trash_stay_untouched(self):
        path = self.trash(b"personal modified procedure")
        result = self.reconcile()
        self.assertEqual(result["state"], "attention")
        self.assertEqual(path.read_bytes(), b"personal modified procedure")
        path.unlink()
        target = self.home / "personal"
        target.write_text("private")
        path.symlink_to(target)
        self.assertEqual(self.reconcile()["state"], "attention")
        self.assertTrue(path.is_symlink())
        self.assertEqual(target.read_text(), "private")

    def test_published_source_validation_precedes_mutation(self):
        for case in ("commit", "dirty", "symlink"):
            with self.subTest(case=case):
                original = (self.root / self.doctrine).read_bytes()
                if case == "commit":
                    self.head = self.before
                elif case == "dirty":
                    (self.root / self.doctrine).write_text("unpublished")
                else:
                    (self.root / self.doctrine).unlink()
                    (self.root / self.doctrine).symlink_to(self.old / self.doctrine)
                with self.assertRaises(ValueError):
                    self.reconcile()
                self.assertEqual(self.git(self.old, "rev-parse", "HEAD"), self.before)
                if (self.root / self.doctrine).is_symlink():
                    (self.root / self.doctrine).unlink()
                (self.root / self.doctrine).write_bytes(original)
                self.head = self.git(self.root, "rev-parse", "HEAD")

    def test_absence_does_not_create_enrollment(self):
        shutil.rmtree(self.old)
        self.assertEqual(self.reconcile()["state"], "not_present")
        self.assertFalse(self.old.exists())


if __name__ == "__main__":
    unittest.main()
