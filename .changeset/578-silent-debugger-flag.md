---
operating-doctrine: patch
---

The M2 opener `chrome_profile_state.py` now passes `--silent-debugger-extension-api` when it starts Chrome (PR 578), so a cold start no longer shows the "Playwright Extension started debugging this browser" bar in any profile. The flag only takes effect when the main Chrome process starts, so one clean restart through the owned opener is needed after install.
