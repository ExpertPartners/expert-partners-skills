---
operating-doctrine: patch
---

Keep text-only reads and messages out of browser ownership tracking. Bind job IDs only from actual browser-start events, never wrapper output or status lookups. Complete sessions with no durable owned artifacts without consulting Chrome, while retaining reconciliation for owned jobs and pending opens.
