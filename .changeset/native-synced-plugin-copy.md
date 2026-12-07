---
"operating-doctrine": patch
---

Native formatter verify now recognizes a canonical plan recorded by an earlier synced plugin copy, such as `operating-doctrine` beside `operating-doctrine~g2`, so an upgrade between plan and verify in the same journal no longer refuses with "No canonical native style plan exists". Approving a command to run still requires the running copy.
