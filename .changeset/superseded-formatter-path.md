---
operating-doctrine: patch
---

Native save guard: a formatter call that points at a superseded release's cache folder is still refused, but the refusal now says the path is superseded and names the currently installed canonical formatter path. Other malformed formatter calls keep the standalone-command message.
