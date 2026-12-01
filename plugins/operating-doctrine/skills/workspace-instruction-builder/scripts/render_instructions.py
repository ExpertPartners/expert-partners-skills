#!/usr/bin/env python3
"""Check a canonical workspace instruction source and render platform copies.

The canonical source is one Markdown document kept in the owning Drive brain.
Every platform copy is generated from it, stamped with the source hash, and
checked against that platform's size budget. Over-budget copies fail instead of
being truncated, so detail moves to retrieval rather than silently vanishing.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

META_FIELDS = ("Layer", "Owner", "Version", "Source")
# A contract is a separately validated file kept verbatim, such as the marketing
# custom-instructions file from brand-voice custom-instruction-builder.
OPTIONAL_META = ("Contract",)
LAYERS = ("organization", "company", "department", "workspace")
SECTIONS = (
    "Role and owner",
    "Invariants",
    "Authority and precedence",
    "Decision rights",
    "Knowledge routing",
    "Skill routing",
    "Working standards",
    "Recovery",
)
OPTIONAL_SECTIONS = ("Platform notes",)
INVARIANT_WORD_LIMIT = 150

# name: (display name, unit, hard cap, soft target)
PLATFORMS = {
    "chatgpt-project": ("ChatGPT Project", "chars", 8000, 7000),
    "chatgpt-custom": ("ChatGPT custom instructions", "chars", 5000, None),
    "claude-project": ("Claude Project", "chars", None, None),
    "claude-code": ("Claude Code", "lines", 199, None),
    "codex-agents": ("Codex AGENTS.md", "bytes", 32768, None),
    "factory": ("Factory", "chars", 79999, None),
}

GATE_PATTERNS = (
    re.compile(
        r"\b(ask|get|wait for|need|seek|request)\b[^.\n]{0,40}\b(approval|permission|sign-off|go-ahead)\b",
        re.I,
    ),
    re.compile(r"\b[Aa]sk [A-Z][a-z]+ (first|before)\b"),
    re.compile(r"\bconfirm (with [A-Za-z]+ )?before\b", re.I),
    re.compile(r"\bbefore (sending|deleting|spending|publishing)\b[^.\n]{0,30}\bask\b", re.I),
)
WIDEN_PATTERNS = (
    re.compile(
        r"\b(share|grant|give|add)\b[^.\n]{0,40}\b(access|editor|writer|anyone|public)\b", re.I
    ),
    re.compile(r"\bmake (it |the \w+ )?public\b", re.I),
)
# A gate a current decision still requires is kept when the line cites that entry.
CITED_DECISION = re.compile(r"\(Decision Log (20\d\d-\d\d-\d\d|[A-Z][a-z]+ \d{1,2}, 20\d\d)")
NEGATION = re.compile(r"\b(never|not|no|don't|do not|without)\b", re.I)


def normalize(text: str) -> str:
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return "\n".join(line.rstrip() for line in lines).strip() + "\n"


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def parse(text: str):
    text = normalize(text)
    meta, sections, platform_notes = {}, {}, {}
    order, current, sub = [], None, None
    for line in text.split("\n"):
        heading = re.match(r"^(#{2,3}) (.+?)\s*$", line)
        if heading and heading.group(1) == "##":
            current, sub = heading.group(2), None
            order.append(current)
            sections.setdefault(current, [])
            continue
        if heading and current == "Platform notes":
            sub = heading.group(2).strip().lower()
            platform_notes.setdefault(sub, [])
            continue
        if current is None:
            field = re.match(r"^([A-Z][a-z]+): (.+)$", line)
            if field and field.group(1) in META_FIELDS + OPTIONAL_META:
                meta[field.group(1)] = field.group(2).strip()
            continue
        if current == "Platform notes" and sub is not None:
            platform_notes[sub].append(line)
        else:
            sections[current].append(line)
    sections = {k: "\n".join(v).strip() for k, v in sections.items()}
    platform_notes = {k: "\n".join(v).strip() for k, v in platform_notes.items()}
    return meta, sections, order, platform_notes


def rule_units(body: str):
    for line in body.split("\n"):
        line = re.sub(r"^\s*([-*]|\d+\.)\s+", "", line).strip()
        if not line:
            continue
        for sentence in re.split(r"(?<=[.!?])\s+", line):
            key = re.sub(r"[^a-z0-9 ]", "", sentence.lower()).strip()
            key = re.sub(r"\s+", " ", key)
            if len(key.split()) >= 4:
                yield sentence, key


def source_hash(text: str, contract: str | None = None) -> str:
    return sha(normalize(text) + (normalize(contract) if contract else ""))


def check(text: str, contract: str | None = None):
    meta, sections, order, notes = parse(text)
    errors, warnings = [], []
    if meta.get("Contract") and not contract:
        errors.append(f"Contract '{meta['Contract']}' is named but its file was not supplied")
    if contract and not meta.get("Contract"):
        errors.append("a contract file was supplied but the source has no 'Contract: ...' line")
    for field in META_FIELDS:
        if not meta.get(field):
            errors.append(f"missing metadata line '{field}: ...' before the first section")
    if meta.get("Layer") and meta["Layer"].lower() not in LAYERS:
        errors.append(f"Layer must be one of {', '.join(LAYERS)}")
    known = SECTIONS + OPTIONAL_SECTIONS
    for name in order:
        if name not in known:
            errors.append(f"unknown section '{name}'; fold it into one of the fixed sections")
    if order.count("Platform notes") > 1 or any(order.count(s) > 1 for s in SECTIONS):
        errors.append("a section heading appears more than once; merge it instead of appending")
    present = [s for s in order if s in SECTIONS]
    for name in SECTIONS:
        if name not in sections:
            errors.append(f"missing section '{name}'")
        elif not sections[name]:
            errors.append(f"section '{name}' is empty")
    if present != [s for s in SECTIONS if s in present]:
        errors.append("sections are out of order; use " + " > ".join(SECTIONS))
    unknown_notes = [k for k in notes if k not in {p[0].lower() for p in PLATFORMS.values()}]
    for note in unknown_notes:
        errors.append(f"unknown platform note '{note}'")
    invariants = sections.get("Invariants", "")
    words = len(invariants.split())
    if words > INVARIANT_WORD_LIMIT:
        errors.append(
            f"Invariants has {words} words; keep the always-loaded digest at {INVARIANT_WORD_LIMIT} or fewer"
        )
    seen = {}
    bodies = [(name, sections.get(name, "")) for name in SECTIONS]
    if contract:
        bodies.insert(2, ("contract", normalize(contract)))
    for name, body in bodies:
        for sentence, key in rule_units(body):
            if key in seen:
                errors.append(f"duplicate rule in '{name}' (first in '{seen[key]}'): {sentence}")
            seen.setdefault(key, name)
    for body in [b for _, b in bodies] + list(notes.values()):
        for line in body.split("\n"):
            if any(p.search(line) for p in GATE_PATTERNS) and not CITED_DECISION.search(line):
                errors.append(
                    "approval-gate wording conflicts with act by default unless it cites the "
                    f"current Decision Log entry that requires it: {line.strip()}"
                )
            if any(p.search(line) for p in WIDEN_PATTERNS) and not NEGATION.search(line):
                errors.append(
                    f"instructions never grant or widen access; use platform controls: {line.strip()}"
                )
    return meta, sections, notes, errors, warnings


def stamp(meta, source_hash, platform):
    return (
        f"Generated from {meta['Source']} version {meta['Version']} "
        f"({meta['Layer']} layer, owner {meta['Owner']}), source hash {source_hash[:12]}, "
        f"for {PLATFORMS[platform][0]}. Edit the source, not this copy."
    )


def render(meta, sections, notes, digest, platform, contract=None):
    parts = [stamp(meta, digest, platform), ""]
    for name in SECTIONS:
        parts += [f"## {name}", "", sections[name], ""]
        if name == "Invariants" and contract:
            parts += [normalize(contract), ""]
    note = notes.get(PLATFORMS[platform][0].lower())
    if note:
        parts += ["## Platform notes", "", note, ""]
    return normalize("\n".join(parts))


def measure(text, unit):
    if unit == "bytes":
        return len(text.encode("utf-8"))
    if unit == "lines":
        return text.count("\n")
    return len(text)


def build(source_text, platforms, out_dir=None, contract=None):
    meta, sections, notes, errors, warnings = check(source_text, contract)
    report = {
        "source_hash": source_hash(source_text, contract),
        "meta": meta,
        "errors": errors,
        "warnings": warnings,
        "renderings": {},
    }
    if errors:
        return report
    for platform in platforms:
        name, unit, cap, target = PLATFORMS[platform]
        text = render(meta, sections, notes, report["source_hash"], platform, contract)
        size = measure(text, unit)
        entry = {
            "platform": name,
            "unit": unit,
            "size": size,
            "cap": cap,
            "target": target,
            "sha256": sha(text),
        }
        if cap is not None and size > cap:
            errors.append(
                f"{name} copy is {size} {unit}, over its {cap} {unit} cap; move detail to retrieval"
            )
        elif target is not None and size > target:
            warnings.append(f"{name} copy is {size} {unit}, over its {target} {unit} target")
        report["renderings"][platform] = entry
        if out_dir is not None:
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / f"{platform}.md").write_text(text, encoding="utf-8")
    if out_dir is not None and not errors:
        (out_dir / "manifest.json").write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8"
        )
    return report


def verify(source_text, platform, saved_text, contract=None):
    meta, sections, notes, errors, _ = check(source_text, contract)
    if errors:
        return {"match": False, "errors": errors}
    digest = source_hash(source_text, contract)
    expected = render(meta, sections, notes, digest, platform, contract)
    saved = normalize(saved_text)
    return {
        "match": saved == expected,
        "expected_sha256": sha(expected),
        "saved_sha256": sha(saved),
        "expected_chars": len(expected),
        "saved_chars": len(saved),
        "errors": [],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="canonical instruction source (Markdown)")
    parser.add_argument(
        "--platform",
        action="append",
        choices=sorted(PLATFORMS),
        help="platform to render; repeat; default all",
    )
    parser.add_argument("--out", type=Path, help="directory for rendered copies and manifest.json")
    parser.add_argument(
        "--verify", type=Path, help="saved readback to compare with one --platform rendering"
    )
    parser.add_argument(
        "--contract", type=Path, help="verbatim contract file named by the source's Contract line"
    )
    args = parser.parse_args(argv)
    source_text = args.source.read_text(encoding="utf-8")
    contract = args.contract.read_text(encoding="utf-8") if args.contract else None
    platforms = args.platform or list(PLATFORMS)
    if args.verify:
        if len(platforms) != 1:
            parser.error("--verify needs exactly one --platform")
        saved = args.verify.read_text(encoding="utf-8")
        result = verify(source_text, platforms[0], saved, contract)
        print(json.dumps(result, indent=2))
        return 0 if result["match"] else 1
    report = build(source_text, platforms, args.out, contract)
    print(json.dumps(report, indent=2))
    return 1 if report["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
