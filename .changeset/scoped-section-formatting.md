---
operating-doctrine: patch
---

The native Doc formatter can format only named heading sections with a repeatable `--section-prefix`, so a long log such as the Decision Log can have its newest entry formatted without restyling older entries. Paragraphs outside the sections must stay byte-identical, the receipt records the prefixes, and the save hook accepts the scoped command and binds the receipt to the same prefixes.
