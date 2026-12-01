---
operating-doctrine: patch
---

Native save guard: the superseded-formatter refusal no longer claims the other path is older. A session keeps the hook it started with, so the refusal now says the path belongs to another installed release than the one this session's save guard verifies, and names this session's canonical formatter path.
