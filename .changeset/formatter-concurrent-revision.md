---
operating-doctrine: patch
---

Formatter re-reads and re-plans when another writer changes the document before its first write chunk applies, up to 3 attempts with a short backoff, then names the cause. A revision mismatch after any chunk applied still fails closed.
