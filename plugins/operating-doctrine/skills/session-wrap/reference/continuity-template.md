# Continuity note template

Its own document, so the next session can load it first and stand alone. One note per lane. Update the same note in place, never start a second one.

1. First line: "This note supersedes all prior continuity notes for lane [LANE]. Dated [YYYY-MM-DD]."
2. Resume block, six lines a cold worker can act on without rereading history:
   - Objective and approved scope.
   - Done and verified. Name the evidence (commit, PR, receipt link). A cold worker treats these as done and never redoes them.
   - Exact remaining assignment.
   - Existing owner and the files, paths and IDs it touches.
   - Blockers and dependencies. Write "none" when there are none.
   - Next executable action, the one command or step to run first.
3. What we were doing and why, in one or two sentences.
4. Decisions still standing, each with its Decision Log date.
5. Warnings.
6. Relevant paths, IDs and values, in full.

Prefer pointers to the owning plan, job, documents and commits over restated state. If unsure of a value, say so. No secrets, credentials or PII.

## Mid-work refresh

A session cut off by a usage limit, a crash or compaction never reaches wrap. So refresh the resume block in this same note, in its owning home, whenever one of these lands: a verified deliverable, a changed decision, a new blocker, or a handoff to another AI employee. A handoff carries the note's link, not the chat. A refresh rewrites the six lines and nothing else.
