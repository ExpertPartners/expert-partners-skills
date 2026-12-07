---
"operating-doctrine": patch
---

Native save hook: a formatter receipt returned by an Execute call nested in a Script now binds at Stop. Nested Execute results carry no leading "exit 0" header. The host ends them with a final "[Process exited with code N]" line, so a verified formatter run was ignored and the save stayed unverified. Only a final code 0 counts. A nonzero, null or missing code, a leading "exit N" header and a forged mid-body trailer all still fail.
