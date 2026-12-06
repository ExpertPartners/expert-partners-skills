---
operating-doctrine: patch
---

The native cloud formatter no longer depends on the host keeping a long plan intact in the session journal. A plan record larger than 8,000 characters now keeps its planned identity inline and moves the native mutation to a planner file in this journal's own temporary folder, pinned by its SHA-256 digest; verify and later plans refuse a file from another journal, a changed file or a missing one. A journal that already holds a host-truncated plan record can still be verified when the cut falls inside the mutation: the helper rebuilds the mutation from the exact document and Rulebook reads the record names, and only when their native digests, stage and source projections match the record. A cut inside the planned identity is refused with a named error that asks for a fresh journal, and a truncated record can never close a completed cycle.
