---
operating-doctrine: patch
---

The private browser launcher now reports a fixed, privacy-safe status when a run fails, is interrupted (for example by a logout or browser restart) or ends without a final result. The status never repeats the request, the result or the child's error output, never claims the browser was closed and never reruns the task. A successful run still delivers its result only to the caller's terminal. Synthetic regressions cover lost final output and a changed browser generation.
