---
operating-doctrine: patch
---

Close AI-created cleanup tabs that a failed or finished maintenance connector left behind. The sweep matches only tabs proven by the allocation birth journal (the journaled seed tab or isolation marker in the journaled window), after a five minute grace period and once the owning job is no longer starting or ready. Human tabs never match.
