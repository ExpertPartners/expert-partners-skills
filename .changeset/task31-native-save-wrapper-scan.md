---
operating-doctrine: patch
---

The native-save guard no longer treats a helper script as a formatter wrapper only because its note text, or a data or evidence file it references, spells the canonical formatter's file name. A helper now counts as a wrapper only when it actually runs or loads the formatter: a shell script whose commands invoke it, or code that imports it, or holds a path to it together with a loader such as subprocess, runpy or exec. Referenced files are followed only when they are programs. Real wrappers, including ones reached through another script, are still refused.
