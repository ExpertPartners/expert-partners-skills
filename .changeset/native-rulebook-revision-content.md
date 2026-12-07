---
operating-doctrine: patch
---

Native formatter: identical Rulebook content no longer refuses verification or a preparation replan when Google returns a different opaque revision token. Existing plans retain their full native digest, bound to the authority read they name, before comparing content without the revision token. Missing authority reads, mismatched stored digests, changed Rulebook content and intervening Rulebook writes still refuse.
