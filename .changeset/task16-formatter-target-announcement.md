---
operating-doctrine: patch
---

The native save guard now recognizes two real announcements it refused in a live session. Visible prose that names the formatter's exact document ID or name, such as "Running the canonical formatter now on the new <Doc> in <folder> (<id>)", announces that destination, unless the sentence is negated. A save verb joined to a "will" clause, such as "I'll restate it now and save the formatter pass to <Doc>", is affirmative. The wrapper check also no longer treats a redirection or process-substitution target, such as the file in `diff <(git show ...) file`, as the program being run.
