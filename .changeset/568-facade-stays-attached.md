---
operating-doctrine: patch
---

Browser job routes stay connected for the whole session. They no longer exit after five idle minutes, which left Factory, Claude Code and Codex sessions with "tools/list failed" or "Not connected" until a manual `/mcp` retry. A route still exits as soon as its client disconnects.
