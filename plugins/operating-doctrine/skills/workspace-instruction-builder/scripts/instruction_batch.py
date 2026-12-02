#!/usr/bin/env python3
"""Batch-render every employee's instructions from the map manifest.

The manifest is keyed by each employee's stable identity from the
Departments, Workspaces and Brain Folders map, never by a Project ID. Runs are
resumable: an unchanged target that was saved and read back is skipped, a
failed or changed one is rendered again, and a target whose live text changed
since its last recorded save is stopped instead of overwritten. Because each
rendering composes the shared digests with the employee's own source, a change
reaches exactly the copies that include it.

Sources directory layout:
  digests/organization.md, digests/company-<company>.md, digests/department-<department>.md
  employees/<id>.md and, when the source names a Contract, employees/<id>.contract.md
Live readbacks, when supplied, are <live>/<id>/<platform>.md.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import render_instructions as ri  # noqa: E402

MAP_BLOCK = re.compile(r"EMPLOYEE_MANIFEST_V1_BEGIN(.*?)EMPLOYEE_MANIFEST_V1_END", re.S)
ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def load_manifest(path: Path):
    text = path.read_text(encoding="utf-8")
    block = MAP_BLOCK.search(text)
    data = json.loads(block.group(1) if block else text)
    errors, seen = [], set()
    for emp in data.get("employees", []):
        eid = emp.get("id", "")
        if not ID_PATTERN.match(eid):
            errors.append(f"employee id '{eid}' is not a stable lowercase identity")
        if eid in seen:
            errors.append(f"employee id '{eid}' appears twice")
        seen.add(eid)
        if emp.get("layer") not in ri.LAYERS:
            errors.append(f"{eid}: layer must be one of {', '.join(ri.LAYERS)}")
        for dest in emp.get("destinations", []):
            if dest.get("platform") not in ri.PLATFORMS:
                errors.append(f"{eid}: unknown platform '{dest.get('platform')}'")
    if errors:
        raise SystemExit("manifest errors:\n" + "\n".join(errors))
    return data["employees"]


def digest_file(sources: Path, key: str) -> Path:
    if key == "organization":
        return sources / "digests" / "organization.md"
    kind, name = key.split(":", 1)
    return sources / "digests" / f"{kind}-{name}.md"


def includes(emp, sources: Path):
    keys = ["organization", f"company:{emp.get('company')}"]
    if emp.get("layer") in ("department", "workspace") and emp.get("department"):
        keys.append(f"department:{emp['department']}")
    return [k for k in keys if digest_file(sources, k).exists()]


def in_scope(emp, scope, sources):
    if not scope or scope == "all":
        return True
    kind, _, name = scope.partition(":")
    if kind == "shared":
        return name in includes(emp, sources)
    if kind == "department":
        return emp.get("department") == name
    if kind == "employee":
        return emp["id"] == name
    raise SystemExit(
        f"unknown scope '{scope}'; use shared:<digest>, department:<id> or employee:<id>"
    )


def expected(emp, platform, sources: Path):
    src = sources / "employees" / f"{emp['id']}.md"
    if not src.exists():
        return {"errors": [f"source missing at {src}"]}, None
    contract_path = sources / "employees" / f"{emp['id']}.contract.md"
    contract = contract_path.read_text(encoding="utf-8") if contract_path.exists() else None
    digests = [digest_file(sources, k).read_text(encoding="utf-8") for k in includes(emp, sources)]
    report, texts = ri.render_all(src.read_text(encoding="utf-8"), [platform], contract, digests)
    return report, texts.get(platform) if not report["errors"] else None


def load_state(out: Path):
    path = out / "state.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"targets": {}}


def save_state(out: Path, state):
    out.mkdir(parents=True, exist_ok=True)
    (out / "state.json").write_text(
        json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def rendered_path(out: Path, eid, platform):
    return out / "renders" / eid / f"{platform}.md"


def live_text(live: Path | None, eid, platform):
    if live is None:
        return None
    path = live / eid / f"{platform}.md"
    return path.read_text(encoding="utf-8") if path.exists() else None


def run(manifest: Path, sources: Path, out: Path, scope=None, live: Path | None = None):
    employees = load_manifest(manifest)
    state = load_state(out)
    plan = {
        "ready": [],
        "unchanged": [],
        "failed": [],
        "changed_unexpectedly": [],
        "out_of_scope": [],
        "no_source": [],
    }
    for emp in employees:
        for dest in emp.get("destinations", []):
            platform, key = dest["platform"], f"{emp['id']}/{dest['platform']}"
            if not in_scope(emp, scope, sources):
                plan["out_of_scope"].append(key)
                continue
            if emp.get("source") is None:
                # The map lists the employee before its instruction source is identified.
                plan["no_source"].append(key)
                continue
            prior = state["targets"].get(key, {})
            report, text = expected(emp, platform, sources)
            if text is None:
                state["targets"][key] = {**prior, "status": "failed", "errors": report["errors"]}
                plan["failed"].append(key)
                continue
            digest = ri.sha(text)
            if prior.get("saved_sha") == digest:
                plan["unchanged"].append(key)
                continue
            current = live_text(live, emp["id"], platform)
            if (
                prior.get("saved_sha")
                and current is not None
                and ri.sha(ri.normalize(current)) != prior["saved_sha"]
            ):
                state["targets"][key] = {
                    **prior,
                    "status": "changed_unexpectedly",
                    "expected_sha": digest,
                }
                plan["changed_unexpectedly"].append(key)
                continue
            path = rendered_path(out, emp["id"], platform)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            state["targets"][key] = {
                **{k: v for k, v in prior.items() if k != "errors"},
                "status": "ready",
                "expected_sha": digest,
                "size": ri.measure(text, ri.PLATFORMS[platform][1]),
                "destination": {k: v for k, v in dest.items() if k != "platform"},
            }
            plan["ready"].append(key)
    save_state(out, state)
    (out / "plan.json").write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    return plan


def guard(out: Path, eid, platform, current: str):
    """Reread check just before a save replaces the live text."""
    state = load_state(out)
    key = f"{eid}/{platform}"
    prior = state["targets"].get(key, {})
    if prior.get("saved_sha") and ri.sha(ri.normalize(current)) != prior["saved_sha"]:
        prior["status"] = "changed_unexpectedly"
        state["targets"][key] = prior
        save_state(out, state)
        return {"proceed": False, "reason": "live text changed since the last recorded save"}
    return {"proceed": True}


def record(out: Path, eid, platform, readback: str):
    state = load_state(out)
    key = f"{eid}/{platform}"
    path = rendered_path(out, eid, platform)
    if not path.exists():
        raise SystemExit(f"no rendering for {key}; run the batch first")
    result = ri.compare(path.read_text(encoding="utf-8"), readback)
    prior = state["targets"].get(key, {})
    if result["match"]:
        state["targets"][key] = {**prior, "status": "saved", "saved_sha": result["saved_sha256"]}
    else:
        state["targets"][key] = {
            **prior,
            "status": "failed",
            "errors": ["readback does not match the rendering"],
        }
    save_state(out, state)
    return result


def drift(manifest: Path, sources: Path, live: Path):
    rows = []
    for emp in load_manifest(manifest):
        for dest in emp.get("destinations", []):
            platform = dest["platform"]
            row = {"id": emp["id"], "platform": platform}
            if emp.get("source") is None:
                rows.append({**row, "status": "no_source"})
                continue
            report, text = expected(emp, platform, sources)
            current = live_text(live, emp["id"], platform)
            if text is None:
                row.update(status="unrenderable", errors=report["errors"])
            elif current is None:
                row.update(status="missing")
            else:
                result = ri.compare(text, current)
                row.update(
                    status="match" if result["match"] else "drift",
                    **{
                        k: result[k]
                        for k in (
                            "expected_sha256",
                            "saved_sha256",
                            "expected_chars",
                            "saved_chars",
                        )
                    },
                )
                if not result["match"]:
                    row["first_difference"] = result["first_difference"]
            rows.append(row)
    return {"rows": rows, "clean": all(r["status"] == "match" for r in rows)}


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("run", help="render every in-scope target that changed or failed")
    p.add_argument(
        "manifest", type=Path, help="map export with the employee manifest block, or its JSON"
    )
    p.add_argument("--sources", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--scope", help="shared:<digest>, department:<id> or employee:<id>; default all")
    p.add_argument(
        "--live", type=Path, help="current live readbacks, to stop targets edited elsewhere"
    )
    g = sub.add_parser("guard", help="reread check just before replacing one live copy")
    r = sub.add_parser(
        "record", help="record a save by comparing its full readback with the rendering"
    )
    for q in (g, r):
        q.add_argument("--out", type=Path, required=True)
        q.add_argument("--id", required=True)
        q.add_argument("--platform", required=True, choices=sorted(ri.PLATFORMS))
    g.add_argument("--live", type=Path, required=True, help="the live text just reread")
    r.add_argument("--readback", type=Path, required=True)
    d = sub.add_parser("drift", help="compare every live copy with its expected rendering")
    d.add_argument("manifest", type=Path)
    d.add_argument("--sources", type=Path, required=True)
    d.add_argument("--live", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "run":
        result = run(args.manifest, args.sources, args.out, args.scope, args.live)
        code = 1 if result["failed"] or result["changed_unexpectedly"] else 0
    elif args.command == "guard":
        result = guard(args.out, args.id, args.platform, args.live.read_text(encoding="utf-8"))
        code = 0 if result["proceed"] else 3
    elif args.command == "record":
        result = record(args.out, args.id, args.platform, args.readback.read_text(encoding="utf-8"))
        code = 0 if result["match"] else 1
    else:
        result = drift(args.manifest, args.sources, args.live)
        code = 0 if result["clean"] else 1
    print(json.dumps(result, indent=2))
    return code


if __name__ == "__main__":
    sys.exit(main())
