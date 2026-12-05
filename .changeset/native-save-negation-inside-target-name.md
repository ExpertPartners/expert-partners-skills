---
operating-doctrine: patch
---

The native save guard no longer reads a negation word inside the target Doc's own name as prose declining the write. A formatter run for "[HQ-People][V1.0] Research Week 11 The Company That Never Stops Learning" was refused three times as "announcement missing" even though the prose named the exact Doc and ID, because "Never" in the title matched the negation check. The check now ignores the exact target names and titles when it looks for a negation, so "I won't format …" or "Never mind …" outside the name still refuses. Skill, target, authorization, revision and transcript-integrity checks are unchanged.
