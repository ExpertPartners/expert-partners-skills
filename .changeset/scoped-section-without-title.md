---
operating-doctrine: patch
---

Scoped section formatting no longer refuses a historical document only because its first line was never styled TITLE. A scoped run still never creates or promotes a title, still refuses when a named section would include the first line, and now also checks that everything outside the named sections, including table cells, stays byte-identical after the write.
