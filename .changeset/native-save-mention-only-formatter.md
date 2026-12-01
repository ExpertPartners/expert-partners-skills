---
operating-doctrine: patch
---

Native save guard: a shell command counts as a formatter call only when it runs or loads the canonical formatter. Commands that only name the formatter file (message bodies, here-documents, `ls`, `shasum`, hash reads) are no longer refused with the standalone-formatter message. Running it, loading it from inline code, piping it into an interpreter, and wrapper scripts stay guarded.
