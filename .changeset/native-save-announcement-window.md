---
operating-doctrine: patch
---

The native save guard now reads the announcement window the way hosts actually record it. A Claude Code row stored with `thinkingDisplay: "updates"` is shown to the user as a progress note, so its text counts as visible prose. Host-injected `isMeta` user rows no longer start a new request. A message that arrives while a write waits on the PreToolUse hook, such as orchestrator steering, no longer erases an announcement made before that write: evidence is read through the pending call itself. Hidden thinking, destinationless notes and requests that arrive before the call still require a fresh announcement.
