---
operating-doctrine: patch
---

The unowned browser sweep now logs a hold only when it is new or changed, bounds its two logs in place, and keeps closing windows when the Aqua helper refuses. On the M2 the sweep runs every minute and rewrote about 270 unchanged holds each run, so each log had grown past 120 MB. A refused native finish used to abort the whole run, which skipped the receipt-owned closes, the stale facade retirement and the orphan tab pass. Each pass now runs on its own, a refusal is recorded as a deferred decision, and a failed pass still exits nonzero.
