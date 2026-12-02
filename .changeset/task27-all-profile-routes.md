---
operating-doctrine: patch
---

All three company Chrome profiles on Ember's M2 are maintained browser routes again (Decision Log, December 2, 2026). `playwright-ember` reaches Ember's `Default` profile, `playwright-don` reaches Don's `Profile 2` and `playwright-allison` reaches Allison's `Profile 3`. Every AI picks the route by the signed-in account the task needs, with Ember as the default, and never signs in, signs out or switches accounts inside a profile. Several AIs can run browser jobs at once, in the same profile or different ones, each in its own window, and each finishes only its own job. A route with no open job holds no Chrome connection. The browser-automation, ember-browser-routing and owned-connections texts now say this instead of the December 1 Ember-only rule.
