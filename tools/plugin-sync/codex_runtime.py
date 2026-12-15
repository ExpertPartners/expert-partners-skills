"""Build review artifacts for Codex from one Git commit. Never install or enable them."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[2]
NAME = "operating-doctrine"
COMPANION = NAME + "-guidance"
PREFIX = "plugins/" + NAME + "/"
CLAUDE = ".claude-plugin/plugin.json"
MANIFEST = ".codex-plugin/plugin.json"
BOUND = {"browser-automation", "document-formatting-standard", "deliverable-link"}
# Candidate only. A different runtime requires a new version and a reviewed digest.
# This independent build checksum has no relationship to local trust settings.
VERSION = "1.0.1"
EXPECTED = "140425b7e0e31cf3351f7bfd181fec53881d301e7a612ee255c77748f6703ddb"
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

    def git(*args: str, data: bytes | None = None) -> bytes:
        return subprocess.check_output(["git", "--no-replace-objects", *args], input=data, cwd=ROOT)

    if not re.fullmatch(r"[0-9a-f]{40}", commit) or git("cat-file", "-t", commit) != b"commit\n":
        raise ValueError("Provide a complete Git commit ID")
    rows = []
    for row in git("ls-tree", "-rz", commit, "--", PREFIX).split(b"\0"):
        if not row:
            continue
        meta, path = row.decode().split("\t", 1)
        raw_mode, kind, oid = meta.split()
        if raw_mode not in {"100644", "100755"} or kind != "blob" or not path.startswith(PREFIX):
            raise ValueError("Expected only regular files in the source tree")
        rows.append((path[len(PREFIX) :], int(raw_mode, 8) & 0o777, oid))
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
    return files, versions


def qualified_names(runtime: Files, guidance: Files) -> dict[str, str]:
    """Codex skill ownership mapping. No duplicate aliases or handler copies."""
    return {
        NAME + ":" + path.split("/")[1]: member + ":" + path.split("/")[1]
        for member, tree in ((NAME, runtime), (COMPANION, guidance))
        for path in tree
        if re.fullmatch(r"skills/[^/]+/SKILL\.md", path)
    }


def regular_tree(root: Path) -> Files:
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Missing or indirect package")
    files = {}
    for path in root.rglob("*"):
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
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
    if (root / CATALOG).read_bytes() != files[CATALOG][1] or regular_tree(root / PAIR) != {
        p.removeprefix(PAIR + "/"): value for p, value in files.items() if p != CATALOG
    }:
        raise ValueError("Native catalog or package drift")


def check_pair(
    unfiltered: str, workspace: str, cache: Path, runtime: Files, guidance: Files, *, final: bool
) -> dict[str, str]:
    """Only an existing, single, enabled pair can take a guidance refresh.
    The workspace may be omitted from unfiltered CLI output. Empty is unknown.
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
        if scoped and (NAME, WORKSPACE) not in seen:
            raise ValueError(
                "Workspace delivery unobservable. Require authoritative workspace state"
            )
    if set(active) != {NAME, COMPANION} or active[NAME] != VERSION:
        raise ValueError("Legacy, partial or changed runtime requires coordinated native migration")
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
        prior = json.loads(installed[MANIFEST][1])
        intended = json.loads(guidance[MANIFEST][1])
        if (
            prior != {**intended, "version": current}
            or any(not p.startswith("skills/") and p != MANIFEST for p in installed)
            or qualified_names(runtime, installed) != qualified_names(runtime, guidance)
        ):
            raise ValueError("Guidance ownership or loading behavior changed")
    return active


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
    parser.add_argument("commit", help="Full locally available Git commit ID")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--out", type=Path, help="New offline review directory. Omit to inspect only."
    )
    mode.add_argument(
        "--verify", type=Path, help="Verify an existing review set against the same commit."
    )
    args = parser.parse_args()
    print(
        encode(build(args.commit, args.out or args.verify, verify=bool(args.verify))).decode(),
        end="",
    )


if __name__ == "__main__":
    main()
