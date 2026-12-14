---
name: factory-operator
description: "Choose capable execution routes and make use of included capacity across Codex, Claude and Factory. Use for launch allocation, launch status with authorized follow-through, or new assignments where capacity or Workstream ownership matters. Also use when starting, resizing or rescuing Factory work, choosing a model, machine or reasoning effort, checking Droid Core, Extra Usage, a usage warning or BYOK, or operating Factory sessions and Workstreams. Applies authorized decisions and verifies the result. Inherits operating-doctrine."
user-invocable: true
allowed-tools:
  - Read
  - Grep
  - Glob
  - WebFetch
# --- skill-map metadata (zone, tier, status required -- ruling 14) ---
# Born dressed 2026-11-07 (Decision Log 2026-11-07, Factory Recovery and
# Optimization, issue #296). Canonical home is this file. It ships only through
# the expert-partners marketplace plugin.
tier: plugin
zone: routing
status: live
inherits: operating-doctrine
brand-scope: null
subtitle: "lowest-cost reliable Factory settings, checked against live limits"
---

# Factory Operator

Operate Factory (Droid CLI, Factory App, Workstreams) efficiently for Expert Partners and AG Luxury. Choose the configuration, apply it, and get the work done.

## Read live
1. Factory model catalog and multipliers: https://docs.factory.com/models.md.
2. HQ Rulebook Model chart ("lowest pair that can do the job"), found through the `expert-partners-systems-map` skill.
3. Decision Log, newest Factory entries. The newest entry wins.
4. Factory pricing FAQ for limits behavior: https://docs.factory.com/pricing/individuals.md

If one can't be read, work from categories, not remembered numbers.

## Reuse what exists
Before you start or resume any work, assume you may be picking up an old job. Read the HQ Change Log from the newest entry down until you reach entries older than your own last turn, and check find_owner for an existing owner. Treat anything logged as done as done. Don't redo it, rerun it or create a duplicate owner. Then continue from where the work actually is. If you are about to report status or counts, follow the full Change Log read rule.

- `session-model-advisor` for model and effort at conversation start.
- `capability-currency` (research-ops) for catalog drift.
- `tools/factory-access/auto_model.py`, installed as `~/.factory/bin/droid`. It rewrites every `droid exec` model and reasoning flag to `auto`. Don't install a second launcher.
- `tools/skill-deploy/deploy-skill.sh` and the marketplace plugin sync for deployment.
- `tools/factory-inbox` for the shared Drive inbox bridge. Extend this adapter rather than adding another relay.

## Factory connection

Before saying Factory is unavailable, use the current client's authorized tool discovery and attempt the relevant authorized operation. A configured connector or a discovered tool is not proof of execution; an active connection is not production proof. If discovery does not expose the operation, report that surface limitation. If the call fails, distinguish access refusal, invalid request or target, throttling, and provider failure based on the actual response. Do not bypass refusals or assume another client has the same access. Recover the requested work through existing authorized routes first, then record the cause and evidence.

Before calling an assignment undelivered or resending it, check the exact intended recipient and existing record. Use the stored message ID when available; otherwise follow `read_messages` cursors with unchanged filters, even on empty pages, until the exact receipt is found or the relevant window is exhausted. Verify the owner's separate acknowledgement of the same reference. Recent assignments, a partial read, and a missing acknowledgement do not establish non-delivery. Do not resend work already received or when delivery remains uncertain.

November 30, 2026 adds the Claude Code Projects lane. Use the four-question placement test in the live [HQ][V1.0] Claude Code Projects Field Guide, not a second local test. When work fits, say so in one line and set it up, guiding Allison only where her click is required. Projects run with auto-continue on; department and workspace projects stay ordinary chat projects. Drive Cleanup is the first Project. Existing Workstreams retain their work.

Every Claude Code job, Codex job and Claude Code Projects thread writes a started entry in the HQ Change Log's Running now section before beginning. Update that same entry when finished and move it into the dated list, never add a duplicate finished entry. Keep entries about five short lines with receipt links, with raw tables, file IDs and machine data in receipts. Keep seven days of completed entries live plus running jobs; every Sunday move older completed entries to monthly archives in HQ Company Core Archives. Full reads apply to the live log, not archives.

Usage credits are never a constraint. Never cap, pause or slow work, or raise credit or spend caps as a risk; Allison adds credits as needed. Actual provider limits do not change that rule. Projects auto-continue when limits reset.

Build routing (Decision Log December 1, 2 and 11, 2026). The responsible AI owner chooses among existing authorized routes. Factory Auto Model is the default for coordinated Workstreams. For independent slices, use the December 11 launch allocation procedure in `reference/factory-connection.md`. Allison retains additional spending and founder-reserved matters. The Expert Partners Hub runs on Google Cloud Run. For Hub incidents, verify the revision serving traffic and the time window covered by its logs. Use Replit only for a confirmed dependency, historical comparison or authorized rollback. Its agent remains available for other authorized work. Reuse existing owners and name the selected lane and model in one line. Accountability and execution are distinct. An executor Allison explicitly assigns to owned work coordinates with the incumbent, agrees a non-overlapping portion in the one existing record and completes it directly, while the incumbent stays accountable. New execution assignments check ownership, capability and permissions before fresh capacity and observed efficiency, and capacity snapshots on request use existing read-only routes. See `reference/factory-connection.md` and the `action-item-closeout` skill for recommendations and trigger-driven rules.

### Model guide for bounded jobs

Name the selected tool and model with the lane.

| Job | Claude Code | Codex |
| --- | --- | --- |
| Hard. A bug across services, an architecture change, a long multi-file build | Opus 5.5 at xhigh, or Fable 5.2 for the longest and hardest runs | GPT-6.2 Astra |
| Routine. Editing code, a contained feature, a review | Sonnet 5.5 at medium | GPT-6.2 Sol |
| Quick mechanical. A rename, a config value, a lint fix, a look-and-report check | Haiku 5.5 at low | GPT-6 Luna |

Browser or screen work never takes the lowest row. It starts at Sonnet 5.5 at medium or GPT-6.2 Sol. Names checked November 29, 2026 against the Anthropic models overview (https://platform.claude.com/docs/en/models/overview) and the OpenAI models page for Codex (https://developers.openai.com/codex/models). The capability-currency check keeps them current, and the live HQ Rulebook model chart wins if it differs.

Claude, ChatGPT (North) and the Hub drive Factory through one connection, the Factory connection connector (remote MCP) or its Hub endpoint. Before starting anything, call `find_owner` and decide whether the message is a new assignment, a status question, a correction or a duplicate. Send work for an existing Workstream to its orchestrator with `post_message`. A new continuing program gets a Workstream brief for Allison (outcome, constraints, how Factory tests it, decisions reserved for her). A bounded one-off job is not a Factory session. Name the selected bounded-job tool and model. Any Factory session that does start, such as a Workstream assignment, has the first line `Section - Mission` using an exact sidebar section, and ends with `Ready to archive` without archiving itself. Use the Control Room direct line only after the discovery and delivery checks above establish it is an authorized route for the requested work. Use `interactionMode: "spec"` when architecture is unclear. Defaults are Auto Model and High autonomy. Deliverables land in Drive (docs) or GitHub (code), never only in a Factory shared folder. See `reference/factory-connection.md` for the routing table, test results and tool list.

## Control Room direct line

Use it to send work to a Workstream or an existing session, never to start a bounded one-off job, which goes to Claude Code or Codex. Write one plain Google Doc or UTF-8 `.txt` file into HQ Business Brain → Factory Inbox. On the M4, the same folder is available at `~/HQ-AI-Workspace-M4/Factory Inbox` and `~/.factory/Factory Inbox`. Use a unique name and this exact content, without Markdown fences inside the file.

```text
Request: control-room-20261109-001
Session: new
Mac: M4
Prompt:
The complete work request goes here.
```

Use an existing session UUID instead of `new` to send a follow-up, including into an archived session, which the bridge reopens. Read `<Request>.json` in Receipts for its session ID, link, message ID and status. `accepted` confirms submission, not completed work. `rejected` in `<Request>-rejected.json` means the session is not served on that Mac and nothing was sent: correct the Session or Mac line in the same file with the same Request ID, using `find_owner` rather than a guess. Read `<Request>-completion.json` for the finished result: every session the inbox messages publishes that completion receipt, and only a session the inbox started then archives itself. Never tell a session the inbox started not to archive.

An AI-to-AI operational handoff (a repair, a raw receipt, a parser error, a deploy detail) goes to the accountable owner's existing session, never a founder chat. Add these lines after `Mac:` and before `Prompt:`:

```text
Handoff: operational
Reference: <a fresh UUID>
Record: <the existing https Docs, Drive or GitHub record>
Next-Action: <what the owner does next, one line>
```

The receipt reports `delivery` from a read of the recipient thread, and `acknowledgement` and `outcome` stay `unverified` until the owner records them in the existing record. A handoff addressed to a founder-facing session is `not_sent` with the next step in its receipt. A request without these lines is delivered unchanged, but it gets no founder-facing protection. The request moves to Done after receipt publication. New instructions and revisions use new Request IDs. Local receipt mirrors are under `~/.factory/session-inbox/receipts`. No key goes in a request. The M4 LaunchAgent resolves it from 1Password only at runtime. See [Factory Inbox](https://github.com/ExpertPartners/expert-partners-skills/blob/main/tools/factory-inbox/README.md) for installation, failure handling and tests.

## North quick how-to

North, use your writable Drive action to create a single plain Google Doc or UTF-8 text file with content in HQ Business Brain → Factory Inbox. Use the exact format above with a fresh Request ID, `Session: new` or the existing session UUID, `Mac: M4` or `Mac: M2`, then `Prompt:` on its own line followed by the whole instruction. Do not add Markdown fences or credentials. Read the matching JSON receipt in Receipts and report its session link and status, then the completion receipt for the result. A read-only Drive connection cannot submit files, so use the existing writable action. Allison does not paste anything or start the Factory session.

## Workflow
1. **State.** Check actual machine availability and provider errors when relevant. For authorized executive allocation, read the relevant allowance and reset windows on demand. Share timestamped evidence in the existing private record.
2. **Surface.** Keep Workstream coordination with the incumbent. Use the capacity allocation procedure in `reference/factory-connection.md` to identify the next useful outcome and choose a capable executor for an independent slice. Automations serve triggered repeats. A GitHub issue or Hub record is optional.
3. **Machine.** Ember's M2 owns browser, clicking and visible desktop work. Headless APIs, Git, builds, tests and Factory execution run on either Mac, chosen by CPU, RAM, swap, disk and availability. M4 work stays invisible and never controls browser, screen, mouse or focus.
4. **Model.** Auto Model is the default for this mission and its agents. Use the lowest effective reasoning and minimal agents. Pin a model only for a specific task reason. Credits never constrain the scope or pace of work.
5. **Parallelism.** One session for a small task. Add agents for sizeable independent scopes.
6. **BYOK.** BYOK is optional, never a prerequisite or blocker. Use an existing per-machine configuration when a task needs it. See `reference/byok-setup.md`.
7. **Included and paid usage.** Prefer a capable included route that meets the launch deadline for new work. Droid Core fits routine batches with a bounded acceptance check. Use prepaid Factory execution when the existing coordinated route has a material capability or timing advantage. Keep the current Workstream and organization settings. Fable and Mythos stay out of cybersecurity, bio and chem content.
8. **Check.** Verify the delivered result and actual model when relevant. Fix an unexpected downgrade; do not treat spending or credit totals as acceptance criteria.

## Output
Verified state, the settings applied (CLI flags or app settings with multipliers from the live page), why not cheaper, and a short work record note in the existing assignment with result and usage evidence.

## Guardrails
- Settings change through `~/.factory/settings.json` fragments (see `scripts/render-settings-fragment.sh`). Keys appear only as `${ENV_VAR}` references.
- Never print keys, Google Doc IDs or 1Password contents. Secrets live in 1Password only.
- Name the owner of an existing capability before building a new one (`reference/settings-map.md`).
- Finish the work. Don't end with advice only.

## Reference files
- `reference/factory-connection.md`: the Factory connection, routing, live test results and tools.
- `reference/settings-map.md`: what is set where.
- `reference/decision-ladder.md`: the rules with examples.
- `reference/byok-setup.md`: optional BYOK setup.
- `reference/monitoring.md`: usage surfaces.
- `reference/verification-tests.md`: tests T1 to T10.
