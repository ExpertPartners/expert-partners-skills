---
classification: public
---

# Factory connection

One service, three users. The Factory connection is a Cloudflare Worker that wraps the Factory Public API. Claude and ChatGPT (North) reach it as a remote MCP connector at `https://factory-connection.expert-partners.workers.dev/mcp`, signing in through Cloudflare Access with Allison's Expert Partners account only. The Expert Partners Hub reaches the same tools at `https://factory-connection.expert-partners.workers.dev/api` with a bearer token. Code lives in `connectors/factory-connection`.

## Routing every request

Decision Log December 1, 2 and 11, 2026. The responsible AI owner chooses among existing authorized execution routes. Use Factory Auto Model for coordinated Workstreams and apply the launch allocation procedure below to independent slices. Allison retains additional spending and founder-reserved matters. The Expert Partners Hub runs on Google Cloud Run. For Hub incidents, verify the revision serving traffic and the time window covered by its logs. Use Replit only for a confirmed dependency, historical comparison or authorized rollback. Its agent remains available for other authorized work. Decide what the message calls for before starting work.

| The message is | Do this |
| --- | --- |
| A status question ("where is X", "what is running") | `whats_running`, or `find_owner` then `read_messages` on the owner. Start nothing. |
| A launch review or new assignment with authorized follow-through | Identify the next unfinished launch outcome and apply the allocation procedure below. Use the same accountable owner and work record. |
| A correction to work already assigned | `find_owner`, then `post_message` to the session that owns it. Start nothing new. |
| A duplicate (the owner's recent assignments already cover it) | Say who owns it and what it is doing. Start nothing. |
| A new assignment for a continuing program that has a Workstream | `post_message` to that Workstream's orchestrator. Never start a parallel session. |
| Allison assigns another authorized executor to part of owned work | The executor coordinates with the incumbent, agrees a non-overlapping portion in the existing record and completes it directly. The incumbent stays accountable (below). |
| A new continuing program with no Workstream | Write a Workstream brief for Allison to start (below). Workstreams run on Auto Model. |
| A bounded one-off job | Not a Factory session. Name the lane in one line as a Claude Code or Codex job with the recommended model from the model guide in `SKILL.md`. The responsible AI owner picks the lane among capable routes (below). Never put balances or allowance figures in a public record. |
| A job whose architecture is unclear | Start it with `interactionMode: "spec"` first. |

Always call `find_owner` before starting anything. A match with kind `workstream-or-mission` is a Workstream orchestrator or mission that owns continuing work. Its `recentAssignments` are a short preview, not proof an assignment is missing. Use the exact recipient history and the recovery procedure in `SKILL.md` for any delivery claim.

### Accountable owner and executor

Decision Log, December 11, 2026: accountable ownership and execution responsibility are distinct.

- **One owner, one record.** Each piece of work has one accountable owner and one authoritative work record. Orchestrators keep accountability and may coordinate execution across authorized platforms by demonstrated capability, capacity and efficiency.
- **Assigned executors do the work.** When Allison explicitly assigns an authorized AI or environment (Codex, Claude Code or another supported surface) to work that an incumbent owns, that executor:
  - coordinates with the incumbent;
  - agrees a non-overlapping portion in the existing work record;
  - completes that portion directly.
- **No transfer by default.** The incumbent stays accountable. The executor does not take over the whole job, and it does not stop just because an incumbent exists or because Factory comes first. A handoff helps execution. It never replaces it.
- **Duplicates and conflicts are refused.** Work that duplicates or conflicts with the owner's current scope is rejected, and access, security, scope, independent acceptance and dedup checks still apply.
- **Real blockers get recovery, not abandonment.** A genuinely blocked executor uses an authorized recovery route and records the actual blocker or transfer in the same record. Responsibility for the outcome stays where it was.
- **Nothing new is created.** This adds no tracker, Workstream or approval gate.

### Choosing among capable routes

Capacity and surface fit help choose a route. They never reassign work.

- **Accountability stays put.** Work already owned keeps its accountable owner and work record. Allowance or usage figures alone never reassign ownership or move execution to another tool, model or account. An explicitly assigned executor still does its agreed portion, as described above.
- **Ownership, capability and permissions come first.** New execution assignments start with `find_owner`. Honor the owning Workstream, its permissions, the capability the work needs, its dependencies and its surface: M2 for browser and visible work, M4 for invisible background work. Only then use fresh capacity and observed efficiency to choose among the suitable routes (Decision Log, December 11, 2026). Active work does not move without a reason beyond capacity.
- **Compare only capable routes.** For each candidate, weigh tool availability, observed efficiency on similar tasks, and a fresh account-specific allowance with its reset time. Record each figure's source, the time it was read and the signed-in identity it belongs to. A value nobody read is unknown, not zero and not full.
- **Shared windows are one pool.** Surfaces that draw on the same account window share that one pool. Do not count them as separate capacity. A prepaid or extra-credit balance is separate from included windows.
- **A depleted window is an input, not a cap.** An included window at or near zero is one comparison input. It never caps, pauses or slows work, and it never justifies a purchase, reset, spending cap or approval gate (Decision Log, November 30, 2026). A dated snapshot describes one account at one time, never a company-wide total.
- **Retrieval hints.** For a known canonical document, a narrow Brain Gateway route may be passed as a hint. New or unmatched sources keep automatic discovery.
- **Gaps go to existing owners.** When ownership is unclear or no capable route exists, route to the existing owners and the Company Test Bench. Do not open a new project, dashboard or tracker.
- **Where figures live.** Dated allowance snapshots and measurements belong in the task's evidence receipt, not in this public repository.
- **Defaults still apply.** Factory Auto Model stays the default. These choices never weaken the duplicate, delivery or recipient-history checks above.

### Allocate the next launch assignment

Apply this on a launch progress review or a new assignment that calls for action. Put the nearest verified revenue or launch constraint first. Check the live Change Log, the incumbent's actual remaining work and the latest proof. A running badge or a stale title alone does not establish what is unfinished.

1. **Separate coordination from execution.** Keep sequencing across owners, systems, launch dependencies and release decisions in the current Factory Workstream when its coordination materially helps. For a bounded deliverable, define the exact inputs, allowed changes, acceptance checks and return location. Compare it with active work and ready evidence before assigning an executor. Separate evidence, analysis or a safe isolated test can move forward with the incumbent's coordination while its other work continues.
2. **Use available included capacity first for new work.** After checking ownership, access, tool fit, timing and acceptance, compare confirmed included capacity on eligible surfaces. Use reset timing when it affects the next launch milestone. Prefer the included route that can finish reliably in time. Reserve prepaid Factory execution for a material advantage, such as coordinating interdependent agents, answering a cross-system failure with the required access, or protecting a near-term release. Record that concrete advantage in the same assignment. Allowances guide new execution and never interrupt active work or impose a cap.
3. **Match the actual surface.** Use Codex or standalone Claude Code for bounded code, API and validation work. Use ordinary chats or workspace Projects for evidence review, decisions and drafts. Use Cowork where its existing tools and access fit the work. Apply the live Claude Code Projects Field Guide to new cloud coordination work and keep existing Factory Workstreams in place. Browser work follows the owned M2 route. Check the actual tool and account on the selected surface.
4. **Use Droid Core where it fits.** Consider it for short, repeatable evidence reads, routing and implementation checks with an explicit pass condition. Use it only if the required model and tools are available under the existing configuration and the output can be verified. The Core pool is separate from Standard and prepaid usage. Never assume exhaustion switches the account to Core. Validate the actual lane and result before relying on Core for launch coordination. Keep complex dependent work, ambiguous cross-system repairs and release authority with the proven routes and owners. Preserve Factory Auto and current organization settings.
5. **Carry the item through the existing rail.** When direct dispatch is supported, coordinate the precise non-overlapping slice with the incumbent and execute or dispatch it through the authorized route. Return the result and acceptance evidence to the same work record. When direct dispatch is unavailable, supply the exact platform (including Codex Local or Cloud), conversation name, model, effort, owner and a complete copy-ready instruction with inputs, boundaries, acceptance checks and return destination. Mark the brief ready, dispatched, blocked or complete using actual evidence. A brief cannot start the same work twice.

### Capacity snapshots on request

When an authorized executive AI asks what capacity is available, give a timestamped snapshot across providers.

- **Existing read-only routes only.** Use the connection's `get_factory_usage_limits({})` on founder OAuth, native `get_usage_limits` where the Codex host exposes it, and the signed-in Claude Usage view through the existing authorized route. Keep these observations retrievable for authorized executives in the incumbent's private evidence receipt. Use evidence from the current review rather than adding a monitor, dashboard or tracker.
- **Keep the measures apart.** Context window use, billed tokens and subscription allowances are different things. Say which one each figure is.
- **Count shared pools once.** Surfaces drawing on one account window are one row.
- **Show the edges.** Give reset times and extra or prepaid balances where the source supports them. Label stale, unavailable or unsupported values as such, with the time and identity each figure was read for.
- **Read, never change.** A snapshot never purchases credits, resets allowances, sets caps or removes plugins. Context efficiency and canonical tool discovery continue through their existing owners.

## Without the connection

After authorized discovery and a relevant authorized attempt where exposed, use the existing Factory Inbox route in `SKILL.md` if the current surface cannot do the work and the route is authorized. Do not use it to bypass a refusal or resend an unresolved assignment.

## Names and close-out

Every session and Workstream is named `Section - Mission`, using an exact sidebar section name from the HQ Rulebook (Control Room, Cal Library, Weeks 0 and 1, Week 2 Marketing, AG Marketing and Teaching, or the section opened for the current Cal week). Control Room holds Factory and Hub plumbing. Helper work uses subagents or headless `droid exec`, never a new sidebar session. Every session wraps its own work and ends with the exact line `Ready to archive`. No session archives itself or another session. Allison clicks archive. Workstreams are organized around missions, not calendar weeks.

The Cal implementation app lives inside the Hub with separate Expert Partners and AG Luxury workspaces, defined by Allison and North. Never build a competing weekly system in Factory.

## Workstream brief for Allison

Workstreams start in the Factory app, so a new continuing program gets a brief Allison starts herself. Give it these parts.

1. Outcome, the finished state in one or two sentences.
2. Constraints, including machines (Ember M2 for browser and visible work, Allison M4 for invisible background work), brand and repository.
3. How Factory tests it, the checks and evidence that prove each piece done.
4. Decisions reserved for Allison.
5. Where deliverables land, Drive for documents, GitHub for code.

## Defaults

Auto Model (`model: "auto"`) and High autonomy (`autonomyLevel: "high"`). Change them only for a task reason.

## Deliverables

Documents land in the owning Drive brain. Code lands in GitHub through a pull request. A Factory Workstream shared folder is working space, never the only home of a deliverable.

## Machines

The Workstream Defaults machine descriptions tell orchestrators where to route.

- Ember M2, signed-in Chrome, all browser and visible work, always on.
- Allison M4, invisible background work only, never touch the screen or browser.

Name either one as `M2` or `M4` in any tool.

## What the live tests showed (2026-11-09)

- A Workstream orchestrator can be found through the API, messaged, and its history read for duplicate checks. The Week 2-10 Document Creation orchestrator answered a status question through the API with its open assignment.
- Session Contents Sync is on for the organization, so messages stay readable when a Mac is offline. Reads of a session whose computer no longer exists succeeded.
- Posting to a session whose Mac is offline or asleep returns 503 "Failed to connect to session daemon" and nothing is queued. `start_and_watch` refuses an offline Mac up front.
- `archivedAt` set through the API is stored by Factory but the session stays in the app's active sidebar. Allison archives sessions in the app. No AI archives a session.
- The API has no title field. Factory names a session from its first message and may retitle it, so put `Section - Mission` on the first line.
- Mission mode started through the API ran a one-step task directly, with no plan approval pause and no agents.
- A brand new session can answer 404 to its first message for a second or two. The tools retry.

## Tool list

Sessions API: `list_sessions`, `create_session`, `get_session`, `update_session` (settings, tags, archivedAt), `delete_session`, `list_children` (attention, usage), `interrupt_session`, `read_messages`, `post_message` (images and files), `get_message`.

Helpers: `start_and_watch`, `watch_session`, `whats_running`, `find_owner`.

Computers: `list_computers`, `get_computer`, `computer_providers`, `computer_metrics`, `create_computer`, `update_computer`, `delete_computer`, `refresh_computer`, `restart_computer`, `retry_install_deps`.

CI Automations: `ci_scan`, `ci_list_jobs`, `ci_list_repositories`, `ci_list_repository_owners`, `ci_list_runs`, `ci_open_workflow_pr`.

Webhook automations: `list_automation_webhooks`, `trigger_automation_webhook`.

Agent Readiness: `list_readiness_reports`.

AutoWiki: `wiki_list`, `wiki_create`, `wiki_get`, `wiki_history`, `wiki_page`, `wiki_search`, `wiki_privacy`, `wiki_delete`.
