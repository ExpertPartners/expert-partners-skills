"""Offline packaging only. No live plugin or credential access."""

import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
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

    def test_complete_disjoint_skills_and_exact_import_changes(self):
        self.assertEqual(set(self.runtime) & set(self.guide), {pkg.MANIFEST})
        self.assertEqual(
            (set(self.runtime) | set(self.guide)) - {pkg.MANIFEST},
            set(self.files) - {pkg.CLAUDE, "CHANGELOG.md"},
        )
        self.assertTrue(all(p.startswith("skills/") or p == pkg.MANIFEST for p in self.guide))
        for path, value in self.files.items():
            if path.startswith("hooks/") or any(path.startswith(f"skills/{s}/") for s in pkg.BOUND):
                mode, body = self.runtime[path]
                if path in pkg.IMPORTERS:
                    self.assertEqual(body.count(pkg.LOAD_IN_MEMORY), 1)
                    body = body.replace(pkg.LOAD_IN_MEMORY, pkg.LOAD)
                self.assertEqual((mode, body), value)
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
                changed = {
                    **self.files,
                    name: (0o644, self.files.get(name, (0, b""))[1] + b"\n# changed\n"),
                }
                with self.subTest(name=name), patch.object(pkg, "snapshot", return_value=changed):
                    self.assertFalse(pkg.build(self.commit)["runtime_matches"])
                    with self.assertRaisesRegex(ValueError, "Runtime drift"):
                        pkg.build(self.commit, out)
                    self.assertFalse(out.exists())

    def test_loading_or_path_changes_fail_closed(self):
        for path in pkg.IMPORTERS:
            with self.assertRaisesRegex(ValueError, "Runtime drift"):
                pkg.split({**self.files, path: (0o644, b"new importer")})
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


def materialize(root, files):
    for path, (mode, body) in files.items():
        dest = root / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(body)
        dest.chmod(mode)


class Delivery(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location(
            "local_sync", Path(__file__).with_name("test_local_sync.py")
        )
        ls = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ls)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        m = self.m = ls.Machine(tmp.name)
        commit = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=pkg.ROOT, text=True
        ).strip()
        files = pkg.snapshot(commit)
        runtime, guide = pkg.split(files)
        self.assertEqual(pkg.digest(runtime), pkg.EXPECTED)
        overlay, versions = pkg.overlay(commit, runtime, guide)
        self.versions = versions
        self.assertEqual(
            len(versions),
            len(json.loads((pkg.ROOT / ".claude-plugin/marketplace.json").read_text())["plugins"])
            + 1,
        )
        self.native = m.home / ".codex/.tmp/marketplaces" / pkg.PRIMARY
        self.cache = m.home / ".codex/plugins/cache" / pkg.PRIMARY
        materialize(m.seed / pkg.PREFIX, files)
        materialize(m.seed, overlay)
        materialize(self.native, overlay)
        materialize(self.cache / pkg.NAME / pkg.VERSION, runtime)
        previous = guide.copy()
        previous[pkg.MANIFEST] = (
            0o644,
            pkg.encode({**json.loads(guide[pkg.MANIFEST][1]), "version": "0.1.0"}),
        )
        materialize(self.cache / pkg.COMPANION / "0.1.0", previous)
        self.current = self.cache / pkg.COMPANION / versions[pkg.COMPANION]
        materialize(self.current, guide)
        (m.seed / "tools/plugin-sync/codex_runtime.py").write_bytes(Path(pkg.__file__).read_bytes())
        legacy = {n: v for n, v in versions.items() if n != pkg.COMPANION}
        legacy[pkg.NAME] = versions[pkg.COMPANION]
        m.publish(legacy)
        m.catalog.write_text(json.dumps(versions))
        self.initial = {n: (v, True) for n, v in versions.items()}
        self.initial[pkg.COMPANION] = ("0.1.0", True)
        m.set_installed(self.initial)
        # One extra inventory in the existing offline CLI stub. No desktop launch.
        workspace = """
    if args[2:4] == ["--marketplace", "workspace-directory"]:
        print(os.environ["WORKSPACE_JSON"])
        sys.exit(0)
"""
        ls.write_exe(
            m.bin / "codex",
            ls.STUB.replace('    if "list" in fail:', workspace + '    if "list" in fail:'),
        )
        self.row = {
            "name": pkg.NAME,
            "marketplaceName": pkg.WORKSPACE,
            "pluginId": pkg.NAME + "@" + pkg.WORKSPACE,
            "version": "3.24.16",
            "enabled": False,
            "installed": True,
        }

    def sync(self, rows=None):
        r = self.m.sync(
            "codex", WORKSPACE_JSON=json.dumps({"installed": [self.row] if rows is None else rows})
        )
        calls = [row["args"] for row in self.m.take_calls()]
        adds = [args[2] for args in calls if args[:2] == ["plugin", "add"]]
        return r.returncode, adds, self.m.log("codex")[-490:]

    def test_catalog_identity_includes_modes_and_rejects_links(self):
        head = self.m.head()
        source = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=pkg.ROOT, text=True
        ).strip()
        runtime, guidance = pkg.split(pkg.snapshot(source))
        overlay, _ = pkg.overlay(source, runtime, guidance)
        pkg.verify_catalog(self.native, overlay)
        hook = self.native / pkg.PAIR / pkg.NAME / "hooks/native_save.py"
        hook.chmod(0o755)
        with self.assertRaisesRegex(ValueError, "drift"):
            pkg.verify_catalog(self.native, overlay)
        moved = hook.rename(self.m.root / "other-hook")
        moved.chmod(0o644)
        hook.symlink_to(moved)
        with self.assertRaisesRegex(ValueError, "Indirect"):
            pkg.verify_catalog(self.native, overlay)
        catalog = self.native / pkg.CATALOG
        prior = catalog.rename(self.m.root / "other-catalog")
        catalog.symlink_to(prior)
        with self.assertRaisesRegex(ValueError, "Indirect"):
            pkg.verify_catalog(self.native, overlay)
        self.assertEqual(self.m.head(), head)

    def test_pair_requires_exact_bytes_and_unchanged_ownership(self):
        source = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=pkg.ROOT, text=True
        ).strip()
        runtime, guidance = pkg.split(pkg.snapshot(source))

        def status(members, *, final=True, workspace=None):
            rows = [
                {
                    **self.row,
                    "marketplaceName": pkg.PRIMARY,
                    "name": name,
                    "pluginId": name + "@" + pkg.PRIMARY,
                    "version": version,
                    "enabled": True,
                }
                for name, version in members.items()
            ]
            return pkg.check_pair(
                json.dumps({"installed": rows}),
                json.dumps({"installed": [self.row] if workspace is None else workspace}),
                self.cache.parent,
                runtime,
                guidance,
                final=final,
            )

        current = {name: self.versions[name] for name in (pkg.NAME, pkg.COMPANION)}
        previous = {**current, pkg.COMPANION: "0.1.0"}
        self.assertEqual(status(current), current)
        self.assertEqual(status(previous, final=False), previous)
        with self.assertRaisesRegex(ValueError, "Incomplete refresh"):
            status(previous)
        for workspace in ([], [self.row, self.row], [{**self.row, "enabled": True}], {}):
            with self.subTest(workspace=workspace), self.assertRaises(ValueError):
                status(current, workspace=workspace)
        with self.assertRaisesRegex(ValueError, "partial"):
            status({pkg.NAME: pkg.VERSION})
        materialize(
            self.cache / pkg.COMPANION / "0.1.0", {"skills/extra/SKILL.md": (0o644, b"extra")}
        )
        with self.assertRaisesRegex(ValueError, "ownership"):
            status(previous, final=False)
        (self.current / pkg.MANIFEST).write_text("{}")
        with self.assertRaisesRegex(ValueError, "Guidance bytes"):
            status(current)
        (self.cache / pkg.NAME / pkg.VERSION / "hooks/native_save.py").write_bytes(b"altered")
        with self.assertRaisesRegex(ValueError, "runtime differs"):
            status(current)

    def test_native_precedence_and_guidance_only_update(self):
        # The child ignores PYTHONDONTWRITEBYTECODE and does not use -B.
        root = self.cache / pkg.NAME / pkg.VERSION
        runner = """import runpy, sys
assert not sys.dont_write_bytecode
hook = runpy.run_path("hooks/native_save.py")
formatter = hook["formatter_module"]()
assert not sys.dont_write_bytecode
assert formatter.native_hook().SKILLS == hook["SKILLS"]
assert not sys.dont_write_bytecode
"""
        subprocess.run([sys.executable, "-I", "-c", runner], cwd=root, check=True)
        self.assertEqual(list(root.rglob("__pycache__")), [])
        code, adds, log = self.sync()
        self.assertEqual(code, 0, log)
        self.assertEqual(adds, [pkg.COMPANION + "@" + pkg.PRIMARY])
        rec = self.m.receipt("codex-delivery.json")
        self.assertEqual(rec["plugins"][pkg.NAME]["installed"], pkg.VERSION)
        self.assertEqual(rec["plugins"][pkg.COMPANION]["installed"], self.versions[pkg.COMPANION])
        # Same commit, stale success receipt. An enabled second source must still stop it.
        self.assertEqual(self.sync([{**self.row, "enabled": True}])[:2], (1, []))
        materialize(root, {"hooks/__pycache__/extra.pyc": (0o644, b"unexpected")})
        self.assertEqual(self.sync()[:2], (1, []))

    def test_missing_unknown_and_duplicate_workspace_stop_before_add(self):
        for rows in (
            [],
            [self.row, self.row],
            [{**self.row, "enabled": None}],
            [{**self.row, "enabled": True}],
        ):
            with self.subTest(rows=rows):
                code, adds, log = self.sync(rows)
                self.assertEqual((code, adds), (1, []), log)
                self.assertIn("split preflight", log)

    def test_no_partial_conversion_downgrade_or_disabled_install(self):
        for changes in (
            {pkg.NAME: ("3.25.0", True)},
            {pkg.NAME: (pkg.VERSION, False)},
            {pkg.COMPANION: ("0.1.0", False)},
            {pkg.COMPANION: ("80.0.0", True)},
            {pkg.COMPANION: None},
        ):
            self.m.set_installed({n: v for n, v in {**self.initial, **changes}.items() if v})
            with self.subTest(changes=changes):
                code, adds, log = self.sync()
                self.assertEqual((code, adds), (1, []), log)

    def test_wrong_marketplace_bytes_stop_before_add(self):
        (self.native / pkg.CATALOG).write_text("{}")
        code, adds, log = self.sync()
        self.assertEqual((code, adds), (1, []), log)
        self.assertIn("split marketplace check", log)

    def test_receipt_does_not_accept_version_only(self):
        (self.current / "extra").write_text("unexpected")
        code, adds, log = self.sync()
        self.assertEqual((code, adds), (1, [pkg.COMPANION + "@" + pkg.PRIMARY]), log)
        self.assertIn("split readback", log)
        self.assertEqual(self.m.receipt("codex-delivery.json")["status"], "failed")
