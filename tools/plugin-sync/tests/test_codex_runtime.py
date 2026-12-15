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
                "skills/ember-browser-routing/SKILL.md",
                "hooks/hooks.json",
                "skills/document-formatting-standard/scripts/format_native_doc.py",
                "skills/browser-automation/scripts/new.py",
                "skills/deliverable-link/SKILL.md",
            ]:
                changed = {
                    **self.files,
                    name: (0o644, self.files.get(name, (0, b""))[1] + b"\n"),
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

    def test_real_closure_and_namespace_resolution(self):
        self.assertEqual(pkg.EXPECTED, pkg.digest(self.runtime))
        slots = pkg.hook_slots(self.runtime)
        self.assertIn(
            ("sessionStart", "", 5, 'python3 "${CLAUDE_PLUGIN_ROOT}/hooks/standing_yes.py"'), slots
        )
        owners = pkg.qualified_names(self.runtime, self.guide)
        self.assertEqual(len(owners), len(set(owners.values())))
        self.assertGreater(len(owners), len(pkg.BOUND))
        for key, owner in owners.items():
            tag = key.split(":")[1]
            self.assertEqual(owner, (pkg.NAME if tag in pkg.BOUND else pkg.COMPANION) + ":" + tag)
        self.assertIn("skills/ember-browser-routing/SKILL.md", self.runtime)
        path = "skills/factory-operator/SKILL.md"
        files = {
            **self.files,
            path: (0o644, self.files[path][1] + b"\noperating-doctrine:build-standard\n"),
        }
        runtime, guide = pkg.split(files)
        self.assertEqual(runtime, self.runtime)
        self.assertIn(b"operating-doctrine-guidance:build-standard", guide[path][1])
        for text in (b"operating-doctrine:missing", b"[broken](../missing/SKILL.md)"):
            with self.assertRaises(ValueError):
                pkg.split({**self.files, path: (0o644, text)})
        cfg = json.loads(self.runtime["hooks/hooks.json"][1])
        group = cfg["hooks"]["SessionStart"][0]
        for wrong in ("duplicate", "external"):
            if wrong == "duplicate":
                group["hooks"].append(group["hooks"][0])
            else:
                group["hooks"] = [{**group["hooks"][0], "command": "python3 /tmp/external.py"}]
            with self.assertRaises(ValueError):
                pkg.split({**self.files, "hooks/hooks.json": (0o644, pkg.encode(cfg))})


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
        self.runtime, self.guide = runtime, guide
        (m.seed / "tools/plugin-sync/codex_runtime.py").write_bytes(Path(pkg.__file__).read_bytes())
        legacy = {n: v for n, v in versions.items() if n != pkg.COMPANION}
        legacy[pkg.NAME] = versions[pkg.COMPANION]
        for name, version in legacy.items():
            if name != pkg.NAME:
                materialize(
                    m.seed / "plugins" / name,
                    {pkg.CLAUDE: (0o644, pkg.encode({"name": name, "version": version}))},
                )

        before = files.copy()
        before[pkg.CLAUDE] = (
            0o644,
            pkg.encode({**json.loads(files[pkg.CLAUDE][1]), "version": "0.1.0"}),
        )
        path = "skills/factory-operator/SKILL.md"
        before[path] = (0o644, files[path][1] + b"\nPrevious guidance\n")
        old_runtime, previous = pkg.split(before)
        self.assertEqual(old_runtime, runtime)
        self.assertNotEqual(previous[path], guide[path])
        materialize(m.seed / pkg.PREFIX, before)
        # Seed a first candidate, then use the same native projection on the next
        # release. Both commits are local to a disposable Git repository.
        self.git = lambda *args: ls.sh("git", *args, cwd=m.seed, env=m.git_env).stdout.strip()
        m.publish({**legacy, pkg.NAME: "0.1.0"})
        with patch.object(pkg, "ROOT", m.seed):
            old, _ = pkg.overlay(self.git("rev-parse", "HEAD"), old_runtime, previous)
        materialize(m.seed, old)
        self.first = m.publish({**legacy, pkg.NAME: "0.1.0"})
        materialize(m.seed / pkg.PREFIX, files)
        materialize(m.seed, overlay)
        self.last = m.publish(legacy)
        materialize(self.native, overlay)
        materialize(self.cache / pkg.NAME / pkg.VERSION, runtime)
        materialize(self.cache / pkg.COMPANION / "0.1.0", previous)
        self.current = self.cache / pkg.COMPANION / versions[pkg.COMPANION]
        m.catalog.write_text(json.dumps(versions))
        self.initial = {n: (v, True) for n, v in versions.items()}
        self.initial[pkg.COMPANION] = ("0.1.0", True)
        m.set_installed(self.initial)
        self.skills = []
        for name in pkg.qualified_names(runtime, guide).values():
            member, tag = name.split(":")
            self.skills.append(
                {
                    "name": name,
                    "enabled": True,
                    "pluginId": member + "@" + pkg.PRIMARY,
                    "path": str(self.cache / member / "__VERSION__" / "skills" / tag / "SKILL.md"),
                }
            )
        self.hooks = []
        source = self.cache / pkg.NAME / pkg.VERSION / "hooks/hooks.json"
        for i, (event, matcher, timeout, command) in enumerate(pkg.hook_slots(runtime)):
            self.hooks.append(
                {
                    "eventName": event,
                    "matcher": matcher or None,
                    "timeoutSec": timeout,
                    "command": command,
                    "handlerType": "command",
                    "currentHash": str(i),
                    "key": "key-" + str(i),
                    "source": "plugin",
                    "sourcePath": str(source),
                    "pluginId": pkg.NAME + "@" + pkg.PRIMARY,
                    "trustStatus": "trusted",
                    "enabled": True,
                    "isManaged": False,
                }
            )
        # The stub reads the selected native source on add. It cannot see a live cache.
        workspace = """
    if args[2:4] == ["--marketplace", "workspace-directory"]:
        print(os.environ["WORKSPACE_JSON"])
        sys.exit(0)
"""
        listing = """
        for item in json.loads(os.environ["NATIVE_SKILLS"]):
            member = item["pluginId"].split("@")[0]
            version = state["installed"][member]["version"]
            item["path"] = item["path"].replace("__VERSION__",version)
            rows.append(item)
"""
        hooks = """
        elif method == "hooks/list":
            items=json.loads(os.environ["NATIVE_HOOKS"])
            if os.environ.get("HASH_MOVED") and state.get("added"):
                items[-1]["currentHash"] = "changed"
            result = {"data":[{"cwd":home,"errors":[],"warnings":[],"hooks":items}]}
"""
        deliver = """
    if tool == "codex" and args[1] == "add":
        native=os.environ["NATIVE_ROOT"]
        catalog=json.load(open(os.path.join(native,".agents/plugins/marketplace.json")))
        source=next(p["source"]["path"] for p in catalog["plugins"] if p["name"] == name)
        version=json.load(open(os.path.join(native,source,".codex-plugin/plugin.json")))["version"]
        assert version == state["catalog"][name]
        target=os.path.join(os.environ["NATIVE_CACHE"],name,version)
        shutil.copytree(os.path.join(native,source),target)
        if os.environ.get("BAD_COPY"):
            open(os.path.join(target,"extra"),"w").close()
        state["added"]=True
"""
        stub = ls.STUB.replace('    if "list" in fail:', workspace + '    if "list" in fail:')
        stub = stub.replace(
            '        for s in state.get("codex_plugin_skills"',
            listing + '        for s in state.get("codex_plugin_skills"',
        )
        stub = stub.replace(
            '        elif method == "skills/list":', hooks + '        elif method == "skills/list":'
        )
        stub = stub.replace(
            '    old = state["installed"]', deliver + '    old = state["installed"]'
        )
        ls.write_exe(m.bin / "codex", stub)
        self.row = {
            "name": pkg.NAME,
            "marketplaceName": pkg.WORKSPACE,
            "pluginId": pkg.NAME + "@" + pkg.WORKSPACE,
            "version": pkg.VERSION,
            "enabled": False,
            "installed": True,
        }

        self.workspace = [
            self.row,
            {
                **self.row,
                "name": pkg.COMPANION,
                "pluginId": pkg.COMPANION + "@" + pkg.WORKSPACE,
                "version": versions[pkg.COMPANION],
            },
        ]

    def sync(self, rows=None, **options):
        r = self.m.sync(
            "codex",
            NATIVE_ROOT=str(self.native),
            NATIVE_CACHE=str(self.cache),
            NATIVE_SKILLS=json.dumps(self.skills),
            NATIVE_HOOKS=json.dumps(self.hooks),
            **options,
            WORKSPACE_JSON=json.dumps({"installed": self.workspace if rows is None else rows}),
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
            with patch.object(pkg, "ROOT", self.m.seed):
                return pkg.check_pair(
                    json.dumps({"installed": rows}),
                    json.dumps({"installed": self.workspace if workspace is None else workspace}),
                    self.cache.parent,
                    runtime,
                    guidance,
                    final=final,
                    revision=self.last,
                )

        current = {name: self.versions[name] for name in (pkg.NAME, pkg.COMPANION)}
        previous = {**current, pkg.COMPANION: "0.1.0"}
        materialize(self.current, guidance)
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
        self.assertFalse(self.current.exists())
        code, adds, log = self.sync()
        self.assertEqual(code, 0, log)
        self.assertEqual(pkg.regular_tree(self.current), self.guide)
        self.assertEqual(pkg.regular_tree(root), self.runtime)
        self.assertEqual(self.m.real_cli_runs(), "")
        self.assertEqual(adds, [pkg.COMPANION + "@" + pkg.PRIMARY])
        rec = self.m.receipt("codex-delivery.json")
        self.assertEqual(rec["plugins"][pkg.NAME]["installed"], pkg.VERSION)
        self.assertEqual(rec["native_handlers"], len(self.hooks))
        self.assertEqual(rec["qualified_skills"], pkg.qualified_names(self.runtime, self.guide))
        self.assertEqual(rec["plugins"][pkg.COMPANION]["installed"], self.versions[pkg.COMPANION])
        # Same commit, stale success receipt. An enabled second source must still stop it.
        self.assertEqual(self.sync([{**self.row, "enabled": True}])[:2], (1, []))
        materialize(root, {"hooks/__pycache__/extra.pyc": (0o644, b"unexpected")})
        self.assertEqual(self.sync()[:2], (1, []))

    def test_missing_unknown_and_duplicate_workspace_stop_before_add(self):
        for rows in (
            [],
            [self.row],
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
        code, adds, log = self.sync(BAD_COPY="1")
        self.assertEqual((code, adds), (1, [pkg.COMPANION + "@" + pkg.PRIMARY]), log)
        self.assertIn("split readback", log)
        self.assertEqual(self.m.receipt("codex-delivery.json")["status"], "failed")

    def test_effective_owners_require_native_commands_and_review(self):
        cwd = self.m.home
        members = {n: self.versions[n] for n in (pkg.NAME, pkg.COMPANION)}
        skills = [
            {**s, "path": s["path"].replace("__VERSION__", members[s["name"].split(":")[0]])}
            for s in self.skills
        ]

        def verify(items, hooks):
            return pkg.check_effective(
                {"data": [{"cwd": str(cwd), "errors": [], "skills": items}]},
                {"data": [{"cwd": str(cwd), "errors": [], "warnings": [], "hooks": hooks}]},
                cwd,
                self.cache.parent,
                members,
                self.runtime,
                self.guide,
            )

        self.assertEqual(len(verify(skills, self.hooks)), len(self.hooks))
        for invalid in (
            skills[:-1],
            skills + [skills[0]],
            skills + [{**skills[0], "pluginId": None}],
            [{**skills[0], "path": "/stale/SKILL.md"}] + skills[1:],
        ):
            with self.assertRaises(ValueError):
                verify(invalid, self.hooks)
        for invalid in (
            self.hooks[:-1],
            self.hooks + [self.hooks[0]],
            self.hooks + [{**self.hooks[0], "pluginId": pkg.NAME + "@" + pkg.WORKSPACE}],
            self.hooks + [{**self.hooks[0], "pluginId": None, "sourcePath": "/user/hooks.json"}],
        ):
            with self.assertRaises(ValueError):
                verify(skills, invalid)
        for change in (
            {"trustStatus": "modified"},
            {"trustStatus": "untrusted"},
            {"isManaged": True},
            {"command": self.hooks[0]["command"]},
            {"enabled": False},
            {"async": True},
        ):
            with self.subTest(change=change), self.assertRaises(ValueError):
                verify(skills, self.hooks[:-1] + [{**self.hooks[-1], **change}])
        self.hooks[-1]["trustStatus"] = "modified"
        self.assertEqual(self.sync()[:2], (1, []))
        self.assertEqual(self.m.installed()[pkg.COMPANION]["version"], "0.1.0")

    def test_same_names_with_stale_bytes_cannot_upgrade(self):
        old = self.cache / pkg.COMPANION / "0.1.0" / "skills/factory-operator/SKILL.md"
        old.write_bytes(old.read_bytes() + b"\n")
        code, adds, log = self.sync()
        self.assertEqual((code, adds), (1, []), log)
        self.assertIn("content cannot be proven", log)

    def test_hash_change_after_refresh_is_not_success(self):
        code, adds, log = self.sync(HASH_MOVED="1")
        self.assertEqual((code, adds), (1, [pkg.COMPANION + "@" + pkg.PRIMARY]), log)
        self.assertIn("hashes moved", log)
        receipt = self.m.receipt("codex-delivery.json")
        self.assertEqual(receipt["status"], "failed")
        self.assertIn("recovery", receipt)

    def test_same_commit_projection_and_normal_delivery(self):
        seed = self.m.seed
        market = ".claude-plugin/marketplace.json"
        with patch.object(pkg, "ROOT", seed):
            self.assertFalse(pkg.stage_release())
            with self.assertRaisesRegex(ValueError, "already exists"):
                pkg.stage_release(prepare=True)
            path = seed / pkg.PREFIX / "skills/factory-operator/SKILL.md"
            path.write_bytes(path.read_bytes() + b"\noperating-doctrine:build-standard\n")
            self.git("add", pkg.PREFIX)
            with self.assertRaisesRegex(ValueError, "newer"):
                pkg.stage_release()
            legacy = json.loads((seed / market).read_text())
            meta = json.loads((seed / pkg.PREFIX / pkg.CLAUDE).read_text())
            newer = meta["version"].split(".")
            newer[-1] = str(int(newer[-1]) + 1)
            version = meta["version"] = ".".join(newer)
            next(p for p in legacy["plugins"] if p["name"] == pkg.NAME)["version"] = version
            materialize(
                seed,
                {
                    market: (0o644, pkg.encode(legacy)),
                    pkg.PREFIX + pkg.CLAUDE: (0o644, pkg.encode(meta)),
                },
            )
            self.git("add", market, pkg.PREFIX)
            index = self.git("write-tree")
            self.assertTrue(pkg.stage_release())
            self.assertEqual(
                pkg.subtree(index, pkg.PREFIX), pkg.subtree(self.git("write-tree"), pkg.PREFIX)
            )
            self.assertEqual(pkg.git("show", ":" + market), pkg.encode(legacy))
            with self.assertRaisesRegex(ValueError, "outside the producer"):
                pkg.stage_release()
            self.git("commit", "-qm", "offline paired changeset")
            new = self.git("rev-parse", "HEAD")
            files = pkg.indexed(new)
            self.assertEqual(pkg.subtree(new, pkg.PAIR + "/" + pkg.NAME + "/"), self.runtime)
            ver = pkg.native_versions(new, files)
            self.assertEqual(ver, {**self.versions, pkg.COMPANION: version})
            self.assertEqual(files, pkg.overlay(new, *pkg.split(pkg.snapshot(new)))[0])
            self.git("push", "-q", str(self.m.origin), "main")
            self.m.catalog.write_text(json.dumps(ver))
            materialize(self.native, files)
        code, adds, log = self.sync()
        self.assertEqual((code, adds), (0, [pkg.COMPANION + "@" + pkg.PRIMARY]), log)
        self.assertEqual(self.m.receipt("codex-delivery.json")["commit"], new)
        self.assertEqual(pkg.regular_tree(self.cache / pkg.NAME / pkg.VERSION), self.runtime)
        delivered = pkg.regular_tree(self.cache / pkg.COMPANION / version)
        self.assertIn(
            b"operating-doctrine-guidance:build-standard",
            delivered["skills/factory-operator/SKILL.md"][1],
        )

    def test_initial_projection_no_live_catalog_and_no_runtime_overwrite(self):
        with patch.object(pkg, "ROOT", self.m.seed):
            # In this fake history the parent of the first pair is the complete legacy release.
            parent = self.git("rev-parse", self.first + "^")
            with tempfile.TemporaryDirectory() as tmp:
                candidate = Path(tmp) / "candidate"
                self.git("clone", "-q", "--no-checkout", str(self.m.seed), str(candidate))
                with patch.object(pkg, "ROOT", candidate):
                    pkg.git("checkout", "--quiet", "--detach", parent)
                    self.assertFalse(pkg.stage_release())
                    self.assertTrue(pkg.stage_release(prepare=True))
                    self.assertFalse((candidate / pkg.CATALOG).exists())
                    self.assertEqual(
                        pkg.indexed(self.git("rev-parse", self.first)),
                        pkg.indexed(pkg.git("write-tree").decode().strip()),
                    )
            hook = self.m.seed / pkg.PREFIX / "hooks/standing_yes.py"
            hook.write_bytes(hook.read_bytes() + b"\n")
            self.git("add", pkg.PREFIX)
            pinned = self.git("write-tree")
            with self.assertRaisesRegex(ValueError, "unreviewed runtime"):
                pkg.stage_release()
            self.assertEqual(self.git("write-tree"), pinned)

    def test_drift_judges_each_native_tree_and_keeps_other_clients_separate(self):
        spec = importlib.util.spec_from_file_location(
            "paired_drift", Path(__file__).resolve().parents[1] / "drift-check.py"
        )
        drift = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {spec.name: drift}):
            spec.loader.exec_module(drift)
        source = drift.GitSource(str(self.m.seed), "HEAD")
        home = str(self.m.home)

        def report():
            rows = [
                {
                    "name": n,
                    "version": v["version"],
                    "enabled": v["enabled"],
                    "marketplaceName": pkg.PRIMARY,
                }
                for n, v in self.m.installed().items()
            ]

            def runner(args, timeout=60):
                if args[0] == "stub" and args[1:3] == ["plugin", "list"]:
                    return 0, json.dumps({"installed": rows}), ""
                return 1, "", "offline"

            return drift.build_report(
                source, home, 1_800_000_000.0, {}, runner=runner, codex="stub", skip=set()
            ).report["surfaces"]

        before = report()
        self.assertEqual(before["codex"]["plugins"][pkg.NAME]["delivery"]["state"], "unverified")
        code, adds, log = self.sync()
        self.assertEqual((code, adds), (0, [pkg.COMPANION + "@" + pkg.PRIMARY]), log)
        after = report()
        for name in (pkg.NAME, pkg.COMPANION):
            row = after["codex"]["plugins"][name]
            self.assertEqual(row["delivery"]["state"], "delivered")
            self.assertEqual(row["runtime"]["state"], "unverified")
            self.assertEqual(row["supporting"]["publication"]["version"], self.versions[name])
        for surface in ("claude-code", "claude.ai", "chatgpt"):
            self.assertNotIn(pkg.COMPANION, after[surface]["plugins"])
            self.assertEqual(before[surface]["plugins"], after[surface]["plugins"])
        (self.current / "extra").write_text("stale")
        self.assertEqual(report()["codex"]["plugins"][pkg.NAME]["delivery"]["state"], "unverified")
        (self.m.seed / pkg.CATALOG).write_text("{}")
        self.git("commit", "-qam", "offline incomplete native catalog")
        self.assertNotEqual(
            report()["codex"]["plugins"][pkg.NAME]["delivery"]["state"], "delivered"
        )
