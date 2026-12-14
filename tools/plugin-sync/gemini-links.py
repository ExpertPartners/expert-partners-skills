"""Repair existing Gemini links after the shared checkout moves out of skill discovery."""

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path


def repair(root: Path, home: Path, commit: str) -> list[str]:
    directory = home / ".gemini/skills"
    old = home / ".agents/skills/expert-partners-skills"
    if not directory.is_dir() or directory.resolve() != directory:
        return []

    # Never infer enrollment from the presence of Gemini or a matching name.
    links = {}
    for path in directory.iterdir():
        if path.is_symlink():
            target = Path(os.readlink(path))
            if old in target.parents:
                links[path] = target
    if not links:
        return []

    def git(*args: str) -> bytes:
        return subprocess.check_output(["git", "-C", str(root), *args])

    if root != home / ".claude/plugins/marketplaces/expert-partners" or root.resolve() != root:
        raise ValueError("expected the existing local marketplace checkout")
    if git("remote", "get-url", "origin").decode().strip() not in {
        "https://github.com/ExpertPartners/expert-partners-skills.git",
        "git@github.com:ExpertPartners/expert-partners-skills.git",
    }:
        raise ValueError("unexpected marketplace origin")
    if git("rev-parse", "origin/main").decode().strip() != commit:
        raise ValueError("expected published commit")
    if git("rev-parse", "HEAD").decode().strip() != commit:
        raise ValueError("checkout changed during delivery")
    if git("status", "--porcelain", "--untracked-files=all", "--", "plugins", ".claude-plugin"):
        raise ValueError("unpublished marketplace edits")
    manifest = json.loads(git("show", "HEAD:.claude-plugin/marketplace.json"))
    planned = []
    for plugin in manifest["plugins"]:
        name = plugin["name"]
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", name) or plugin["source"] != f"./plugins/{name}":
            raise ValueError("unexpected plugin source")
        for path, previous in links.items():
            relative = Path("plugins") / name / "skills" / path.name
            if previous != old / relative:
                continue
            source = root / relative
            md = source / "SKILL.md"
            if md.resolve() != md or not md.is_file():
                raise ValueError(f"missing regular source for {path.name}")
            if git("show", f"HEAD:{relative}/SKILL.md") != md.read_bytes():
                raise ValueError(f"unpublished skill {path.name}")
            planned.append((path, previous, source))
    if len(planned) != len(links):
        raise ValueError("unrecognized link or retired skill, left unchanged")
    if git("rev-parse", "HEAD").decode().strip() != commit:
        raise ValueError("checkout moved during validation")
    changed = []
    with tempfile.TemporaryDirectory(dir=directory, prefix=".repair-") as stage:
        for path, previous, source in planned:
            candidate = Path(stage) / path.name
            candidate.symlink_to(source, target_is_directory=True)
            if not path.is_symlink() or Path(os.readlink(path)) != previous:
                raise ValueError(f"link changed during repair for {path.name}")
            candidate.replace(path)
            if not (path / "SKILL.md").samefile(source / "SKILL.md"):
                raise ValueError(f"readback failed for {path.name}")
            changed.append(path.name)
    return sorted(changed)


if __name__ == "__main__":
    result = repair(Path(sys.argv[1]), Path.home(), sys.argv[2])
    if result:
        print(f"Reconnected {len(result)} existing Gemini skills at {sys.argv[2]}")
