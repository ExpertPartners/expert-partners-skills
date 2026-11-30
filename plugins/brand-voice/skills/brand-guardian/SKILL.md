---
name: brand-guardian
description: "Audit or revise writing against the selected company's current brand canon and authentic voice. Use for Brand Guardian, brand compliance, voice drift, Anti AI Writing Guide, anti-AI polish, or a final editorial check. Loads the bundled Anti AI reference by default while keeping company canon authoritative."
tier: plugin
zone: brands
status: live
inherits: operating-doctrine
brand-scope: null
requires:
  - brand-voice
subtitle: "current canon and voice applied to real writing"
---

# Brand Guardian

This is our audit and revision workflow for the recovered Week 2 marketing use case. Brand Guardian is not claimed as a recovered original Cal skill package. Use the existing brand router and approved profiles rather than installing another voice bank.

## Establish the review

Resolve company, speaker, audience register, channel, draft and requested action. A request to review is not a request to rewrite or publish. Preserve the original draft and its facts for comparison.

Use `brand-voice` to read current HQ authority, Shared Writing Rules, the selected Company Core canon and applicable approved voice guide and summary. Open the actual source text, not just a search result. Follow current explicit supersession. If sources conflict without a ruling, identify the exact conflict rather than selecting a convenient version.

For AG reviews, read the exact shared AG Brand Playbook, What Makes You Unique,
Proof, Allison Gaddy Voice Guide (the calibrated guide) and Allison Gaddy Voice
Summary through `ag-personal-core`. This source-specific exception grants no
blanket AG Personal access. Keep AG Luxury's homeowner register and other
Luxury source routes unchanged.

Keep company voice separate from founder personal voice. Do not mix EP and AG evidence, blend Allison and Don, or treat a program as the parent company. Resolve the current brand relationship and audience register from canon rather than frozen skill rules.

For each conflicting instruction, compare authority, effective date, audience scope and explicit supersession. A live document can still contain stale prices, retired brands, old punctuation or a generic profile prompt that contradicts a newer decision. Apply the newer applicable ruling and the more specific register, and record the excluded stale clause in the internal source report. Do not copy a profile's reusable prompt unfiltered or edit the external canon as a side effect.

If required authority, canon or draft is unavailable, name the failed read and stop only that dependent judgment. An available draft may still get a clearly labeled generic editorial review, not a brand pass.

## Check the draft

Always read [Anti AI Writing Guide](references/anti-ai-writing-guide.md) for the default editorial pass, including requests using that name. It is bundled reference knowledge, not a separate installable skill or a recovered original attachment.

Review in this order.

1. Factual and audience fit against current sources. Flag unsupported prices, outcomes, proof, dates, attribution and calls to action. Do not replace vague claims with invented specifics.
2. Privacy and identity boundaries. Exclude private targets, client facts and irrelevant company context from public copy.
3. Voice against the selected person's authentic patterns and accepted calibration. Preserve approved openings, rhythm and closing principles without copying example wording or deadlines.
4. Current shared writing rules and canon-specific constraints.
5. Generic Anti AI editorial observations, subordinate to all the above.

Use actual excerpt, source title and revision, reason, suggested change and disposition for each material finding. A rule sourced only from the generic reference is an editorial suggestion, not company policy. If canon intentionally uses a word the reference discourages, preserve the canon and explain precedence. Do not enforce arbitrary quotas, mandatory three-item lists or automatic percentage cuts.

## Gate details before scoring

Before any numeric score, check every identifying or specific detail in the draft against two requirements. The detail must be supported by a source fact, and it must be relevant and necessary for the draft's resolved intended audience. For ideal-client-facing drafts, resolve the ideal client from the company's current Ideal Client file under current authority for every brand, including Expert Partners; never rely on a hardcoded or remembered profile. For other registers, such as hiring, partner or internal communications, use the resolved intended audience from the review setup rather than the customer profile. If the required current audience or Ideal Client context cannot be read, name the failed read and leave the dependent judgment unassessed rather than falling back to an assumed profile. Reject details that are sourced but irrelevant to the resolved audience, and private details that are unnecessary. An upstream instruction to preserve details does not override this gate. Never replace a rejected detail with an invented fact about this or any other client. If any detail fails, return GATE FAIL, list each failed detail with its reason, and give no numeric score until the draft is revised.

## Return useful work

Score every reviewed draft that passes the detail gate against the Anti AI Writing Guide from 0 to 100. A GATE FAIL draft receives no numeric score until it is revised and passes the gate. Report `Anti AI score`, `Anti AI result` and `Problems` together. The editorial result is `PASS` at 90 or above and `FAIL` below 90. Explain the score using the actual guide observations and draft excerpts, not an invented weighted rubric or a claim of measured accuracy.

Keep every identified problem alongside the score, even at 90 or 100. Use an explicit empty problems list only when none was found. Keep factual, privacy, brand and voice findings and their dispositions separate from the editorial result. An Anti AI PASS does not clear those findings, prove authorship or authorize delivery. Current company canon and accepted calibration still take precedence over generic guide preferences; explain any applicable exception rather than penalizing approved voice.

If the draft or guide cannot be read, report the missing input and leave the score and editorial result unassessed. Never invent a passing score. A score must be a finite number within 0 to 100, not a string or Boolean. An optional local check is `python3 scripts/check_score.py /absolute/path/score-record.json` from this skill directory. It accepts a JSON object with `score` and a `problems` array of nonempty strings, computes the editorial result and preserves all other findings. The helper checks the threshold and record, not editorial quality. It is not required for a normal prose audit.

For an audit, return the findings and a bounded verdict with unresolved facts. Do not rewrite the whole draft unless asked. For a requested revision, return clean copy separately from an internal edit log, preserving meaning and verified facts. Explain edits in terms of audience and context, not rigid new rules.

For requested revisions, revise writing below 90 and rescore the actual revision before delivering it as finished copy. Keep the original score and problems in the internal edit log. An audit-only request returns the score and problems without silently rewriting. If a revision still fails, report that result rather than presenting it as passing work.

For material longer than 200 words, the recovered three-weaknesses and one-tweak review belongs in that internal log, never pasted onto customer-facing copy. Do not invent defects to fill a quota.

Compare before and after against the same sources and requested next step. Check for phrase leakage, fabricated attribution and changed business claims. Do not assign a passing brand verdict when material facts remain unresolved. State what passed, what was not assessed and what remains missing. A model's score is not independent acceptance.

When saving is requested, use the existing owning company output home, preserve approved masters, follow current document formatting and return exact-document-name links. Report generated, persisted, installed and actively used states separately. Publication or client sending is a separate task and never part of an editorial check by implication.
