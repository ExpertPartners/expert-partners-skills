---
operating-doctrine: patch
---

A failed browser job whose connection died during a call, with its window and tabs already gone, can now be settled by finish or the lifecycle sweep once the extension shows its connection is gone and no newer tab exists. Before, such a job stayed failed forever with `saved_owned_tab_missing`. Nothing is closed or replayed when it settles.
