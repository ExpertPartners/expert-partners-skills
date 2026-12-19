---
operating-doctrine: patch
---

The private browser launcher now reports a fixed, privacy-safe status when a run fails or is interrupted (for example by a logout or browser restart). The status never repeats the request, the result or the child's error output, never claims the browser was closed and never reruns the task. The launcher writes no copy of the result, even temporarily, so a run that exits 0 without printing a result is passed through without any claim. A successful run still delivers its result only to the caller's terminal. Synthetic regressions cover lost final output and a changed browser generation.
