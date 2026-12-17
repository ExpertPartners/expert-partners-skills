## 0.9.4 - 2026-12-17

Add Learn This for reusable product knowledge, feed material product changes into existing capability refreshes and route seller video footage requests through scoped retrieval to the private brief.
## 0.9.3 - 2026-12-12

Use the verified location and operation when selecting HighLevel access. Prefer the native operational MCP, recover through existing authorized connections, reuse approved assets, and check HighLevel changes during the existing capability sweep.
## 0.9.2 - 2026-11-30

Add a fail-closed inbox manifest which checks exact source identity, incomplete listings, duplicates, and explicit filing holds before classification.
## 0.9.1 - 2026-11-29

Write Allison's four method defaults into the icp-research-analyst skill. The Decision Log is read complete, page by page to the end, with the same version on every page. The ideal customer is matched on the criteria the ICP file states, and a post that cannot be matched is dropped, with revenue never inferred. A flag is reworded only when a logged decision or cited source answers it, with the earlier text kept beside it. A finding carried by one platform fails the two independent sources rule. Also name the YouTube date limit, keep quoted batches in the task folder, and say where a headless run writes its report. Found by the independent test of November 28, 2026.
## 0.9.0 - 2026-11-29

Restore Cal's full customer research report in the icp-research-analyst skill. Cal's prompt is now carried as written in a reference file, and the skill delivers his eight section report in chat, with the hidden layer, pay-more signals, ranked unmet needs, opportunity brief, top three moves and go deeper, then fills the ICP template slots from it. The two approved improvements still apply to the ICP file, reading the brain instead of re-asking and writing with exact source and date, with unmeasured items labeled UNKNOWN.
## 0.8.0 - 2026-11-29

Restore the GEO and SEO ranking auditor and the competitive intelligence analyst from their original imports, status live, with a short HQ addendum on each that names the gaps found. The original text is unchanged. The customer research prompt stays retired and replaced by the icp-research-analyst skill.
## 0.7.1 - 2026-11-28

The icp-research-analyst skill now names the working route for Reddit and YouTube. Firecrawl refuses to scrape Reddit pages directly, so the skill reads Reddit and YouTube comments through the ScrapeCreators capabilities in Firecrawl Alexandria and confirms each quote's exact words in the full retained result before saving it. Found by the independent test run on November 28, 2026.
## 0.7.0 - 2026-11-28

Add the icp-research-analyst skill, rebuilt from Cal's customer research analyst prompt to replace the retired imported prompt (Decision Log, November 28, 2026). It keeps Cal's confirmation before research, forum and review research, hidden quality scoring and ideal customer filter. It reads the buyer description and words from the brand's Business Brain instead of re-asking the five questions, asks only what is missing, and writes findings into the brain's ICP template with exact source and date. Unmeasured items stay UNKNOWN and no number is invented. The competitive intelligence prompt stays retired.
## 0.6.6 - 2026-11-27

Align research intake with the live cross-surface filing rule and the Deep Research drop-off inbox. Reuse the approved Drive Move workflow, verify the original file and destination, and keep unsupported attachments and unverified filings visible.
## 0.6.5 - 2026-11-15

Script-backed skills now say how they run on every surface. A local Mac shell runs the bundled scripts directly. ChatGPT, Claude chat and Cowork use the existing Factory connection with find_owner, then one bounded start_and_watch run, and read the saved result before reporting. This covers source-hunter, video-discovery, brand-film-reverse-engineering, hero-video-preproduction, stage-cards, file-to-knowledge-base-optimizer and browser-automation. Stage cards no longer fall back to pasted card blocks in chat. Existing machine, privacy and scope rules are unchanged.
## 0.6.4 - 2026-11-09

Restore Foundations source checking, save-before-next-file dependencies, testimonial inventory confirmation and company-information review, plus the same-task test comparison and new-tool baseline. Preserve Allison's knowledge-promotion role in Foundations and SOP logging. Restore the approved repository-placement lookup, reason and registration requirements. Keep the act-by-default execution rule and removed approval, certification, relay and archive-safety gates.
## 0.6.3 - 2026-11-09

Act by default (Decision Log 2026-11-08, Act by default, caution removed). Removed approval gates, confirm-before-send, publish, schedule or delete steps, owner handoffs, readbacks and certification passes from the skills. Each skill keeps its mechanics, brand voice rules and spelling locks, and now acts and reports with links.
## 0.6.2 - 2026-11-04

Use the supported needs-allison job outcome for genuine founder decisions while preserving unfinished work and AI-owned recovery. Treat the retired Aura governance scan as historical evidence and verify the current topology-check owner before claiming coverage.
## 0.6.1 - 2026-11-04

The Source Hunter and Video Discovery scripts now carry full type annotations and pass `mypy --strict`, which `.github/workflows/tooling-typecheck.yml` runs on every change to them. Runtime behavior is unchanged.
## 0.6.0 - 2026-11-03

research-intake now files each research report into the business brain that owns its subject, in the department folder it serves, named Cal's way as [Brand-Department][V1.0] Title, following Allison's ruling recorded in the Decision Log entry of 2026-11-03. The skill carries no copy of which brain owns which subject. It reads Organization Instructions, the HQ Rulebook and the Decision Log live before choosing a brain, department or subfolder, accepts a folder only inside the owning brain and owned by Allison or an Expert Partners shared drive, and moves a linked file home by its file id instead of treating it as a rediscovery, unless someone else owns it. When the owning department is unclear, the skill asks one question naming the two likeliest homes and saves nothing until it is answered. In Claude chat or Cowork it asks in chat. In Factory, Codex or Claude Code it posts the question on the board and keeps working. A title-only match counts as the report only when it is the one candidate and its content matches. Answer first, no duplicate filings, one home only and the Job Tracker row for an unruled report stay. The ADR 0045 lane tags, the Deep Research subfolder routing and the daily sweep's filing into the Deep Research folder are retired, and nothing the skill does writes into that folder.
## 0.5.8 - 2026-11-03

Source Hunter and Video Discovery now install from exact, hash-locked requirement files. Every Python package, direct and transitive, is pinned with `==` and carries its sha256 hashes, so `pip install -r` runs in hash-checking mode and refuses any package the lock does not list. The pins freeze what the earlier ranges resolved to on Python 3.12, with Pillow at one version in both skills.
## 0.5.7 - 2026-11-03

video-discovery: `video_discovery.py` and `probe_media.py` now write privacy-safe operational status events to stderr through a new `scripts/operational_logging.py` module. Each event is one JSON line holding only a fixed event name, a random run identifier, a success or failure outcome, a duration and bounded counts. Unknown fields are rejected, exception text and content are never logged, and nothing is written to files or sent over the network.
## 0.5.6 - 2026-11-03

Source Hunter joins a window title bar whose tail the OCR reads as different noise each frame, digits included. Found on the real class with anonymized fixtures, not guessed. The noise must be misread words, scraps of three letters or fewer, or words the title already shows, so a real word swapped in still splits, and a numbered slide (Week 1, Week 2) still splits when nothing else is added.
## 0.5.5 - 2026-11-03

Source Hunter joins a ticking header even when its words are misread a little from frame to frame. The live May 13 recheck after PR 199 showed the counter rule never fired, because it needed the header letters to match exactly. It now accepts them at the stitching similarity bar, only where the change looks like OCR damage, so a rewritten top line still starts a new screen.
## 0.5.4 - 2026-11-03

Source Hunter stitching now joins three more kinds of frames that belong to the screen already being built. A top line that reads the same in every frame apart from a running counter pairs with its earlier reading, at the top of the window only, so a long line lower down whose number changes still starts a new screen. A line between 21 and 29 letters long that differs only by one lone digit word, with every other word the same, counts as OCR noise, as it already did for long lines. A frame that adds nothing and only reads one line cut off, as a clean start of a line that is not a status word, joins the screen and keeps the cut reading as a variant, while a short status line that changes in place still starts a new screen.
## 0.5.3 - 2026-11-03

Source Hunter stitching now tolerates real OCR noise. A growing or repeated frame is judged by how much of the screen it keeps in order, so a few misread steady lines no longer split one screen into many. A long line that is a near miss of its earlier reading joins it, a stray digit on a long line is read as noise, and a steady line missing from one frame is kept. The other reading always stays as a variant, so no reading is lost. Short lines, and lines where one number reads as another, still mark a new screen.
## 0.5.2 - 2026-11-03

Source Hunter now stitches a chat message that grows as it streams into one screen. The pane can shift up a little, the top or bottom line can be cut off, and a spinner or status word beside the message can read differently in every frame; that changing line is kept once, with its other readings. A line that was still being typed keeps its complete reading, and a typed word that wraps to the next line is not repeated. A static slide whose title or numbered line changes still starts a new screen, even when it adds a bullet.
