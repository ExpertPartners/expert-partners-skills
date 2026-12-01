---
operating-doctrine: patch
---

Native save guard: assistant prose that names the exact versioned destination Doc (for example `[HQ][V1.0] Decision Log`) together with the write going into it (save, update, write, add, insert, append, record) now announces a content write. Generic references, unversioned titles quoted in the content and negated sentences still do not. Formatter calls still bind only to their own `--name` or document ID.
