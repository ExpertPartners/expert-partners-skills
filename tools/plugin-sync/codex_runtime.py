"""Produce and verify paired Codex marketplace sources. No install or trust operations."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import posixpath
from pathlib import Path
import re
import subprocess
import tarfile
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
NAME = "operating-doctrine"
COMPANION = NAME + "-guidance"
PREFIX = "plugins/" + NAME + "/"
CLAUDE = ".claude-plugin/plugin.json"
MANIFEST = ".codex-plugin/plugin.json"
BOUND = {
    "browser-automation",
    "ember-browser-routing",
    "document-formatting-standard",
    "deliverable-link",
}
# Candidate only. A different runtime requires a new version and a reviewed digest.
# This independent build checksum has no relationship to local trust settings.
VERSION = "1.0.2"
EXPECTED = "b360010282f08684e4e513a1e3bb924e6f4863299b205a5fca5b1e98392a7af3"
Files = dict[str, tuple[int, bytes]]

# Each CLI script imports the other. Keep bytecode out of the checked tree
# during that one import, including when the formatter is the entrypoint.
IMPORTERS = (
    "hooks/native_save.py",
    "skills/document-formatting-standard/scripts/format_native_doc.py",
)
LOAD = b"    spec.loader.exec_module(module)\n"
LOAD_IN_MEMORY = b"""    original_bytecode_setting = sys.dont_write_bytecode
    try:
        sys.dont_write_bytecode = True
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = original_bytecode_setting
"""


def snapshot(commit: str) -> Files:
    """Read regular blobs by ID, without checkout filters, export-ignore or live cache files."""

    if not re.fullmatch(r"[0-9a-f]{40}", commit) or git("cat-file", "-t", commit) != b"commit\n":
        raise ValueError("Provide a complete Git commit ID")
    return subtree(commit, PREFIX)


def git(*args: str, data: bytes | None = None) -> bytes:
    return subprocess.check_output(["git", "--no-replace-objects", *args], input=data, cwd=ROOT)


def subtree(commit: str, prefix: str) -> Files:
    rows = []
    for row in git("ls-tree", "-rz", commit, "--", prefix).split(b"\0"):
        if not row:
            continue
        meta, path = row.decode().split("\t", 1)
        raw_mode, kind, oid = meta.split()
        if raw_mode not in {"100644", "100755"} or kind != "blob" or not path.startswith(prefix):
            raise ValueError("Expected only regular files in the source tree")
        rows.append((path[len(prefix) :], int(raw_mode, 8) & 0o777, oid))
    data = io.BytesIO(
        git("cat-file", "--batch", data=b"".join((row[2] + "\n").encode() for row in rows))
    )
    files = {}
    for path, mode, oid in rows:
        found, kind, size = data.readline().decode().split()
        blob = data.read(int(size))
        if found != oid or kind != "blob" or len(blob) != int(size) or data.read(1) != b"\n":
            raise ValueError("Incomplete Git snapshot")
        files[path] = (mode, blob)
    return files


def encode(value: object) -> bytes:
    return (json.dumps(value, sort_keys=True, indent=2) + "\n").encode()


def split(files: Files) -> tuple[Files, Files]:
    if CLAUDE not in files or "CHANGELOG.md" not in files:
        raise ValueError("Incomplete source metadata")
    meta = json.loads(files[CLAUDE][1])
    if (
        set(meta) != {"name", "version", "description", "author"}
        or meta["name"] != NAME
        or not re.fullmatch(r"\d+\.\d+\.\d+", meta["version"])
    ):
        raise ValueError("Review changes to source manifest or loading rules")
    runtime: Files = {}
    guide: Files = {}
    seen, skills = set(), set()
    for path, entry in files.items():
        if path in {CLAUDE, "CHANGELOG.md"}:
            continue
        parts = path.split("/")
        if (
            any(not re.fullmatch(r"[\w-][\w.-]*", s, re.ASCII) or s.endswith(".") for s in parts)
            or path.lower() in seen
            or entry[0] not in {0o644, 0o755}
        ):
            raise ValueError("Unsupported path, collision or mode")
        seen.add(path.lower())
        if parts[0] == "hooks" and len(parts) > 1:
            runtime[path] = entry
        elif parts[0] == "skills" and len(parts) >= 3:
            skills.add(parts[1])
            target = runtime if parts[1] in BOUND else guide
            target[path] = entry
        else:
            raise ValueError(f"Unclassified package component {path}")
    if not BOUND < skills or len(skills) != len({s.lower() for s in skills}):
        raise ValueError("Missing or ambiguous skill roots")
    for skill in skills:
        if not files.get(f"skills/{skill}/SKILL.md", (0, b""))[1].strip():
            raise ValueError("Missing skill entrypoint")
    for path in (
        "hooks/hooks.json",
        "hooks/native_save.py",
        "hooks/browser_window_cleanup.py",
        "hooks/standing_yes.py",
        "hooks/headless_route_check.py",
        "skills/document-formatting-standard/scripts/format_native_doc.py",
        "skills/browser-automation/scripts/browser_window_cleanup.py",
    ):
        if path not in runtime:
            raise ValueError(f"Missing dependency {path}")
    for path in IMPORTERS:
        mode, source = runtime[path]
        if source.count(LOAD) != 1 or b"\nimport sys\n" not in source or LOAD_IN_MEMORY in source:
            raise ValueError("Runtime drift. Review the packaged Python import sites")
        body = source.replace(LOAD, LOAD_IN_MEMORY)
        compile(body, path, "exec")
        runtime[path] = (mode, body)
    runtime[MANIFEST] = (
        0o644,
        encode(
            {
                "name": NAME,
                "version": VERSION,
                "skills": "./skills/",
                "description": "Save, browser and session hooks with their required skills.",
            }
        ),
    )
    guide[MANIFEST] = (
        0o644,
        encode(
            {
                "name": COMPANION,
                "version": meta["version"],
                "skills": "./skills/",
                "description": "Operating guidance for Expert Partners.",
            }
        ),
    )
    # A normal Skill link is also a dependency. In particular the browser
    # instructions and the Ember profile instructions link to each other.
    owners = qualified_names(runtime, guide)
    for tree in (runtime, guide):
        for path, (mode, body) in tree.items():
            if not path.endswith(".md"):
                continue
            text = body.decode()
            for ref in re.findall(r"\]\((\.\.?/[^)#]+)", text):
                target_path = posixpath.normpath(posixpath.join(posixpath.dirname(path), ref))
                if target_path not in tree:
                    raise ValueError(f"Broken package-local dependency at {path}: {ref}")
            for ref in re.findall(r"\boperating-doctrine:[a-z0-9_-]+", text):
                if ref not in owners or (tree is runtime and owners[ref] != ref):
                    raise ValueError(f"Unresolved runtime skill reference: {ref}")
            if tree is guide:
                updated = re.sub(
                    r"\boperating-doctrine:[a-z0-9_-]+", lambda match: owners[match[0]], text
                )
                tree[path] = mode, updated.encode()
    hook_slots(runtime)
    return runtime, guide


def digest(files: Files) -> str:
    return hashlib.sha256(
        encode(
            [
                [p, mode, hashlib.sha256(data).hexdigest()]
                for p, (mode, data) in sorted(files.items())
            ]
        )
    ).hexdigest()


def archive(files: Files) -> bytes:
    # No source timestamps, revision IDs or per-machine paths inside the runtime.
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w", format=tarfile.USTAR_FORMAT) as tar:
        for path, (mode, data) in sorted(files.items()):
            item = tarfile.TarInfo(path)
            item.mode, item.size = mode, len(data)
            tar.addfile(item, io.BytesIO(data))
    return out.getvalue()


CATALOG = ".agents/plugins/marketplace.json"
PAIR = "codex-plugins"
PRIMARY = "expert-partners"
WORKSPACE = "workspace-directory"


def overlay(commit: str, runtime: Files, guidance: Files) -> tuple[Files, dict[str, str]]:
    """Generate only the Codex overlay. All peer plugins stay in their original locations."""
    legacy = json.loads(
        subprocess.check_output(
            ["git", "--no-replace-objects", "show", commit + ":.claude-plugin/marketplace.json"],
            cwd=ROOT,
        )
    )
    if legacy["name"] != PRIMARY or digest(runtime) != EXPECTED:
        raise ValueError("Unexpected marketplace or unreviewed runtime")
    rows = []
    versions: dict[str, str] = {}
    files: Files = {}
    for plugin in legacy["plugins"]:
        name = plugin["name"]
        if (
            not re.fullmatch("[a-z0-9-]+", name)
            or name in versions
            or name == COMPANION
            or plugin["source"] != "./plugins/" + name
            or set(plugin) - {"name", "version", "source", "description"}
        ):
            raise ValueError("Review unexpected plugin, loading policy or source")
        versions[name] = plugin["version"]
        if name == NAME:
            if versions[name] != json.loads(guidance[MANIFEST][1])["version"]:
                raise ValueError("Guidance release mismatch")
            for member, tree in ((NAME, runtime), (COMPANION, guidance)):
                versions[member] = json.loads(tree[MANIFEST][1])["version"]
                files.update({f"{PAIR}/{member}/{p}": v for p, v in tree.items()})
    if NAME not in versions:
        raise ValueError("Missing original plugin")
    for name in versions:
        parent = PAIR if name in (NAME, COMPANION) else "plugins"
        rows.append({"name": name, "source": {"source": "local", "path": f"./{parent}/{name}"}})
    files[CATALOG] = (0o644, encode({"name": PRIMARY, "plugins": rows}))
    files[f"{PAIR}/release.json"] = (
        0o644,
        encode(
            {
                "runtime": digest(runtime),
                "guidance": digest(guidance),
                "qualified_skills": qualified_names(runtime, guidance),
            }
        ),
    )
    return files, versions


def native_versions(rev: str, files: Files) -> dict[str, str]:
    """Resolve versions from the actual native catalog at this exact revision."""
    catalog = json.loads(files[CATALOG][1])
    versions: dict[str, str] = {}
    for row in catalog["plugins"]:
        name = row["name"]
        paired = name in (NAME, COMPANION)
        directory = f"{PAIR if paired else 'plugins'}/{name}"
        if (
            not re.fullmatch("[a-z0-9-]+", name)
            or name in versions
            or row["source"] != {"source": "local", "path": "./" + directory}
        ):
            raise ValueError("Ambiguous native catalog source")
        raw = (
            files[f"{directory}/{MANIFEST}"][1]
            if paired
            else git("show", f"{rev}:{directory}/{CLAUDE}")
        )
        meta = json.loads(raw)
        if meta["name"] != name or not re.fullmatch(r"\d+\.\d+\.\d+", meta["version"]):
            raise ValueError("Invalid native catalog member")
        versions[name] = meta["version"]
    if catalog["name"] != PRIMARY or not {NAME, COMPANION} <= versions.keys():
        raise ValueError("Incomplete native marketplace")
    return versions


def qualified_names(runtime: Files, guidance: Files) -> dict[str, str]:
    """Codex skill ownership mapping. No duplicate aliases or handler copies."""
    return {
        NAME + ":" + path.split("/")[1]: member + ":" + path.split("/")[1]
        for member, tree in ((NAME, runtime), (COMPANION, guidance))
        for path in tree
        if re.fullmatch(r"skills/[^/]+/SKILL\.md", path)
    }


def hook_slots(runtime: Files) -> list[tuple[str, str, int, str]]:
    """Preserve each declared handler, even when matchers repeat."""
    slots = []
    seen: set[tuple[str, str, str]] = set()
    declared = json.loads(runtime["hooks/hooks.json"][1])["hooks"]
    for event, groups in declared.items():
        for group in groups:
            for spec in group["hooks"]:
                command = spec["command"]
                handler = re.fullmatch(
                    r'python3 "\$\{CLAUDE_PLUGIN_ROOT\}/(hooks/[a-z_]+\.py)"', command
                )
                matcher = group.get("matcher", "")
                key = (event, matcher, command)
                if (
                    not handler
                    or handler[1] not in runtime
                    or spec["type"] != "command"
                    or key in seen
                ):
                    raise ValueError("Missing, external or duplicate hook dependency")
                seen.add(key)
                slots.append((event[0].lower() + event[1:], matcher, spec["timeout"], command))
    if not slots:
        raise ValueError("Missing hook declarations")
    return slots


def verified_prior(commit: str, runtime: Files, current: str) -> Files:
    """Only allow advancing from a published, byte-identical pair on this lineage."""
    path = f"{PAIR}/{COMPANION}/{MANIFEST}"
    for rev in (
        git("log", "--first-parent", "--format=%H", commit, "--", path).decode().splitlines()
    ):
        previous = subtree(rev, f"{PAIR}/{COMPANION}/")
        if MANIFEST not in previous:
            break
        if json.loads(previous[MANIFEST][1])["version"] == current:
            old_runtime, original = split(snapshot(rev))
            old, _ = overlay(rev, old_runtime, original)
            if old_runtime != runtime or previous != original or indexed(rev) != old:
                raise ValueError("Earlier catalog is not compatible with this runtime")
            return previous
    raise ValueError("Cannot prove previous guidance against the published pair")


def indexed(rev: str) -> Files:
    result = {PAIR + "/" + path: value for path, value in subtree(rev, PAIR + "/").items()}
    catalog = subtree(rev, CATALOG)
    if catalog:
        result[CATALOG] = catalog[""]
    return result


def stage_release(*, prepare: bool = False) -> bool:
    """Stage the native source in the *same* isolated changeset commit.

    Nothing is installed. This is a source operation only. It never commits or publishes.
    Prepare the first pair separately in an isolated candidate with no native catalog.
    """
    base = git("rev-parse", "HEAD").decode().strip()
    tree = git("write-tree").decode().strip()
    previous = indexed(base)
    if indexed(tree) != previous:
        raise ValueError("Native source already staged outside the producer")
    if not previous and not prepare:
        return False
    if prepare and previous:
        raise ValueError("Native catalog already exists")
    runtime, guide = split(subtree(tree, PREFIX))
    projected, versions = overlay(tree, runtime, guide)
    if native_versions(tree, projected) != versions:
        raise ValueError("Peer source and marketplace versions disagree")
    if previous:
        original = subtree(base, f"{PAIR}/{NAME}/")
        original_guide = subtree(base, f"{PAIR}/{COMPANION}/")
        # The parent may already have changed canonical guidance, awaiting the
        # changeset bump. Compare the previously published *native* pair.
        if original != runtime or previous != overlay(base, original, original_guide)[0]:
            raise ValueError("Prior source invalid or runtime changed. Coordinate native review")
        if qualified_names(runtime, guide) != qualified_names(runtime, original_guide):
            raise ValueError("Namespace migration requires coordinated review")
        old = json.loads(original_guide[MANIFEST][1])["version"]
        if original_guide != guide and tuple(map(int, versions[COMPANION].split("."))) <= tuple(
            map(int, old.split("."))
        ):
            raise ValueError("Changed guidance requires a newer source version")
    if projected == previous:
        return False
    # Only these owned paths enter the release index. The source worktree, all
    # clients and their settings are untouched. Git publishes both or neither.
    records = bytearray()
    for path in sorted(set(previous) | set(projected)):
        if previous.get(path) == projected.get(path):
            continue
        if path in projected:
            mode, body = projected[path]
            oid = git("hash-object", "-w", "--stdin", data=body).decode().strip()
            records.extend(f"100{mode:o} {oid}\t{path}\0".encode())
        else:
            records.extend(("0 " + "0" * 40 + "\t" + path + "\0").encode())
    if (
        git("write-tree").decode().strip() != tree
        or git("rev-parse", "HEAD").decode().strip() != base
    ):
        raise ValueError("Release inputs moved")
    git("update-index", "-z", "--index-info", data=bytes(records))
    if indexed(git("write-tree").decode().strip()) != projected:
        raise ValueError("Incomplete release projection")
    return True


def regular_tree(root: Path) -> Files:
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Missing or indirect package")
    files = {}
    for path in root.rglob("*"):
        if (
            path.is_symlink()
            or not (path.is_dir() or path.is_file())
            or (path.is_file() and (path.stat().st_nlink != 1 or path.stat().st_mode & 0o7000))
        ):
            raise ValueError("Indirect or special package member")
        if path.is_file():
            files[path.relative_to(root).as_posix()] = (
                path.stat().st_mode & 0o777,
                path.read_bytes(),
            )
    return files


def verify_catalog(root: Path, files: Files) -> None:
    if any((root / part).is_symlink() for part in (".agents", ".agents/plugins", CATALOG)):
        raise ValueError("Indirect native catalog")
    if root.is_symlink() or (root / CATALOG).stat().st_nlink != 1:
        raise ValueError("Indirect native catalog")
    if ((root / CATALOG).stat().st_mode & 0o7777, (root / CATALOG).read_bytes()) != files[
        CATALOG
    ] or regular_tree(root / PAIR) != {
        p.removeprefix(PAIR + "/"): value for p, value in files.items() if p != CATALOG
    }:
        raise ValueError("Native catalog or package drift")


def check_pair(
    unfiltered: str,
    workspace: str,
    cache: Path,
    runtime: Files,
    guidance: Files,
    *,
    final: bool,
    revision: str | None = None,
) -> dict[str, str]:
    """Only an existing, single, enabled pair can take a guidance refresh.
    The unfiltered CLI can omit workspace copies. Require both explicit disabled rows.
    """
    active: dict[str, str] = {}
    for raw, scoped in ((unfiltered, False), (workspace, True)):
        rows = json.loads(raw)["installed"]
        if not isinstance(rows, list):
            raise ValueError("Missing native inventory")
        seen = set()
        for row in rows:
            name = row["name"]
            if name not in (NAME, COMPANION):
                continue
            market = row["marketplaceName"]
            key = (name, market)
            if (
                key in seen
                or row["pluginId"] != f"{name}@{market}"
                or row["installed"] is not True
                or (scoped and market != WORKSPACE)
            ):
                raise ValueError("Ambiguous installed provider")
            seen.add(key)
            if market != PRIMARY:
                if row["enabled"] is not False:
                    raise ValueError("Another provider enabled or unknown")
                continue
            version = row["version"]
            if row["enabled"] is not True or not re.fullmatch(r"\d+\.\d+\.\d+", version):
                raise ValueError("Disabled or unknown pair member")
            active[name] = version
        if scoped and not {(NAME, WORKSPACE), (COMPANION, WORKSPACE)} <= seen:
            raise ValueError(
                "Workspace delivery unobservable. Require authoritative workspace state"
            )
    if set(active) != {NAME, COMPANION} or active[NAME] != VERSION:
        raise ValueError("Legacy, partial or changed runtime requires coordinated native migration")
    for member, version in active.items():
        path = cache / PRIMARY / member / version
        if any(p.is_symlink() for p in (cache.parent, cache, cache / PRIMARY, path.parent, path)):
            raise ValueError("Indirect installed provider")
    if regular_tree(cache / PRIMARY / NAME / VERSION) != runtime:
        raise ValueError("Installed runtime differs from the reviewed package")
    expected = json.loads(guidance[MANIFEST][1])["version"]
    current = active[COMPANION]
    installed = regular_tree(cache / PRIMARY / COMPANION / current)
    if current == expected:
        if installed != guidance:
            raise ValueError("Guidance bytes differ at the same version")
    else:
        if final or tuple(map(int, current.split("."))) >= tuple(map(int, expected.split("."))):
            raise ValueError("Incomplete refresh or guidance downgrade")
        if not revision or installed != verified_prior(revision, runtime, current):
            raise ValueError("Prior guidance ownership or content cannot be proven")
        prior = json.loads(installed[MANIFEST][1])
        intended = json.loads(guidance[MANIFEST][1])
        if (
            prior != {**intended, "version": current}
            or any(not p.startswith("skills/") and p != MANIFEST for p in installed)
            or qualified_names(runtime, installed) != qualified_names(runtime, guidance)
        ):
            raise ValueError("Guidance ownership or loading behavior changed")
    return active


def check_effective(
    skills: dict[str, Any],
    hooks: dict[str, Any],
    cwd: Path,
    cache: Path,
    installed: dict[str, str],
    runtime: Files,
    guidance: Files,
) -> dict[str, str]:
    """Validate the client's effective providers, independently from its install list."""

    def entries(response: dict[str, Any], field: str) -> list[dict[str, Any]]:
        data = response.get("data")
        if (
            not isinstance(data, list)
            or len(data) != 1
            or data[0].get("errors") != []
            or data[0].get("warnings")
            or Path(data[0]["cwd"]).resolve() != cwd.resolve()
            or not isinstance(data[0].get(field), list)
        ):
            raise ValueError(f"Incomplete native {field}/list")
        return list(data[0][field])

    expected = {ref.split(":")[1]: ref for ref in qualified_names(runtime, guidance).values()}
    actual: set[str] = set()
    providers = {n + "@" + PRIMARY for n in installed}
    for row in entries(skills, "skills"):
        if row.get("enabled") is False:
            continue
        name = row["name"]
        tag = name.rsplit(":", 1)[-1]
        path = Path(row["path"])
        if (
            tag not in expected
            and path.parent.name not in expected
            and row.get("pluginId") not in providers
        ):
            continue
        provider = name.partition(":")[0]
        if (
            row.get("enabled") is not True
            or expected.get(tag) != name
            or tag in actual
            or row.get("pluginId") != provider + "@" + PRIMARY
            or path
            != cache / PRIMARY / provider / installed[provider] / "skills" / tag / "SKILL.md"
        ):
            raise ValueError("Duplicate, missing or stale qualified Skill owner")
        actual.add(tag)
    if actual != set(expected):
        raise ValueError("Incomplete native Skill inventory")

    slots = []
    hashes: dict[str, str] = {}
    source = cache / PRIMARY / NAME / VERSION / "hooks/hooks.json"
    for hook in entries(hooks, "hooks"):
        if hook.get("enabled") is False:
            continue
        plugin = hook.get("pluginId") or ""
        location = Path(hook["sourcePath"])
        command = hook.get("command", "")
        if (
            plugin.partition("@")[0] not in installed
            and not set(installed).intersection(location.parts)
            and not re.search(
                r"(?:^|/)(?:native_save|standing_yes|browser_window_cleanup|headless_route_check)\.py\b",
                command,
            )
        ):
            continue
        key, fingerprint = hook["key"], hook["currentHash"]
        if (
            plugin != NAME + "@" + PRIMARY
            or hook["source"] != "plugin"
            or hook.get("handlerType") != "command"
            or hook.get("async", False) is not False
            or location != source
            or hook.get("enabled") is not True
            or hook.get("isManaged") is not False
            or hook["trustStatus"] != "trusted"
            or not isinstance(key, str)
            or not key
            or key in hashes
            or not isinstance(fingerprint, str)
            or not fingerprint
        ):
            raise ValueError("Competing handler or native review required")
        hashes[key] = fingerprint
        raw = command.replace(str(source.parent.parent) + "/", "${CLAUDE_PLUGIN_ROOT}/")
        slots.append((hook["eventName"], hook.get("matcher") or "", hook["timeoutSec"], raw))
    if sorted(slots) != sorted(hook_slots(runtime)):
        raise ValueError("Incomplete or duplicated native hook inventory")
    return hashes


def build(commit: str, output: Path | None = None, *, verify: bool = False) -> dict[str, object]:
    runtime, guide = split(snapshot(commit))
    fingerprint = digest(runtime)
    if (output or verify) and fingerprint != EXPECTED:
        raise ValueError("Runtime drift. Review the full dependency set, version and native hooks")
    packages: dict[str, dict[str, object]] = {}
    result: dict[str, object] = {
        "commit": commit,
        "runtime_matches": fingerprint == EXPECTED,
        "packages": packages,
    }
    blobs = {}
    for files in (runtime, guide):
        info = json.loads(files[MANIFEST][1])
        name = info["name"]
        data = archive(files)
        blobs[name + ".tar"] = data
        packages[name] = {
            "version": info["version"],
            "count": len(files),
            "files_sha256": digest(files),
            "tar_sha256": hashlib.sha256(data).hexdigest(),
        }
    result["qualified_skills"] = qualified_names(runtime, guide)
    if output:
        native, versions = overlay(commit, runtime, guide)
        blobs["catalog-overlay.tar"] = archive(native)
        result["catalog_sha256"] = hashlib.sha256(blobs["catalog-overlay.tar"]).hexdigest()
        result["versions"] = versions
    # Treat a missing receipt as an incomplete pair. Keep it outside both bundles.
    blobs["receipt.json"] = encode(result)
    if verify:
        if (
            not output
            or output.is_symlink()
            or not output.is_dir()
            or set(p.name for p in output.iterdir()) != set(blobs)
        ):
            raise ValueError("Incomplete or unexpected review set")
        for name, blob in blobs.items():
            item = output / name
            if item.is_symlink() or not item.is_file() or item.read_bytes() != blob:
                raise ValueError(f"Changed or mixed review set at {name}")
        return result
    if output:
        output.mkdir(mode=0o700)
        for name, blob in blobs.items():
            with (output / name).open("xb") as target:
                target.write(blob)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("commit", nargs="?", help="Full locally available Git commit ID")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--out", type=Path, help="New offline review directory. Omit to inspect only."
    )
    mode.add_argument(
        "--verify", type=Path, help="Verify an existing review set against the same commit."
    )
    mode.add_argument(
        "--stage-release",
        action="store_true",
        help="Project an already adopted pair in the release index",
    )
    mode.add_argument(
        "--prepare-catalog",
        action="store_true",
        help="Prepare a first pair in an isolated candidate index",
    )
    args = parser.parse_args()
    if args.stage_release or args.prepare_catalog:
        if args.commit:
            parser.error("Index projection does not accept a revision argument")
        stage_release(prepare=args.prepare_catalog)
        return
    if not args.commit:
        parser.error("A full commit ID is required for review")
    print(
        encode(build(args.commit, args.out or args.verify, verify=bool(args.verify))).decode(),
        end="",
    )


if __name__ == "__main__":
    main()
