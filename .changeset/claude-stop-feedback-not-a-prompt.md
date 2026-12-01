---
"operating-doctrine": patch
---

The native save guard no longer treats Claude Code's Stop hook feedback as a new user request. Claude Code stores that feedback as a user row marked as hook output, and Claude desktop also logs an api-request-blob copy of it. Both used to clear the turn's save announcement, so the follow-up formatter call was refused as unannounced. They also cleared the unverified write, so a later Stop could pass without a formatter receipt. A real new user request still clears the announcement.
