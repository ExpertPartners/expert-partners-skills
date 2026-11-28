---
operating-doctrine: patch
---

Let job starts queue for four minutes instead of ninety seconds. Job creation is serialized at roughly eight seconds per start, so a burst of ten or more simultaneous starts used to leave the last one within a second of the refusal and refused the rest. The wait is configurable with bootstrap_wait_seconds, and a wait that still runs out ends with the same retry refusal and no replay.
