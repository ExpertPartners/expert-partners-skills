"""Reconcile the existing company compatibility checkout during normal delivery."""

import fcntl
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
from typing import Any


ORIGINS = {
    "https://github.com/ExpertPartners/expert-partners-skills.git",
    "git@github.com:ExpertPartners/expert-partners-skills.git",
}
RETIRED_CANON_SHA256 = "a53fa14958c4a9aef994c78e96eff42601e776ca14153cb44535ce5bcb2f8f25"


def git(root: Path, *args: str) -> str:
    return (
        subprocess.check_output(["git", "-C", str(root), *args], stderr=subprocess.PIPE, timeout=90)
        .decode()
        .strip()
    )


def regular_path(path: Path) -> bool:
    return path.resolve() == path and path.is_file()


def clean(root: Path) -> None:
    if git(root, "status", "--porcelain", "--untracked-files=all"):
        raise ValueError(f"local work in {root}; left unchanged")


def validate_source(root: Path, home: Path, commit: str) -> None:
    if root != home / ".claude/plugins/marketplaces/expert-partners" or root.resolve() != root:
        raise ValueError("expected the existing marketplace source checkout")
    if git(root, "remote", "get-url", "origin") not in ORIGINS:
        raise ValueError("unexpected source origin")
    if git(root, "rev-parse", "HEAD") != commit or git(root, "rev-parse", "origin/main") != commit:
        raise ValueError("source is not the pinned published commit")
    # Tool bytecode is ignored by Git; only delivery inputs must be committed here.
    if git(
        root, "status", "--porcelain", "--untracked-files=all", "--", "plugins", ".claude-plugin"
    ):
        raise ValueError("unpublished plugin source")
    for relative in (
        "plugins/operating-doctrine/.claude-plugin/plugin.json",
        "plugins/operating-doctrine/skills/operating-doctrine/SKILL.md",
    ):
        path = root / relative
        if not regular_path(path):
            raise ValueError("missing regular published doctrine")
        committed = subprocess.check_output(
            ["git", "-C", str(root), "show", f"{commit}:{relative}"]
        )
        if committed != path.read_bytes():
            raise ValueError("unpublished doctrine bytes")
    manifest = json.loads((root / ".claude-plugin/marketplace.json").read_text())
    plugin = json.loads(
        (root / "plugins/operating-doctrine/.claude-plugin/plugin.json").read_text()
    )
    published = next(p for p in manifest["plugins"] if p["name"] == "operating-doctrine")
    if plugin["version"] != published["version"]:
        raise ValueError("doctrine release manifests disagree")


def reconcile(root: Path, home: Path, commit: str) -> dict[str, Any]:
    old = home / ".agents/skills/expert-partners-skills"
    trash = home / ".agents/skills/.trash"
    candidates = sorted(trash.glob("*/canon-sync-protocol/SKILL.md"))
    if not os.path.lexists(old) and not candidates:
        return {"state": "not_present", "commit": commit}
    validate_source(root, home, commit)
    result: dict[str, Any] = {
        "state": "current",
        "commit": commit,
        "retired": [],
        "attention": [],
        "backups": [],
    }
    if os.path.lexists(old):
        if old.resolve() != old or not (old / ".git").is_dir():
            raise ValueError("compatibility root is not the original regular checkout")
        if git(old, "remote", "get-url", "origin") not in ORIGINS:
            raise ValueError("unexpected compatibility origin")
        if git(old, "symbolic-ref", "--short", "HEAD") != "main":
            raise ValueError("compatibility checkout is not on main")
        clean(old)
        before = git(old, "rev-parse", "HEAD")
        if before != commit:
            git(root, "merge-base", "--is-ancestor", before, commit)
            git(old, "fetch", "--quiet", "--no-tags", "origin", commit)
            clean(old)
            if git(old, "rev-parse", "HEAD") != before:
                raise ValueError("compatibility checkout moved during validation")
            git(old, "merge", "--ff-only", "--no-overwrite-ignore", "--quiet", commit)
        if git(old, "rev-parse", "HEAD") != commit:
            raise ValueError("compatibility readback differs")
        clean(old)
        result["checkout"] = {"path": str(old), "before": before, "after": commit}

    legacy = runpy.run_path(str(Path(__file__).with_name("legacy-skills.py")))
    backups = home / "Library/Application Support/plugin-sync/legacy-skill-backups"
    for path in candidates:
        if not regular_path(path):
            result["attention"].append(str(path))
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != RETIRED_CANON_SHA256:
            result["attention"].append(str(path))
            continue
        # This fingerprint is the obsolete standalone company procedure, not a
        # name-based claim over personal or edited skills in the trash directory.
        try:
            retired = legacy["archive_claude_copy"](
                str(path), digest, str(backups), result["backups"]
            )
        except legacy["MigrationError"] as error:
            raise ValueError(str(error)) from error
        result["retired"].append({"path": str(path), **retired})
        if retired["state"] != "archived":
            result["attention"].append(str(path))
    if result["attention"]:
        result["state"] = "attention"
    return result


def main(root: Path, home: Path, commit: str) -> int:
    state = home / "Library/Application Support/plugin-sync"
    state.mkdir(parents=True, exist_ok=True)
    with (state / "compatibility-source.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            result = reconcile(root, home, commit)
        except (OSError, ValueError, KeyError, StopIteration, subprocess.SubprocessError) as error:
            result = {"state": "failed", "error": str(error), "commit": commit}
        fd, stage = tempfile.mkstemp(prefix=".compatibility-", dir=state)
        try:
            with os.fdopen(fd, "w") as out:
                json.dump(result, out, indent=2)
                out.write("\n")
            os.replace(stage, state / "compatibility-source.json")
        finally:
            if os.path.exists(stage):
                os.unlink(stage)
    print(json.dumps(result))
    return int(result["state"] in {"failed", "attention"})


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), Path.home(), sys.argv[2]))
