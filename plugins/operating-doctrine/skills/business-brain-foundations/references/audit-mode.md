# Audit mode, Business Brain Auditor

Audit the selected brain as it exists. Write a report, not corrections. This mode extends Foundations because the same live master, evidence, version rules and brain boundaries govern both filling and checking.

## 1. Establish the run

1. Read the live HQ Rulebook, newest decisions and owning brain. Perform the current shared-work preflight against the Ledger, gap dispositions, capabilities and existing owners. Reuse an existing audit's scope and evidence where still current, not its old conclusions.
2. Identify the selected brain, actual folder and department or workspace from the request and its existing context. Read the current department/folder map and live scopes to resolve HQ, EP and AG homes. Within AG keep Luxury/real-estate and Personal/influencer content distinct without assuming separate brains or Operations folders. Compatibility scope aliases and historical folders are not new owning homes. If scope cannot be determined, report the ambiguity instead of choosing a business or auditing an unrelated department.
3. Recover any unfinished save in the existing task/handoff before beginning a new run (section 4). Discover the live `[HQ][V1.0] Business Brain Blank Master Templates` folder by exact title through the authorized template route. Read its applicable blank-master document bodies on every run, not just a template summary, a cached copy, the nineteen-row baseline below or the target's ready-to-fill copy. Fully list the folder and applicable Case Studies children. Cite the folder ID and every master file ID, displayed version, Drive version, modifiedTime and read time. If required master content cannot be read, label the comparison INCOMPLETE and its dependent conclusions UNVERIFIED, never silently use an earlier run's master.
   Discover the target files, relevant department references, alternatives and filed workspace/custom instructions. Follow the skill's paged gateway read rules. A denied or withheld listing is incomplete coverage, not evidence that a file is missing.
4. Resolve the owning brain's Operations destination before saving. Do not send an EP or AG report to HQ Operations merely because HQ ran it. Record inaccessible destinations explicitly, preserve findings in the authorized task handoff and report that the Operations save is blocked. Do not silently substitute a folder or widen access.
5. Record the run time, brain, department, folder links, master version, source versions and actual read coverage. Instructions filed in Drive do not prove the live workspace has loaded them. Inspect the live configuration only through an authorized reachable route; otherwise mark runtime instructions unverified.
6. Before reading/comparing each source, capture its stable ID, version and modifiedTime in a before snapshot, including the master, selected copy, alternatives and instructions used. Preserve scope listings so additions/removals can be detected. Add newly discovered sources before reading them. Exclude the output report and task/handoff recovery record explicitly. After analysis and the report readback, re-fetch metadata for the same IDs and re-list the same scopes. Compare by ID, not name or count. Cover every scope root the audit read, recursively to the depth the audit listed, including Private and Outputs folders when they are in scope. Retry rate-limited or transient metadata reads (HTTP 429 or 5xx) with exponential backoff and a paced request rate until each ID resolves or a hard limit is reached; list any ID still unresolved as unreadable with its exact error. Include both snapshots and added, removed, changed and unreadable IDs in the filed report. Claim unchanged only when every covered source has identical ID, version and modifiedTime and the scoped inventories match. A changed/unreadable source means NO UNCHANGED PROOF, not an auditor edit accusation. Re-read affected evidence for a consistent comparison or report the incomplete interval. Never modify a source to make a snapshot match.

Use [the snapshot helper](audit_snapshot.py) through the existing authorized metadata reader. `collect_metadata(ids, read)` paces reads, retries HTTP 429 and 5xx seven times with exponential backoff and preserves every exhausted ID/error. It never writes a source or supplies a credential route. Re-list inventories through the same authorized route with the same retry policy, all pages, recording any listing error. Never synthesize a missing before row from a later read.

Pass `sourceSnapshots` to the evidence validator before commit and after final readback. It contains `expectedIds` (every source used), `excludedIds` (output/recovery only), and `before`/`after`, each with `capturedAt`, `items` (actual id/version/modifiedTime rows), `scopes` (complete scope-key to ID lists), `errors` and `scopeErrors`. Include recursive listings and root metadata in that declared coverage. The validator emits the full ID comparison, including sources omitted from the metadata arrays but present in a read/listed set. `sourceUnchanged: true` is rejected without complete matching snapshots. An honest `NO UNCHANGED PROOF` remains a deliverable result, not a reason to rerun an already accepted report. This checks supplied evidence, not automatic interception of every invocation.

## 2. Compare structure and content

Use the live master for exact sections and fields and [file structures](file-structures.md) for the routing baseline. Enumerate every expected piece even when absent. The nineteen-piece baseline is:

| Piece | Expected item |
| --- | --- |
| 01 | About Us |
| 02 | ICP |
| 03 | Products and Offerings |
| 04 | Testimonials |
| 05 | What Makes Us Unique |
| 06 | Founder Story |
| 07 | Bios |
| 08 | Mission and Values |
| 09 | Team Profiles |
| 10 | Org Chart and Decision Rights |
| 11 | FAQs |
| 12 | Pricing and Charging Structure |
| 13 | Key Links |
| 14 | Methodology and Frameworks |
| 15 | Brand Voice |
| 16 | Visual Brand |
| 17 | Words and Names |
| 18 | Brain Instructions |
| 19 | Case Studies, folder when the master specifies a folder |

Compliance is additional for EP and AG Luxury where applicable. HQ points to owning requirements, not new legal guidance. AG Personal applicability follows its live master and decisions, not inheritance from Luxury. Explain any master drift rather than silently dropping a baseline item. A Case Studies folder counts as a structural piece, but its presence does not prove it holds an authentic case. Read applicable children.

Customer Service FAQ List, Client Onboarding Process and Customer Service Reply Style Guide remain deferred Week 5 department support unless this run explicitly includes them. Do not count deferred items as missing baseline pieces. Distinguish common company foundations from department-specific references.

For each item record separate dimensions, not one misleading pass mark:

- Presence and type: present, missing within fully listed scope, wrong type, or unverified because access/listing is incomplete.
- Content: healthy for the checked requirements, thin, blank/template-only, conflicting, or unverified/unread. Read the body against required master fields, evidence and applicable instructions. Count placeholders and unsupported assertions as gaps. A title, file size or new modified date is never a content check.
- Naming and home: compare the current live naming rule, brain/department tag, version form, subject, sequence and destination with the actual name and location. Do not invent department codes. A blank master, a ready-to-fill copy and a filled draft are different roles, not automatically duplicates.
- Freshness: current against checked authority, stale with a cited superseding fact/decision, or unverified. Record modified time separately from the effective date of claims and owner review. Use an owner-defined review cadence if one exists and cite it. Without one, age is a review signal, not a made-up expiry threshold. A freshly formatted obsolete policy is still stale.
- Authority and review: approved knowledge, review draft, blank template or unknown, supported by body/status evidence. A recent draft never supersedes an approved business rule merely by being recent.

Inspect cross-file dependencies, especially offers versus FAQ/pricing, About Us versus mission/team/bios, brand voice versus examples, key links versus current homes, and Brain Instructions versus newest decisions and filed/live workspace instructions. Cite both locations and short relevant excerpts for each actual contradiction. Distinguish a contradiction from missing detail or different audience/scope. Do not include unrelated private details.

Text length, template similarity and matching headings are discovery signals only. None proves a piece filled or healthy. Record actual required-field assessments and source evidence. A substantive draft may still be thin, unsupported or unapproved.

## 3. Compare versions and evidence

Read candidate bodies before calling them duplicates or selecting a version. Record each candidate's link, version/date, owner, role and substantive differences. Prefer the most complete and most recent only when the same authoritative candidate satisfies both. If the newest is thinner, report both and the unresolved choice. Never merge, delete, archive or rewrite candidates during an audit.

Every duplicate or conflict claim needs a paired evidence row: file A ID/link/version and a short body excerpt or exact section, file B ID/link/version and its excerpt or exact section, plus why the content overlaps or contradicts in the same role/scope. A repeated title, listing, count or timestamp alone cannot support the claim. Without both IDs and evidence for each, label it UNVERIFIED, do not count it as a confirmed finding, and name the missing read. Blank masters, ready-to-fill copies, filled drafts and historical exports have distinct roles and are not automatically duplicates. Apply this requirement to duplicate arrival claims too, using stable source and destination IDs and receipt/content evidence.

Deduplicate inventory entries by stable ID across overlapping scope roots before generating candidate pairs. The same file seen from two roots is one source, never a duplicate pair. Similar bodies still need same-role and scope reasoning before confirmation. Before committing a report, run [the evidence integrity validator](validate-audit-evidence.py) on its duplicateClaims and pieces evidence. Confirmed duplicate rows carry status, basis, a and b with distinct id, version, excerpt, role and scope, plus sameRoleReason. Healthy or filled pieces carry contentStatus, sourceId, masterId, basis and fieldChecks with field, evidence and assessment. A failing validator blocks the report commit until the claim is corrected or explicitly marked unverified. For every thin judgment declare its actual gaps. Supply renderedReportText and verify every declared gap appears in the actual report before commit and again after readback. A renderer must not replace a missing schema key with a clean no-gaps claim. Passing proves evidence integrity only, not content quality or independent acceptance.

A commenter grant permits comments, not content editing. Record it separately as a sharing fact. Never classify a commenter-only grant as an editor finding. Pass sharingFindings to the evidence validator with status and actual permissions for every editor finding.

Use supported Drive permission fields. Inheritance belongs to permissionDetails, not a top-level permissions.inherited field. Any failed permission read stays an explicit unverified item. Never turn an API error into a clean sharing verdict.

Classify sharing from the newest live Decision Log entry on brain-folder sharing, read this run and cited by date and title. Never hard-code an older default. The newest entry checked when this rule was written is November 27, 2026, "Brain folders keep anyone-with-link viewer links", which updates the folder-sharing part of the same-day "Brain folders stay restricted with one-step sharing on request" and keeps the November 23 and 24 reader default. Under it, an anyone-with-link reader grant on a brain folder or file, including a folder named Private, is compliant and is recorded as a sharing fact, not a deficiency, an elevated priority or an anonymous-editor finding. A single file shared on Allison's request is compliant under every version of the rule. If a newer entry restores restricted folders, report a folder-level anyone-with-link reader grant as a configuration gap against that entry, never as an anonymous-editor finding. Only an actual anyone-with-link or domain-wide writer, organizer or fileOrganizer grant, read from that item's permissions list, is an editor-access finding; never infer it from viewer access, a folder title or a sharing-link shape. The audit only reports. The existing access owner named in current decisions changes ACLs, and audit invocation never edits permissions.

Check whether essential evidence is held and usable, such as actual past proposals, sales calls, customer questions, attributed testimonials and authentic case outcomes. Report unavailable or unadmitted evidence as a gap, not a negative business fact. Recommend specific missing references and their owning department. Do not start recording intake, external research or a recovery hunt as part of checking the brain.

Apply the Launch Points arrival health check, not just a successful-read test. Identify the existing authorized recording/file arrival register and its configured window or checkpoint. Compare the expected source records with the actual owning-brain arrivals by stable source identity, not totals alone. Report the window, expected count, matched count, missing IDs, duplicates and failed/delayed routes, with source and destination evidence. Read matched content or its verified receipt to distinguish an empty shell from a usable arrival. Preserve selective sharing: private recordings not admitted to the company brain are not missing company files.

Cal's demonstration checks the 100 most recent source transcripts against local files after a sync failure. That is a demonstrated check window, not an invented universal quota. Use the owning route's actual expected set; if a smaller sample is all that can be checked, disclose it and never infer full coverage. Without an accessible expected-source register or destination inventory, mark arrival reconciliation unverified and name the exact missing evidence. Do not claim zero missing from a destination-only listing.

The existing daily health-check owner owns scheduling and founder alerts under current decisions. An on-demand audit records arrival findings and routes them through the existing owner/handoff. It does not install another monitor, send alerts, ingest files or repair syncs merely because it found a problem.

Prioritize findings:

- P1: conflicting operative instructions or commercial facts that can drive a wrong action, or verified cross-brain/private-audience leakage.
- P2: missing baseline pieces, blank/thin required content, unsupported claims, stale authoritative content and unresolved version selection.
- P3: naming, routing or review hygiene without a demonstrated higher-impact effect.

These are report priorities, not permission to fix. Resolve business-policy choices before recommending mechanical wording changes. Assign the owning brain/department and the next correction run, with evidence and a concrete proposed action, not an invented owner decision.

## 4. Save the report

Use the current document-formatting and naming standards. Save a Google Doc in the selected owning brain's Operations folder. Announce the exact destination and name in one line, then save. Search that destination for an existing report on the same brain/department and subject before creating anything. Update that Google Doc in place under a revision guard, retaining its identity and ordinary version label. Keep run dates and findings clearly distinguished, with prior observations preserved through document history or dated sections, not presented as current evidence. Create a separate report only for a genuinely different scope or purpose.

Treat saving as a recoverable transaction, not a best-effort upload. Atomic means one complete content commit, with no partially replaced report treated as complete; Drive and the recovery record are not a single database transaction.

1. Before any report write, persist a `SAVE_PENDING` entry under a revision guard in the existing authorized task/handoff, not a new tracker. Include run ID, scope, exact title/parent, target report ID if known, expected revision, complete report payload (or a durable authorized payload reference and hash), before snapshot and status. Read the checkpoint back. If it cannot be persisted, report SAVE_BLOCKED and do not claim delivery. A local scratch file or chat promise alone is not recovery storage.
2. Commit the complete report in one supported atomic request. For an existing Google Doc, read its current revision and use Docs batchUpdate requiredRevisionId for the whole content replacement. Never clear then insert in separate calls. If the connector cannot enforce a revision guard, use the authorized Docs API route instead. On a revision mismatch, re-read, reconcile and retry without overwriting another writer. For creation use a supported idempotent create when available; otherwise create one empty shell, record its returned ID durably before adding content, then commit content in one guarded batch. An empty shell is SAVE_PENDING, never a filed report.
3. Persist the returned target ID and revision as soon as known. Cancellation, timeout, interruption, tool error or ambiguous response leaves SAVE_PENDING (or SAVE_FAILED with the exact reason), never COMPLETE. On the next invocation, read pending entries and search the exact destination/title and run marker before any new create. If the prior call actually committed, read and verify that target; otherwise resume the same target and payload under a fresh revision guard. If the shell ID was lost, search and inspect candidates, do not blindly create another. Multiple indistinguishable candidates remain a reported recovery ambiguity, not an unsupported duplicate finding.
4. Read the filed Google Doc back in full, verify parent, exact title, run marker and complete report content against the checkpoint. Then take the after snapshot and compare with before. File the snapshot result in the same report in one guarded batch. After that last content write, invoke the current installed `document-formatting-standard` canonical native formatter through the existing supported route and require its successful native/PDF verification receipt. Read the complete final version back, preserving the payload except the formatter's documented title/spacer normalization, and record its actual revision and hash. A text export or HTML font declaration alone is not native formatting proof. Scope the unchanged statement to the recorded snapshot interval; do not imply an everlasting guarantee. Only after verified readback persist `SAVE_COMPLETE` with report link, revision, hash, formatter receipt and snapshot verdict. A crash after readback but before checkpoint completion is resolved by that same readback on the next run.
5. For a legacy cancelled run with no checkpoint, use its existing task/handoff/session evidence to identify the intended save, record the missing checkpoint and search the intended destination. Resume recoverable content; otherwise report the lost payload explicitly and carry out a clearly labeled replacement audit in the same scope. Never silently discard the earlier failure or present a replacement as recovery of the original bytes.

No cancellation is swallowed. Finish through authorized alternative routes without asking for routine retry approval. If access or another genuine blocker prevents recovery, preserve the payload and SAVE_FAILED/PENDING status in the existing record and report the exact blocker and next recovery action. The run is not finished until its filed report is read back. These are delivery correctness checks, not human approval gates.

Report structure:

1. Title, run ID/time, brain, department and `REPORT ONLY. Not an acceptance certificate.` Add `Source files unchanged within the recorded snapshot interval` only with a passing before/after comparison.
2. Summary of checked scope and outcome. Report structural coverage separately from content health, with explicit denominators and unread/inaccessible counts. Partial coverage never becomes a clean brain verdict.
3. Master and source manifest, exact links, versions, read time, coverage, exclusions and access gaps. Label the selected copy's role, such as ready-to-fill, so a blank copy is not mistaken for a failed production brain.
4. Nineteen-piece matrix with all dimensions above, source links and specific field-level gaps. Add applicable Compliance and explicitly included department support separately.
5. Naming/home findings, stale claims, cross-file contradictions and competing versions, each with evidence or a clear unverified label. No findings in checked scope does not mean none exist elsewhere.
6. Missing references, Launch Points expected-versus-arrived reconciliation and instruction health, separating filed content from live runtime configuration.
7. Prioritized owner correction plan. No source edits occurred; fixes need a separate owner's run. Audit invocation alone never starts that run.
8. Provenance and gaps, including any missing teaching or readiness crosswalk, save/recovery status and readback receipt, before/after source snapshots with comparison results, then the saved report link in the handoff.

Return the exact report name as a Markdown hyperlink, material gaps and the actual snapshot verdict. Never assert unchanged without proof. Run the [Bench regression checklist](audit-regression-checklist.md) after audit-mode changes. A proof audit and repository checks demonstrate delivery, not independent acceptance. Where Company Test Bench owns acceptance, leave that verdict to the Bench through the existing orchestrator.

## Evidence boundary

Verified teaching: Cal's Week 6 R16 at 14:10 is the workspace standards health check. R17 at 15:07 scopes the department. R18 to R21 at 16:02 to 17:55 inspect contradictions, missing evidence, thin files and instructions, and recommend references while preserving business-policy decisions. R22 at 18:47 puts prioritized corrections with the owner. R54 at 46:37 turns the health-check prompt into an Auditor skill, and R55 at 47:04 invokes it for a named department.

Launch Points contributes the verified clean-template-over-held-files method, selective departmental access and saving work back to its chosen owning folder. Its held recording at 1:26:57 shows a transcript sync failure, 1:27:52 distinguishes admitted company transcripts from private recordings, and 1:28:51 compares the 100 most recent source records with local files and reports whether all arrived. Apply that arrival reconciliation alongside the Week 6 document/instruction health check. Shared synced Drive storage and an audit trail are also evidenced. This does not recover the original Auditor prompt's exact wording or establish a numerical content-scoring rubric.

The original Auditor package and complete original prompt are not recovered. This is a necessary reconstruction from verified evidence, not a faithful-original claim. Source recovery stays closed unless Allison supersedes it. Do not hunt for the original or commission another Build 101 lesson.

Preserve D13 and D14 as distinct evidence/disposition entries from TX09. Do not use TX09 or Build 101's collective reconstruction as proof that either Auditor entry is recovered or complete. If the live readiness record lacks those identifiers or their mapping, report that crosswalk gap; do not invent their contents or reconcile peer-owned records inside this audit.
