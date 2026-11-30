---
operating-doctrine: minor
---

The native Doc formatter now handles large documents, tables and landscape pages, and every failure names its cause. Reads and PDF exports bypass the adapter's 200,000-character chat cap that made the HQ Change Log and other large Docs fail with a generic message. Style writes go in revision-chained chunks with retry on transient Google errors. Simple tables and Letter or A4 landscape pages get a supported formatting and verification path, and emoji no longer break the rendered-text check.
