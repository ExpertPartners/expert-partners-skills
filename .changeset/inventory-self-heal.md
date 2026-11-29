---
operating-doctrine: patch
---

Let a browser job facade list its own tools when its client never sent tools/list on that transport. A client that reconnects after its connection is retired no longer gets tool_inventory_required on every call until it restarts. Listing opens no Chrome connection, and a failed listing still ends with the same refusal and reason.
