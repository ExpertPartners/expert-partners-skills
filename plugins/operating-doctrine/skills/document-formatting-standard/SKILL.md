---
name: "document-formatting-standard"
description: "Allison's formatting and delivery standard (v4.3) for every document an AI makes. The live HQ Rulebook's Document formatting section owns every number: Google Docs, Poppins throughout for every brand and room, AG Luxury included, the Rulebook's current line spacing, no blank lines between paragraphs, short paragraphs, and no bold, italics, em dashes, or dividers. Files take Cal's naming and go to their brain home, delivered as a link named for the document. Covers every Google Doc in the HQ, EP and AG brains, existing ones included. Read the Rulebook live, then apply it with the tool notes here. Use whenever creating, restyling, or delivering a document."
# --- skill-map metadata (zone, tier, status required -- ruling 14) ---
tier: plugin
zone: routing
status: live
inherits: operating-doctrine
defers-to:
  - deliverable-link
brand-scope: null
subtitle: "the Rulebook sets the look, this skill applies it"
---

# Document Formatting Standard (v4.3, 2026-11-23)

<!-- RULED-BY: intake/2026-10-22-disclosure-rulebook-sync-formatting-tabs-session-wrap.md date:2026-10-22 -->

This version supersedes the hard-coded values, plain-title filenames, Aura Docs folder, and re-upload note of v3. Disclosure of record: intake/2026-10-22-disclosure-rulebook-sync-formatting-tabs-session-wrap.md.

v4.1 follows Decision Log 2026-10-24, Every document made in work with Allison uses Poppins. AG Luxury documents no longer take Italiana and Manrope. Assigned by [HQ 🧠] - Chief HR Officer.

v4.2 extended the standard to existing documents. v4.3 follows the newer November 23 correction, Company documents stay at 1.5 line spacing, every brain, existing documents included, and the same-day paragraph, heading and bullet spacing decisions. The earlier 1.15 entry is superseded. Assigned by [HQ 🧠] - Chief HR Officer.

## The source is the Rulebook

The Document formatting section of the HQ Rulebook sets every number for company documents. That covers fonts, sizes, colors, line spacing, and paragraph spacing. The Decision Log records each change.

Read that section live before you make or restyle a document. Do not rely on a remembered value. Line spacing alone moved from 1.5 to 1.15 and back to 1.5 during October 2026. November 23's 1.15 entry was corrected to 1.5 the same day. The newest Decision Log entry wins.

If this skill and the Rulebook ever differ, the Rulebook wins. Fix this skill to match and say so in your report.

## What the Rulebook asks for, in short

This list only says what to look up. The numbers live in the Rulebook.

- Every document an AI makes is a Google Doc.
- Every document uses Poppins throughout, for every brand and every room, AG Luxury included, with the Rulebook's title, heading, and body sizes. Expert Partners and HQ documents set Heading 2 in the Rulebook's Brand Blue.
- AG Luxury documents stay black and white, with the Rulebook's Rich Gold only for small details. Italiana and Manrope are the allisongaddy.com website fonts and belong only to public, client-facing design, never to working documents.
- Line spacing is whatever the Rulebook says today.
- No empty line sits between paragraphs. Line spacing and a small space after each paragraph do the separating, and headings keep their own spacing.
- Paragraphs stay short, one or two sentences that carry one idea.
- No bold, no italics, no em dashes, and no horizontal dividers.

## Existing documents

The standard covers every Google Doc already in the HQ, Expert Partners and AG Business Brains, not only new ones. When you open, edit, or touch an existing Doc that is off standard, restyle it to the Rulebook in the same pass. Restyling changes formatting only, never wording, and never counts as an unrequested change to a business-brain file.

Restyling means Poppins throughout, the Rulebook's line spacing, real named heading styles in place of enlarged or bold paragraphs, removal of empty paragraphs used as spacers, removal of bold and italics in body text, and the brand's color rules.

Preserve wording, hyperlinks, file names and file locations. Deliberate special layouts, such as 4x6 speaker cards, keep their layout and Poppins rather than being flattened into a working-document layout.

## Names, home, sharing, and delivery

- Name the file the way the Rulebook's naming rule says, which follows Cal's convention.
- Save it in its one home in the owning business brain, per the Rulebook's Where things live section.
- Set sharing the way the Rulebook's Sharing section says.
- Hand it over as a link whose text is the exact document name, never a raw URL (see the deliverable-link skill). Chat carries a short summary, and the document is the deliverable.

Claude Code paste blocks, commands, snippets, and quick factual answers stay in chat. They are not documents.

## Applying it with tools

These notes translate the Rulebook's values. They never replace them.

- Create the Doc through the service account impersonating allison@expertpartners.com where that path is reachable, otherwise through a write-capable Drive or Docs connector, so ownership is native.
- In the Google Docs API, insert the text, then apply updateTextStyle with weightedFontFamily and the Rulebook's sizes, and updateParagraphStyle with lineSpacing set to the Rulebook value times 100 (1.5 becomes 150).
- A Drive content import is not a completed formatting step. A real Week 10 save retained HTML body line spacing but dropped its body-level Poppins font and saved Arial. Do not infer native formatting from HTML, CSS, a successful upload or a text export. After an import or replacement, apply the native Docs text and paragraph styles to the saved document. Use an available Docs write connector or the existing delegated Google API route rather than stopping at the import.
- Before reporting a save complete, read the native Doc and check the effective style of every nonempty text run and paragraph. Resolve inherited named styles as well as explicit overrides. Confirm the live Rulebook's font, sizes, spacing and named headings, with no bold, italics or interior empty spacer paragraphs. Correct a mismatch in the same save operation and read it back again. A saved subject, current text and correct folder do not establish a formatting pass.
- Use the native named styles (TITLE, HEADING_1, HEADING_2, HEADING_3 where the Rulebook sizes it, NORMAL_TEXT) so the outline works. A visually enlarged paragraph is not a heading.
- Never insert empty paragraphs to make space. Apply the live Rulebook's paragraph rhythm through spaceAbove and spaceBelow. The November 23 rules set body spaceBelow to 12 PT, headings spaceAbove to 18 PT and spaceBelow to 6 PT, list-item spaceBelow to 6 PT, and the final item in each list to 12 PT.
- In docx-js, line spacing is the Rulebook value times 240 and font sizes are in half points.
- Apply the font, line spacing and heading styles as you build, with no empty paragraphs between paragraphs.

## Where this standard lives

This file in expert-partners-skills, plugins/operating-doctrine/skills/document-formatting-standard/, is the canonical copy. Surfaces receive it through the plugin marketplace.

## Native cloud journal transport

Use this route only with the current journal path supplied by the actual host. The canonical helper accepts six argument pairs for this transport. Replace `--adapter` and `--subject` with `--native-transcript` and `--phase`, and retain the exact `--document-id`, `--rulebook-id`, `--name` and `--parent-id` arguments. The existing Mac adapter route remains available on its supported hosts.

The native phases read and validate local journal evidence. They do not write a Google document, load Mac credentials or create another service. The journal must contain successful paired native calls and results. A caller-authored JSON snapshot, an unpaired result or a replayed result is not evidence.

Read the complete live Rulebook and the exact existing document through native `Google_Docs.read_doc`, and read its actual Drive metadata. Run the canonical helper with `--phase plan`. Its `NATIVE_DOC_PLAN` output contains revision-guarded native `update_doc` requests. A plan too long for the host's shell output limit prints its requests to a digest-pinned planner file named in `mutation_path`; read that file and apply its exact requests. Apply those exact requests through the existing connector. If the plan first prepares a title or removes spacer paragraphs, read the same document again and plan again before applying styles. Keep the original wording, links and machine-readable source blocks intact.

After the style write, read the complete same document and the Rulebook again. Export the current same file through the native Drive PDF download route, read its actual metadata again, then read the complete document after export. Require unchanged document revision and content across export. Do not substitute a Docs revision token for a Drive revision identifier.

Run `--phase verify` against that same actual journal. A successful `NATIVE_DOC_CANDIDATE` records observed native and physical PDF checks. It becomes hook evidence only when the installed host hook independently binds the invocation to its own current journal and validates it again. A later write invalidates earlier evidence. A candidate alone does not prove platform hook acceptance.

Unsupported metadata or PDF envelopes, incomplete content, wrong identity, changed revision or absent native evidence leave the save explicitly unverified. Do not invent provider fields, a journal path or a successful formatter receipt to complete the procedure.

Paired host read results that exceed the output limit may point to a JSON spill under `/tmp/claude-tool-results/`, inside the current journal session's folder. The helper resolves only a paired read result selected as evidence for this run, using its native read filename, then unwraps the single `content` object and checks the requested identity, full native boundaries and revision. The saved read in a verification cycle must match that cycle's style-write result revision when supplied. A new planning cycle uses its fresh read rather than an older write's revision. Missing files, malformed JSON and cross-session paths refuse when selected as evidence. Bad historical or unrelated spills do not poison a newer valid read. Unbound or replayed notices refuse. Drive metadata text blocks may carry `title` and a string `parentId` instead of `name` and `parents`. Conflicting aliases refuse.

The PDF binder accepts a paired successful download result for the same `fileId` (and `exportMimeType` of `application/pdf` when given) in one of two shapes. The first is strict inline `base64` bytes with `mimeType` `application/pdf`. The second is the observed Claude Google Drive result, a text block of the form `[Resource from Google_Drive at googledrive://file/<fileId>] Binary content (application/pdf, <size>) saved to <path>.pdf`. The helper opens that path only when the notice names the same file, the file sits directly in this journal session's folder under `/tmp/claude-tool-results/`, its name is an `mcp-Google_Drive-blob-…pdf` spill, it is not a symlink, and its bytes start with `%PDF-` and end with `%%EOF`. It never follows a URL or invents a download field. Any other provider shape remains unsupported until its actual envelope is available, and no verification receipt follows from metadata alone.

## Native save procedure

Invoke this skill and `deliverable-link` before a company document write. Resolve the live Rulebook and current decisions, the same-subject native Doc, its canonical name and owning parent. Say the resolved destination in assistant prose before the first write. Use the existing connector or delegated Google route for the content save, updating the same Doc when its purpose has not changed. Legacy intake instructions do not override the current save rule.

After the last content write, run `scripts/format_native_doc.py` from this installed skill folder. It uses the existing local Google adapter, not a new credential or service. Resolve that adapter from the configured Google Workspace MCP server or an already verified route. Supply its absolute Python module path, the authorized subject, actual document ID, live Rulebook ID, exact metadata name and parent ID.

```text
python3 /absolute/installed/skill/scripts/format_native_doc.py \
  --adapter /absolute/existing/google/server.py \
  --subject AUTHORIZED_SUBJECT --document-id ACTUAL_DOC_ID \
  --rulebook-id LIVE_RULEBOOK_ID --name 'EXACT_METADATA_NAME' \
  --parent-id ACTUAL_OWNING_PARENT
```

For a long running log, such as the Decision Log, where older entries keep their historical styling, add `--section-prefix 'HEADING START'` once per heading section to format, for example the newest dated entry. A section runs from a heading whose text starts with that prefix to the next heading at the same or a higher level. A scoped run only applies native styles inside those sections. It never inserts a title or deletes spacers, refuses when any prefix matches no heading or when a section would include the document's first line, needs no existing TITLE when that first line stays outside the scope, requires every paragraph and table outside the scope to stay byte-identical, and checks fonts and sizes in the native PDF only inside the scope while still matching all text. Its receipt names the prefixes, and the Stop hook accepts it only for the same prefixes. Scoped runs use the Mac adapter transport.

The Rulebook formats itself through the same scoped route: pass the Rulebook ID as both `--document-id` and `--rulebook-id` with one `--section-prefix` per changed section. A whole-document Rulebook restyle is refused. The run pins the policy from its version-checked read, refuses when the Rulebook's version or native policy text differs from that read before the write, never retries a revision mismatch on its own authority, and refuses a save whose native policy text differs afterwards. Its receipt adds `self_authority`. The native journal route still refuses the Rulebook as its own target.

For one unheaded NORMAL_TEXT paragraph, use the Mac adapter route with `--exact-paragraph` instead of heading prefixes. Its single JSON argument must contain `documentId`, `revisionId`, `startIndex`, `endIndex` and `text`, copied from the fresh complete native read. The text includes its final newline, and the range uses native UTF-16 indexes. All five values must match the helper's fresh read in that same run. A stale revision, drifted range, different text, heading, list item or table-cell paragraph refuses before writing. The helper applies only styles to that paragraph, never promotes it to a heading, never retries a revision mismatch, and asserts byte-identical serialized native content everywhere outside it, excluding the changing revision token. The Rulebook keeps all its existing self-authority checks. Its receipt carries the exact selector, and the hook binds that same selector to the invocation.

To check a scope that is already formatted without changing it, add `--verify-only` to a scoped Mac adapter run, with the same `--section-prefix` or `--exact-paragraph` arguments. It runs the same identity, parent, Rulebook version, scope resolution, layout, native style and native PDF checks, plus a second native read that must show the same revision and byte-identical content inside and outside the scope. It sends no style or content request: every Google call goes through a read-only view that refuses any write. It refuses a whole-document check, the native journal transport and `--phase`. On success it prints a `NATIVE_DOC_SCOPE_CHECKED` receipt with `verify_only` and `writes: 0`, and the exact-name link. That receipt is a readback check, never a save receipt, so the Stop hook never accepts it for a write. On failure it exits 1 and says nothing was written. The save hook treats an exact scoped `--verify-only` command as a read, so it needs no announcement.

The helper reads the live Rulebook under a version check, retains existing text and links, inserts a missing subject title, applies native named styles under a revision guard and verifies the saved text, title and effective fonts and sizes through the native PDF export. It requires the existing Python `pypdf` dependency for export inspection and checks that before writing. An omitted native font-size field is never assumed to mean the body size. The helper returns a successful `NATIVE_DOC_VERIFIED` receipt and the exact-name link only after verification. Use that exact link in the final reply. A later content write invalidates the earlier receipt.

Known Today and Handoff source projections also require exact, balanced standalone boundaries. Today sections require complete JSON; Handoff sections retain their existing pipe-row and key=value grammar. The helper rejects corrupted closers, duplicate singleton blocks and appended stale Today JSON before formatting writes, then verifies exact payload hashes after saving. Repeated Handoff instances remain supported. Preserve malformed historical evidence outside the active machine section; never replace only a closing-marker substring. The owning consumer still validates its business schema against the full saved document before a source or week is accepted.

The installed plugin's Factory-compatible hooks check the known native Google document-content and style write tools and inline Google API calls, including nested `Execute` calls. File metadata, sharing, cleanup and JSON evidence uploads are not native document-content saves. They require successful skill loads and the pre-write destination announcement. The announcement can be ordinary assistant text or a visible progress note; hidden thinking never counts. Run the formatter as its own standalone command: a local script that runs or loads it is refused. The Stop hook binds each successful formatter result to that exact saved ID and name, then reads the actual final native revision and content again before checking the caption. A later detected content or style write invalidates the earlier receipt. On a Mac the first Stop enforces the receipt and caption. A continuation still checks them and ends quietly so an unresolved save cannot force another reply.

The recognized connector routes include Google Docs `update_doc` with its exact `documentId` and Google Drive `create_file` with native Google Doc `contentMimeType`. When a runtime supplies no readable local transcript, use the supported native writer. Then read the same file through Drive, Docs or the brain gateway. The readback must show its file ID, owning folder and nonempty content. Drive metadata and a Docs content read may be combined for the same ID after the last write. A later write invalidates earlier evidence. A host that delivers tool results can correlate the observations by session. When evidence is unavailable, Stop ends with one advisory per session. A warning never verifies a save. Readable local transcripts retain the Mac procedure checks, including rejection of malformed records.

Where readable local transcript evidence is available, load these procedures through the native Skill tool with their canonical `operating-doctrine` namespace. A successful native cloud Skill result may say `Launching skill` rather than provide a Mac-local file path. The transcript check accepts a matching canonical request and receipt, or the established native source-path receipt. Factory native journals also support the established `~/.agents/skills/expert-partners-skills` plugin checkout when the successful paired result contains the complete installed procedure, allowing omitted YAML front matter and outer whitespace, and stable bounded reads verify matching source bytes without symlink ancestry. A failed call, another plugin's same-named skill, an unmatched or incomplete checkout result or prose claiming a skill loaded is not evidence. This compatibility does not establish that a cloud formatter transport is available.

Test cloud delivery with a fresh native chat. Report observed writes and completed replies separately from evidence of the platform invoking the hook. Use actual host events and evidence; never fabricate a Stop event or transcript path. Standalone formatter-file inspection with `ls`, `cat` or `test -f`, and a standalone Python formatter `--help` call, do not perform a document save. Compound commands containing a real formatter invocation remain guarded.

Known read-only source inspection also includes literal `head`, `tail`, `wc`, `stat`, ripgrep without an executing preprocessor, and numeric `sed` print ranges. Pipelines or command lists made only of those read utilities do not become document saves because their arguments mention the formatter. Shell substitutions, redirections, executable preprocessors, other sed programs and real formatter execution retain the save guard.

This is bounded workflow enforcement, not an arbitrary-code security boundary. Opaque shell scripts, arbitrary API clients, disabled hooks, web-only surfaces and sessions that have not loaded the plugin remain outside its verified interception. Nested calls do not fire Factory `PostToolUse`, so verification uses the transcript at Stop, not an invented post-call capability. This helper supports single-tab text with native TITLE and H1/H2, H3 when the live Rulebook states a Heading 3 size, bulleted and numbered lists, simple tables whose cells hold text, and Letter or A4 pages in portrait or landscape. List items take the body style and the Rulebook's list spacing. Their style range includes the paragraph newline, because the generated glyph takes that newline's style, so numbered glyphs render in Poppins at body size. Indents, list membership, nesting levels and level definitions stay as they were, and the helper refuses a save that changed numbering or nesting. In the PDF check, a numbered glyph such as 1. or a) may precede its list item and must render in Poppins at the item's size; bullet symbols render from fallback glyphs and are left out like emoji. List items inside table cells stay with their owning layout procedure. Heading levels the Rulebook gives no size, such as Heading 3, are refused by name. Table cell text takes the body style. Spacer paragraphs inside cells or beside a table stay, because the Docs API cannot delete them. In the PDF check, running text must match in order and each table must match as a set of characters, because cells export line by line across columns. Emoji and pictographs are left out of the text comparison because they render from fallback glyphs. Multi-tab Docs, tables of contents, objects and other special layouts remain with their owning layout procedure and receive no pass from this helper. It requests all native tabs and refuses those structures before writing, including headers, footers, positioned objects and nonstandard page sizes.

Large documents are supported. The helper reads documents and PDF exports in full with the adapter's delegated token, because the adapter's chat response is capped at 200,000 characters. Writes still go through the adapter and its edit guard, in chunks of at most 400 requests and about 1 MB. Each chunk is guarded by the revision the previous chunk returned. Transient Google errors (429 and 5xx) are retried with backoff. If another writer changes the document after the read and before the first chunk applies, Google refuses that chunk with a revision mismatch and nothing lands, so the helper reads the document again and plans again from the new revision, up to 3 attempts with a short backoff, then exits naming the cause. A revision mismatch after any chunk applied is not retried. Every failure exits nonzero and prints its specific cause, including the HTTP status and Google's message. A failure after an earlier chunk applied says so, and the save stays unverified. Definitive Google API request failures stay in history without pretending a mutation succeeded. An uncertain write to an exact structured target remains unverified until a later successful formatter reads that same target back; a creation whose target is unknown remains unbound and unverified. An interrupted or failed save remains unverified.
