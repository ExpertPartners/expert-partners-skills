---
name: workspace-instruction-builder
description: "Build or audit one canonical instruction set for any department or workspace, then generate size-checked ChatGPT, Claude, Claude Code, Codex and Factory copies with provenance and readback. Use when writing, repairing or porting project instructions. Marketing voice files still come from custom-instruction-builder."
allowed-tools: []
tier: plugin
zone: hands
status: live
inherits: operating-doctrine
brand-scope: null
feeds:
  - open-department-or-workspace
subtitle: "one canonical instruction source, rendered per platform"
---

# Workspace Instruction Builder

Build a department or workspace's instructions once, in one canonical source in its owning Drive brain, and generate every platform copy from it. This skill is the reusable companion to `open-department-or-workspace`, which calls it for its instruction steps. It does not open a workspace, change sharing or edit live Project settings on its own.

## Keep the marketing contract intact

`custom-instruction-builder` in brand-voice stays the only builder for the marketing workspace custom-instructions file, with its recovered original, seven fixed headings, word limits and voice summary. Do not restate, shorten or reorder that contract here. When the workspace is a marketing workspace, run that builder and its validator for the marketing file, name the file on the source's `Contract:` line and pass it with `--contract`. The renderer places it verbatim after Invariants and checks the rest of the source for rules it already states. Never claim a sales, operations, hiring, finance or other department edition of Cal's builder exists. Those originals are not recovered, and their absence is not a reason to reopen a closed source search.

## Layers and authority

Instructions sit in four layers. Lower layers add detail and never repeat or override a higher one.

1. Organization. HQ Organization Instructions, the HQ Rulebook and the Decision Log. The newest Decision Log entry wins.
2. Company. The company's Company Core canon.
3. Department. The owning C-suite seat's instructions.
4. Workspace. The focused workspace's own purpose, sources and first task.

Each instruction set names its own layer and points up to the layers above by document title. It carries only a short always-loaded invariant digest of the higher layers, not copies of them.

## 1. Read before drafting

Use the operating-doctrine Decision Log topic lookup for each affected rule, including former names and superseding decisions. Read the complete HQ Rulebook, the live Departments, Workspaces and Brain Folders map, the owning department's instructions and the existing instructions for this workspace, each to nextOffset null with version and digest retained. Read applicable Cal evidence before choosing method. Cal teaches that project instructions hold department-wide expectations, skills hold task mechanics and corrections live in one governing place. Do not attribute platform limits or precedence rules to Cal.

## 2. Audit contradictions first

Before writing, list every rule in the existing instructions with its section. Mark each as current, superseded (name the newer Decision Log entry), duplicated (name the governing copy) or out of layer (name the layer that owns it). Remove superseded and duplicated rules rather than appending corrections. Approval asks, save menus and wait-for-owner steps conflict with act by default unless a current decision still requires them. Keep such a rule only with that entry cited inline, as in (Decision Log 2026-11-20, Default action rule), which the HQ Rulebook keeps in force for Claude department and workspace Projects until their Week 4 decision rights are set.

## 3. Write the canonical source

Write one Markdown source with these metadata lines before the first section, then these sections in this order. The renderer rejects anything else.

- `Layer:`, `Owner:`, `Version:` and `Source:` (the Drive document's exact title), plus `Contract:` when a verbatim contract file is included.
- `Retrieve <platform>: Section, Contract` (optional, one line per platform). That platform's copy replaces the named sections, or the contract, with a pointer to read them in the source through the brain gateway. Use it to fit the ChatGPT counterpart under its cap. Role and owner, Invariants, Authority and precedence and Decision rights are always loaded and cannot be retrieved.
- Role and owner. Identity, owning seat, who it serves and the lasting work it owns.
- Invariants. At most 150 words of always-loaded rules from the layers above.
- Authority and precedence. Which sources win, by title, and the newest-decision rule.
- Decision rights. What the workspace decides alone and the one kind of question that goes to the founder.
- Knowledge routing. Read order, the brain gateway scope and folder, full page coverage and unavailable-source behavior. Route to sources by title. Read only what the task needs.
- Skill routing. Which installed skill handles which task. Mechanics stay in skills, not here.
- Working standards. Voice, house formatting, saving, confidentiality and Beautiful Human Experience, each stated once.
- Recovery. What to do when a read, tool or route fails.
- Platform notes (optional). One `###` subsection per platform, using the renderer's platform names. Only that platform's copy includes it.

Instructions never grant or widen access. Sharing, connectors and spending limits are set in platform controls and verified there.

## 4. Render, check and read back

Shared digests come first. Pass each organization, company or department digest with `--digest`, in layer order. A digest is a Doc whose native title is followed by `Layer:`, `Owner:`, `Version:` and `Source:` lines and then its body, under 150 words in all. The renderer skips the title, puts each digest under its own heading ahead of Role and owner, names it in the stamp, includes it in the source hash and fails on any rule the employee source repeats from it.

Run `scripts/render_instructions.py SOURCE --digest ORG --digest COMPANY --out DIR`. It fails on missing or misordered sections, duplicate rules, uncited approval-gate wording, access-widening wording, an over-long digest and any platform copy over its cap. Over-cap copies fail rather than truncate. Move detail into a retrieved source with a `Retrieve` line and rerender.

| Platform | Budget |
|---|---|
| ChatGPT Project (counterpart) | 7,000 characters |
| ChatGPT custom instructions | 5,000 characters |
| Claude Project | no published limit, size reported |
| Claude organization instructions | 3,000 characters |
| Claude Code | under 200 lines per file |
| Codex AGENTS.md | 32 KiB |
| Factory | under 80,000 characters |

Each copy starts with a stamp naming the source title, version, layer, owner, included digests and source hash. After saving a copy into a platform, read the whole saved value back and run `scripts/render_instructions.py SOURCE --platform NAME --verify SAVED`. A save acknowledgement is not readback.

## 5. Batch, propagate and check drift

`scripts/instruction_batch.py` runs the whole roster from the employee manifest in the Departments, Workspaces and Brain Folders map (the `EMPLOYEE_MANIFEST_V1` block, keyed by each employee's stable id, never by Project id). Keep the sources in one directory: `digests/organization.md`, `digests/company-<company>.md`, `digests/department-<department>.md`, and `employees/<id>.md` with `employees/<id>.contract.md` when the source names a Contract. Each employee gets the organization digest, its company's digest and, for department and workspace layers, its department's digest when one exists. Export every digest and source fresh from its Drive Doc before each run rather than reusing an earlier copy, so a digest refresh reaches every copy that includes it.

- `run MAP --sources DIR --out STATE [--scope S] [--live LIVE]` renders every target that changed or failed and writes `plan.json` with ready, unchanged, failed, changed_unexpectedly, out_of_scope and no_source lists. An employee whose manifest `source` is null is listed as no_source and left alone until its source is identified. A target saved and read back at the current rendering is skipped, so a rerun resumes where the last one stopped. Scope `shared:organization` or `shared:company:<c>` reaches only copies that include that digest, `department:<id>` one department, `employee:<id>` one employee. With `--live`, a saved target whose live text changed since its recorded save is stopped, never overwritten.
- `guard --out STATE --id ID --platform P --live REREAD` runs just before replacing one live copy. It exits 3 and marks the target changed_unexpectedly when the reread no longer matches the recorded save. Stop that target and report it.
- `record --out STATE --id ID --platform P --readback SAVED` compares the full readback with the rendering. A match records the save. A mismatch marks it failed, so the next run retries it.
- `drift MAP --sources DIR --live LIVE` lists every target as match, drift (with the first differing line), missing, unrenderable or no_source.

The batch never saves anything itself. Saves go through each platform's own route, with guard before and record after.

## 6. Prove with a real task

Run one representative real task from the workspace's own work with the rendered copy loaded, in a fresh session. Check that it routes to the right sources and skills, respects decision rights and produces work to the workspace's standard. Report the task, the evidence and any instruction change it caused. Six to eight real tasks give fuller coverage when the brief asks for it.

## 7. Save and report

Save the canonical source in the owning brain through `document-formatting-standard` and `deliverable-link`, updating an existing Google Doc in place. Keep rendered copies as generated output, never as a second source. Change live Project instructions only when the brief asks for it. Otherwise deliver the candidate and a diff against the live text. Report the source link, version, hash, each copy's size against its budget, the readback result and the real-task result.
