---
operating-doctrine: patch
---

Browser automation and Ember browser routing again keep a recorded pending human-handoff tab open until its return or closure condition is met. The November 28 Chrome session cleanup rewrite dropped that exception from the close-before-reporting sentence, which contradicted Rule 2b's pending-tab handoff and failed the native lifecycle contract test. CI now runs that contract test.
