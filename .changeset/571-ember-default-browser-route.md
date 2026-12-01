---
operating-doctrine: patch
---

Every AI now starts browser work with `playwright-ember`, and sessions no longer load Allison's or Don's browser connections unless a job needs one. The client configs on both Macs keep `playwright-allison` and `playwright-don` turned off, which ends the "tools/list failed" warnings for those routes. The browser skills say how to turn one on for a single job. Routes, profiles, sign-ins and 1Password access are unchanged.
