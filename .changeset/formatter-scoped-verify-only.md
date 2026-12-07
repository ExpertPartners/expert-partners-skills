---
operating-doctrine: minor
---

The document formatter gains a scoped `--verify-only` mode. Added to a Mac adapter run with `--section-prefix` or `--exact-paragraph`, it checks that a named section or paragraph already meets the live Rulebook through the native read and the native PDF export, and it never writes. It keeps the same identity, parent, Rulebook version, scope and outside-the-scope checks as a formatting run, and adds a second read that must show the same revision. Every Google call goes through a read-only view that refuses writes. It refuses whole-document checks, the native journal transport and `--phase`, and prints a `NATIVE_DOC_SCOPE_CHECKED` receipt that the save hook never treats as a save receipt. The save hook treats that exact command as a read.
