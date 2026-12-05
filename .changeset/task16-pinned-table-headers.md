---
operating-doctrine: patch
---

The native save formatter now accepts the header text that Google Docs repeats when a table's header row is pinned and the table runs onto later pages. Before this change, the PDF check counted those repeated headers as a text mismatch and failed documents whose text was correct. Unpinned tables and any real text change still fail.
