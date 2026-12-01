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

Read the current Decision Log and HQ Rulebook in full, the live Departments, Workspaces and Brain Folders map, the owning department's instructions and the existing instructions for this workspace, each to nextOffset null with version and digest retained. Read applicable Cal evidence before choosing method. Cal teaches that project instructions hold department-wide expectations, skills hold task mechanics and corrections live in one governing place. Do not attribute platform limits or precedence rules to Cal.

## 2. Audit contradictions first

Before writing, list every rule in the existing instructions with its section. Mark each as current, superseded (name the newer Decision Log entry), duplicated (name the governing copy) or out of layer (name the layer that owns it). Remove superseded and duplicated rules rather than appending corrections. Approval asks, save menus and wait-for-owner steps conflict with act by default unless a current decision still requires them. Keep such a rule only with that entry cited inline, as in (Decision Log 2026-11-20, Default action rule), which the HQ Rulebook keeps in force for Claude department and workspace Projects until their Week 4 decision rights are set.

## 3. Write the canonical source

Write one Markdown source with these metadata lines before the first section, then these sections in this order. The renderer rejects anything else.

- `Layer:`, `Owner:`, `Version:` and `Source:` (the Drive document's exact title), plus `Contract:` when a verbatim contract file is included.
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

Run `scripts/render_instructions.py SOURCE --out DIR`. It fails on missing or misordered sections, duplicate rules, uncited approval-gate wording, access-widening wording, an over-long digest and any platform copy over its cap. Over-cap copies fail rather than truncate. Move detail into a retrieved source and rerender.

| Platform | Budget |
|---|---|
| ChatGPT Project | target 7,000 characters, cap 8,000 |
| ChatGPT custom instructions | 5,000 characters |
| Claude Project | no published limit, size reported |
| Claude Code | under 200 lines per file |
| Codex AGENTS.md | 32 KiB |
| Factory | under 80,000 characters |

Each copy starts with a stamp naming the source title, version, layer, owner and source hash. After saving a copy into a platform, read the whole saved value back and run `scripts/render_instructions.py SOURCE --platform NAME --verify SAVED`. A save acknowledgement is not readback.

## 5. Prove with a real task

Run one representative real task from the workspace's own work with the rendered copy loaded, in a fresh session. Check that it routes to the right sources and skills, respects decision rights and produces work to the workspace's standard. Report the task, the evidence and any instruction change it caused. Six to eight real tasks give fuller coverage when the brief asks for it.

## 6. Save and report

Save the canonical source in the owning brain through `document-formatting-standard` and `deliverable-link`, updating an existing Google Doc in place. Keep rendered copies as generated output, never as a second source. Change live Project instructions only when the brief asks for it. Otherwise deliver the candidate and a diff against the live text. Report the source link, version, hash, each copy's size against its budget, the readback result and the real-task result.
