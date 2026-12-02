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
DIGEST_LAYERS = ("organization", "company", "department")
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
# Always-loaded parts never move to retrieval on any platform.
ALWAYS_LOADED = ("Role and owner", "Invariants", "Authority and precedence", "Decision rights")
INVARIANT_WORD_LIMIT = 150
DIGEST_WORD_LIMIT = 150

# name: (display name, unit, hard cap, soft target)
PLATFORMS = {
    "chatgpt-project": ("ChatGPT Project", "chars", 7000, None),
    "chatgpt-custom": ("ChatGPT custom instructions", "chars", 5000, None),
    "claude-project": ("Claude Project", "chars", None, None),
    "claude-org": ("Claude organization instructions", "chars", 3000, None),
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
META_LINE = re.compile(r"^(Retrieve [a-z-]+|[A-Z][a-z]+): (.+)$")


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
            field = META_LINE.match(line)
            if field and (
                field.group(1) in META_FIELDS + OPTIONAL_META
                or field.group(1).startswith("Retrieve ")
            ):
                meta[field.group(1)] = field.group(2).strip()
            continue
        if current == "Platform notes" and sub is not None:
            platform_notes[sub].append(line)
        else:
            sections[current].append(line)
    sections = {k: "\n".join(v).strip() for k, v in sections.items()}
    platform_notes = {k: "\n".join(v).strip() for k, v in platform_notes.items()}
    return meta, sections, order, platform_notes


def parse_digest(text: str):
    """Return (meta, body, errors) for a shared digest source."""
    meta, body, errors = {}, [], []
    for line in normalize(text).split("\n"):
        field = META_LINE.match(line)
        if field and field.group(1) in META_FIELDS and not body:
            meta[field.group(1)] = field.group(2).strip()
        elif not meta:
            # The native Doc title, and anything else above the header lines, is not body.
            continue
        elif line.strip() or body:
            body.append(line)
    body = "\n".join(body).strip()
    for field in META_FIELDS:
        if not meta.get(field):
            errors.append(f"digest is missing its '{field}: ...' line")
    if meta.get("Layer") and meta["Layer"].lower() not in DIGEST_LAYERS:
        errors.append(f"digest Layer must be one of {', '.join(DIGEST_LAYERS)}")
    if not body:
        errors.append("digest body is empty")
    words = len(body.split())
    if words > DIGEST_WORD_LIMIT:
        errors.append(
            f"digest '{meta.get('Source', '?')}' has {words} words; keep it at {DIGEST_WORD_LIMIT} or fewer"
        )
    return meta, body, errors


def retrievals(meta):
    """Map platform to the parts its copy retrieves instead of carrying."""
    out = {}
    for key, value in meta.items():
        if key.startswith("Retrieve "):
            out[key.split(" ", 1)[1]] = [part.strip() for part in value.split(",") if part.strip()]
    return out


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


def source_hash(text: str, contract: str | None = None, digests=()) -> str:
    parts = [normalize(d) for d in digests] + [normalize(text)]
    if contract:
        parts.append(normalize(contract))
    return sha("".join(parts))


def check(text: str, contract: str | None = None, digests=()):
    meta, sections, order, notes = parse(text)
    errors, warnings = [], []
    parsed_digests = []
    for digest in digests:
        d_meta, d_body, d_errors = parse_digest(digest)
        errors.extend(d_errors)
        parsed_digests.append((d_meta, d_body))
    if meta.get("Contract") and not contract:
        errors.append(f"Contract '{meta['Contract']}' is named but its file was not supplied")
    if contract and not meta.get("Contract"):
        errors.append("a contract file was supplied but the source has no 'Contract: ...' line")
    for field in META_FIELDS:
        if not meta.get(field):
            errors.append(f"missing metadata line '{field}: ...' before the first section")
    if meta.get("Layer") and meta["Layer"].lower() not in LAYERS:
        errors.append(f"Layer must be one of {', '.join(LAYERS)}")
    for platform, parts in retrievals(meta).items():
        if platform not in PLATFORMS:
            errors.append(f"Retrieve names unknown platform '{platform}'")
        for part in parts:
            if part in ALWAYS_LOADED:
                errors.append(f"'{part}' is always loaded and cannot be retrieved")
            elif part != "Contract" and part not in SECTIONS:
                errors.append(f"Retrieve names unknown part '{part}'")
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
    bodies = [(f"{m.get('Layer', '?')} digest", b) for m, b in parsed_digests]
    bodies += [(name, sections.get(name, "")) for name in SECTIONS]
    if contract:
        bodies.insert(len(parsed_digests) + 2, ("contract", normalize(contract)))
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
    meta["_digests"] = parsed_digests
    return meta, sections, notes, errors, warnings


def stamp(meta, digest, platform):
    included = "".join(
        f" Includes {m['Source']} version {m['Version']}." for m, _ in meta.get("_digests", [])
    )
    return (
        f"Generated from {meta['Source']} version {meta['Version']} "
        f"({meta['Layer']} layer, owner {meta['Owner']}), source hash {digest[:12]}, "
        f"for {PLATFORMS[platform][0]}.{included} Edit the source, not this copy."
    )


def pointer(meta, part, contract=None):
    if part == "Contract":
        heads = re.findall(r"^## (.+?)\s*$", normalize(contract or ""), re.M)
        label = "the full contract" + (f" ({', '.join(heads)})" if heads else "")
    else:
        label = f"the full {part} section"
    return f"Read {label} in {meta['Source']} through the brain gateway before work that depends on it."


def render(meta, sections, notes, digest, platform, contract=None):
    retrieved = retrievals(meta).get(platform, [])
    parts = [stamp(meta, digest, platform), ""]
    for d_meta, d_body in meta.get("_digests", []):
        parts += [f"## {d_meta['Layer'].capitalize()} digest", "", d_body, ""]
    for name in SECTIONS:
        body = pointer(meta, name) if name in retrieved else sections[name]
        parts += [f"## {name}", "", body, ""]
        if name == "Invariants" and contract:
            if "Contract" in retrieved:
                parts += ["## Contract", "", pointer(meta, "Contract", contract), ""]
            else:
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


def public_meta(meta):
    out = {k: v for k, v in meta.items() if not k.startswith("_")}
    out["digests"] = [{k: m.get(k) for k in META_FIELDS} for m, _ in meta.get("_digests", [])]
    return out


def render_all(source_text, platforms, contract=None, digests=()):
    """Return (report, {platform: text}) without writing anything."""
    meta, sections, notes, errors, warnings = check(source_text, contract, digests)
    report = {
        "source_hash": source_hash(source_text, contract, digests),
        "meta": public_meta(meta),
        "errors": errors,
        "warnings": warnings,
        "renderings": {},
    }
    texts = {}
    if errors:
        return report, texts
    for platform in platforms:
        name, unit, cap, target = PLATFORMS[platform]
        text = render(meta, sections, notes, report["source_hash"], platform, contract)
        size = measure(text, unit)
        report["renderings"][platform] = {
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
        texts[platform] = text
    return report, texts


def build(source_text, platforms, out_dir=None, contract=None, digests=()):
    report, texts = render_all(source_text, platforms, contract, digests)
    if out_dir is not None and texts:
        out_dir.mkdir(parents=True, exist_ok=True)
        for platform, text in texts.items():
            (out_dir / f"{platform}.md").write_text(text, encoding="utf-8")
        if not report["errors"]:
            (out_dir / "manifest.json").write_text(
                json.dumps(report, indent=2) + "\n", encoding="utf-8"
            )
    return report


def compare(expected: str, saved_text: str):
    saved = normalize(saved_text)
    result = {
        "match": saved == expected,
        "expected_sha256": sha(expected),
        "saved_sha256": sha(saved),
        "expected_chars": len(expected),
        "saved_chars": len(saved),
    }
    if not result["match"]:
        exp_lines, saved_lines = expected.split("\n"), saved.split("\n")
        for i, (a, b) in enumerate(zip(exp_lines, saved_lines)):
            if a != b:
                result["first_difference"] = {"line": i + 1, "expected": a, "saved": b}
                break
        else:
            result["first_difference"] = {"line": min(len(exp_lines), len(saved_lines)) + 1}
    return result


def verify(source_text, platform, saved_text, contract=None, digests=()):
    report, texts = render_all(source_text, [platform], contract, digests)
    if report["errors"]:
        return {"match": False, "errors": report["errors"]}
    return {**compare(texts[platform], saved_text), "errors": []}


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
    parser.add_argument(
        "--digest",
        type=Path,
        action="append",
        default=[],
        help="shared digest source to include, in order (organization, company, department)",
    )
    args = parser.parse_args(argv)
    source_text = args.source.read_text(encoding="utf-8")
    contract = args.contract.read_text(encoding="utf-8") if args.contract else None
    digests = [p.read_text(encoding="utf-8") for p in args.digest]
    platforms = args.platform or list(PLATFORMS)
    if args.verify:
        if len(platforms) != 1:
            parser.error("--verify needs exactly one --platform")
        saved = args.verify.read_text(encoding="utf-8")
        result = verify(source_text, platforms[0], saved, contract, digests)
        print(json.dumps(result, indent=2))
        return 0 if result["match"] else 1
    report = build(source_text, platforms, args.out, contract, digests)
    print(json.dumps(report, indent=2))
    return 1 if report["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
