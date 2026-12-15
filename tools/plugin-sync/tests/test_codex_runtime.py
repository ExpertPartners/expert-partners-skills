"""Offline packaging only. No live plugin or credential access."""

import importlib.util
import io
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "runtime", Path(__file__).resolve().parents[1] / "codex_runtime.py"
)
pkg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pkg)


class Runtime(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.commit = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=pkg.ROOT, text=True
        ).strip()
        cls.files = pkg.snapshot(cls.commit)
        cls.runtime, cls.guide = pkg.split(cls.files)

    def test_unrelated_release_changes_only_guidance(self):
        files = self.files.copy()
        for path in (
            "CHANGELOG.md",
            "skills/factory-operator/reference/factory-connection.md",
            "skills/build-standard/SKILL.md",
        ):
            mode, data = files[path]
            files[path] = (mode, data + b"\n")
        meta = json.loads(files[pkg.CLAUDE][1])
        meta["version"] = "90.91.92"
        files[pkg.CLAUDE] = (0o644, pkg.encode(meta))
        runtime, guidance = pkg.split(files)
        self.assertEqual(pkg.archive(runtime), pkg.archive(self.runtime))
        self.assertNotEqual(pkg.archive(guidance), pkg.archive(self.guide))
        self.assertEqual(json.loads(guidance[pkg.MANIFEST][1])["version"], meta["version"])

    def test_complete_disjoint_skills_and_unchanged_hooks(self):
        self.assertEqual(set(self.runtime) & set(self.guide), {pkg.MANIFEST})
        self.assertEqual(
            (set(self.runtime) | set(self.guide)) - {pkg.MANIFEST},
            set(self.files) - {pkg.CLAUDE, "CHANGELOG.md"},
        )
        self.assertTrue(all(p.startswith("skills/") or p == pkg.MANIFEST for p in self.guide))
        for path, value in self.files.items():
            if path.startswith("hooks/") or any(path.startswith(f"skills/{s}/") for s in pkg.BOUND):
                self.assertEqual(self.runtime[path], value)
        for files in (self.runtime, self.guide):
            with tarfile.open(fileobj=io.BytesIO(pkg.archive(files))) as bundle:
                self.assertEqual(sorted(files), bundle.getnames())
                for member in bundle:
                    self.assertTrue(member.isfile())
                    self.assertEqual(
                        (member.mode, bundle.extractfile(member).read()), files[member.name]
                    )
        self.assertEqual(json.loads(self.runtime[pkg.MANIFEST][1])["name"], "operating-doctrine")

    def test_every_runtime_byte_and_mode_matters(self):
        original = pkg.digest(self.runtime)
        for path, (mode, data) in self.runtime.items():
            with self.subTest(path=path):
                self.assertNotEqual(
                    original, pkg.digest({**self.runtime, path: (mode, data + b"\n")})
                )
                self.assertNotEqual(
                    original, pkg.digest({**self.runtime, path: (mode ^ 0o111, data)})
                )

    def test_drift_requires_review_before_output(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(pkg, "EXPECTED", pkg.digest(self.runtime)),
        ):
            out = Path(tmp) / "pair"
            for name in [
                "hooks/standing_yes.py",
                "hooks/hooks.json",
                "skills/document-formatting-standard/scripts/format_native_doc.py",
                "skills/browser-automation/scripts/new.py",
                "skills/deliverable-link/SKILL.md",
            ]:
                changed = {**self.files, name: (0o644, b"changed")}
                with self.subTest(name=name), patch.object(pkg, "snapshot", return_value=changed):
                    self.assertFalse(pkg.build(self.commit)["runtime_matches"])
                    with self.assertRaisesRegex(ValueError, "Runtime drift"):
                        pkg.build(self.commit, out)
                    self.assertFalse(out.exists())

    def test_loading_or_path_changes_fail_closed(self):
        with self.assertRaises(ValueError):
            pkg.snapshot("HEAD")
        meta = json.loads(self.files[pkg.CLAUDE][1])
        for path, mode, data in [
            ("hooks/escape", 0o120000, b"../../other"),
            ("hooks/../other", 0o644, b""),
            ("skills/browser-automation/skill.md", 0o644, b"duplicate"),
            ("unknown.json", 0o644, b"{}"),
            ("skills/new/doc.md", 0o644, b""),
            (pkg.CLAUDE, 0o644, pkg.encode({**meta, "hooks": "./other"})),
        ]:
            with self.subTest(path=path), self.assertRaises(ValueError):
                pkg.split({**self.files, path: (mode, data)})
        for path in [
            "hooks/hooks.json",
            "skills/browser-automation/scripts/browser_window_cleanup.py",
            "skills/document-formatting-standard/SKILL.md",
            "skills/deliverable-link/SKILL.md",
        ]:
            with self.subTest(path=path), self.assertRaises(ValueError):
                pkg.split({p: v for p, v in self.files.items() if p != path})

    def test_pair_rejects_mixed_missing_extra_and_symlink(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(pkg, "EXPECTED", pkg.digest(self.runtime)),
        ):
            out = Path(tmp) / "pair"
            expected = pkg.build(self.commit, out)
            self.assertEqual(expected, pkg.build(self.commit, out, verify=True))
            with self.assertRaises(FileExistsError):
                pkg.build(self.commit, out)
            for path in list(out.iterdir()):
                original = path.read_bytes()
                path.write_bytes(original + b"\n")
                with self.assertRaises(ValueError):
                    pkg.build(self.commit, out, verify=True)
                path.write_bytes(original)
            extra = out / "legacy.tar"
            extra.touch()
            with self.assertRaises(ValueError):
                pkg.build(self.commit, out, verify=True)
            extra.unlink()
            receipt = out / "receipt.json"
            copy = receipt.rename(out.parent / "receipt.json")
            with self.assertRaises(ValueError):
                pkg.build(self.commit, out, verify=True)
            receipt.symlink_to(copy)
            with self.assertRaises(ValueError):
                pkg.build(self.commit, out, verify=True)
