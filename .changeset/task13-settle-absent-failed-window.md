---
operating-doctrine: patch
---

A failed browser job whose whole saved window and saved tabs were already closed by something other than the route no longer refuses `browser_job_finish` forever with `saved_owned_tab_missing`. When no page creation was pending, finish now settles it without removing anything and records the window disposition `absent_not_closed_by_route`, but only when no surviving tab born after the job's newest saved tab is unexplained (an exact live peer receipt may excuse its own tabs) and no saved tab's descendant survives. A pending page creation, a missing watermark or a surviving saved window still refuses, so an orphaned popup cannot be lost.
