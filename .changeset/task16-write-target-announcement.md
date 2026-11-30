---
operating-doctrine: patch
---

The native save guard now recognizes a visible note that names the exact document a write changes, not only the formatter's target. A live content write was refused after the note "I'll add the scoped receipt to the existing [Change Log](<Doc link>) in Company Core". The note's verb was "add" and its Doc link carried the same document ID as the write command. A literal document ID in a shell write command, or the document ID of a connector write, now binds such a note, unless the sentence is negated. Generic verbs such as "add" still do not count on their own.
