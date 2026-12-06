---
"operating-doctrine": patch
---

Native formatter: a plan run before a plugin upgrade still binds its later verify. Each release installs under its own version folder, so a plan recorded by the previous release named a path the new release did not accept, and verify refused with "No canonical native style plan exists". The same formatter file from another installed release of this plugin is now accepted; any other location is still refused.
