---
operating-doctrine: patch
---

Retire idle browser job facades that still run a superseded runtime. A running facade keeps the code it loaded, so after an upgrade it kept allocating browser jobs without the newer restart reservation and connector handoff guards. The one-minute sweep now retires only facades on a runtime the entry scripts no longer launch whose jobs have been idle for two hours, and does nothing when the current runtime cannot be proven.
