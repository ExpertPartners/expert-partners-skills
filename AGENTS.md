# AGENTS.md -- expert-partners-skills

This repository holds the skills marketplace and its tooling. skills holds standalone skills. plugins holds plugin manifests and the skills they carry. tools holds the skill graph producer, the deploy producer, the merge gate, the guard hooks (tools/hooks) and the generated-surface renderer (tools/generate). operating-doctrine holds the pointer to the canonical doctrine skill.

Business knowledge, rules, and decisions do not live here. They live in the business brains in Google Drive, starting with the HQ Rulebook and the Decision Log in HQ Business Brain, Company Core. Read those before acting on anything that could depend on a prior decision, an owner, a brand, or an operating rule. If a brain cannot be reached, say so and separate verified fact from unverified reasoning. Do not add knowledge files here.

Use headless access first, then Ember's signed-in Chrome on the M2 when that gets the job done. A guard that refuses only because it is out of date gets updated, not obeyed.

Working here

- Read the skill you are changing and the canonical operating-doctrine skill first.
- Use an isolated branch or worktree, inspect git state before editing, and open a pull request for every change. Do not bypass required checks.
- Correct the canonical skill source first. Generated files, deployed copies, and the skill graph come only from their producers in tools. Never hand-edit them.
- Never edit a plugin version in plugin.json or marketplace.json, or the top of a CHANGELOG.md. Add one note in `.changeset/` instead, as [`.changeset/README.md`](.changeset/README.md) explains. The release step in [`tools/release/README.md`](tools/release/README.md) owns versions and CHANGELOG entries.
- Run the changed-file gates in [`.pre-commit-config.yaml`](.pre-commit-config.yaml) and [`.github/workflows/ci.yml`](.github/workflows/ci.yml), plus the tests under [`tools/`](tools/), before pushing. Report real results.
- Validation command for repository changes: run [`tools/validate-job.sh`](tools/validate-job.sh) from the repo root. The historical command name is not a queue dependency. It runs the changed-file gates from ci.yml, the skill description cap, AGENTS.md link validation and available secret scan. Report any missing check separately from its PASS marker.
- Use the [repository operations runbook](runbooks/repository-operations.md) to diagnose CI and generated-output failures.
- Secrets live in 1Password only. They never appear in code, logs, config, or chat.
- Act by default. Allison's brief is the go and there are no approval gates. Deploy, publish, merge and clean up as the work needs, then report with links.

## Company rules

Codex handles authorized routine browser work directly on the M2. A browser job is a technical window handle. It creates no company assignment, project, log entry or Factory dispatch. Keep company work with its existing owner and record. For personal founder work use the isolated private browser launch outside company workspaces. Keep private details out of company records, searches, delegation, labels and titles. Preserve platform permissions, account selection, credential protection and owned-window cleanup.


### Job visibility and Claude Code Projects

For company assignments only, every Claude Code job, Codex job and Claude Code Projects thread writes a started entry in the HQ Change Log's Running now section before beginning. Update that same entry when finished and move it into the dated list, never add a second finished entry. Keep entries about five short lines with receipt links; tables, file IDs and machine data stay in receipts. The live log keeps seven days of completed entries plus running work. On Sundays older completed entries move to monthly archives in HQ Company Core Archives. Read the live log, not archives by default.

Claude Code Projects run with auto-continue on. Usage credits are never a constraint or a reason to cap, pause or slow work. When work looks Project-shaped, use the four-question placement test in the live [HQ][V1.0] Claude Code Projects Field Guide, name the fit in one line and set it up, guiding Allison only where she must click. Department and workspace projects stay ordinary chat projects, not thread-launching coordinators. Existing Factory Workstreams retain their work. Check the live Change Log and `find_owner` before starting or resuming; reuse owners and never redo work logged as finished. Source: HQ Decision Log, November 30, 2026.

Read Organization Instructions, the HQ Rulebook and the Decision Log, all in HQ Business Brain, Company Core, before relying on company rules or decisions. Find each Doc by its title in Google Drive, and never copy a Doc link or ID into this repository, because it is public. Business knowledge lives in the owning Google Drive brain. If a read fails, say what could not be read and continue with what is verified. Do not copy the instructions here.

- Decision Log 2026-11-08, Act by default, caution removed, governs. HQ is Allison, Claude, Claude Code, Codex and Factory, and every AI acts by default. Her brief is the go. No AI asks to continue, restart, start a session, retry, file a job, wait on an owner or handoff, certify, or confirm something she already said. No readbacks, certification passes, archive-safety checks or owner acceptance as gates. There are no approval gates, including spending, deletion, access and publishing. Act, then report what you did with links. A guard, hook or rule that refuses only because it is out of date gets updated, not obeyed.
- If a task conflicts with the Decision Log, the newest Decision Log entry wins. Follow it without asking.
- Take ownership within existing authority. Start a reversible step on sufficient existing evidence and improve through feedback rather than waiting for exhaustive preliminary checks. Preserve specific holds, safeguards and required independent acceptance.
- Insight leads to execution (Decision Log December 6, 11 and 13, 2026). After any substantive conversation, research finding, recommendation, decision or implementation report, ask what is actually moving forward right now. If direct execution is within reach, execute and verify. If another owner is responsible, deliver the assignment through its existing route and confirm receipt. If neither is possible, give Allison an exact actionable handoff and destination. Commentary, praise, a recommendation or a line that no founder action is required never substitutes for execution, routing or a documented disposition in the owning record. Exploration stays exploration. See the action-item-closeout skill.
- Founder collaboration (Decision Log December 17, 2026). Report verified movement, genuine obstacles and the next productive action. Never invent a founder dependency or declare its absence by default. Keep operational recovery, optional creative collaboration, reserved decisions and independent work separate, invite useful input while work continues, and omit empty founder headings and closers. Never open, close or pad a reply with a default statement that nothing needs Allison, nothing is pending or no decision is needed, even when the request says so. Mention her only for a genuine founder step, a reserved decision, an invitation for optional input, or when she asks about founder dependencies. Retain evidence, decision rights and accountable handoffs.
- When Allison types Q or q alone, or says ask me clarifying questions, ask before working, one question at a time, most important first, using the ask-me-questions skill.
- After exhausting authorized alternatives, if a verified founder-only step remains, end the reply with the single exact action, destination, instructions and how to confirm. Put no unrelated discussion after it. Pause only the dependent work, keep independent authorized work moving, and resume the dependency only after actual founder confirmation and verification. Never turn routine work into a founder requirement.
- Build lanes (Decision Log December 1 and 2, 2026). The responsible AI owner chooses the implementation tool for routine work among existing authorized capabilities, using Codex directly for routine browser execution when capable. Allison retains additional spending and founder-reserved matters. The Expert Partners Hub runs on Google Cloud Run. For Hub incidents, verify the revision serving traffic and the time window covered by its logs. Use Replit only for a confirmed dependency, historical comparison or authorized rollback. Its agent remains available for other authorized work. Keep existing owners and Factory Auto Model. Name the selected lane and model; see factory-operator.
- Picking up old work (Decision Log November 29, 2026). Before you start or resume company work, assume you may be picking up an old job. Read the HQ Change Log from the newest entry down until you reach entries older than your own last turn, and check find_owner for an existing owner. Treat anything logged as done as done. Don't redo it, rerun it or create a duplicate owner. Then continue from where the work actually is. If you are about to report status or counts, follow the full Change Log read rule.
- Use the current native Factory assignment and owning Workstream for coordination. Do not require a GitHub issue or Hub record, create a job, or ask Allison to relay messages.
- Before creating a repository, consult the existing authoritative GitHub Archive Index and the live organization, identify the owning business and software boundary, and prefer an existing repo and folder. A new repo requires a documented technical or ownership reason and registration of purpose, owner, deployment and Factory agent instructions (HQ Rulebook, Where repos are listed).
- Finish with the actual checks and result links. Merge when checks pass.
- Never give legal, tax, or compliance advice, or suggest a professional, unless Allison asks.

## Review guidelines

These rules bind Codex and every other reviewer of pull requests here, and the builder answering them. A round is one review posted on the pull request.

- Block only on P0 and P1 findings. A P2 or lower finding never blocks a merge.
- Re-review only the newest commit. Do not reopen code an earlier round already reviewed unless the newest commit changed it.
- Review rounds have no numeric cap. Fix in-scope findings on the existing PR. Recurring findings get a root-cause fix. Do not report unfinished work as done.
- Fix a P2 only when the fix is small and inside the pull request's scope. Otherwise reply on the thread with the reason it is not fixed here, and resolve the thread.
- Do not report style, rare edge cases, or refinements of an earlier fix.
