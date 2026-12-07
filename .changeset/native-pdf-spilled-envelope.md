---
"operating-doctrine": patch
---

Native formatter verify now binds the PDF export Claude's Google Drive connector actually returns: a text block saying the PDF was saved to a file in the journal session's tool-results folder, with no inline bytes. The binder reads only that paired file, and only when its folder is this journal session's, its name is a Drive blob, it is not a symlink, the notice names the same file ID, and the bytes are a complete PDF. Inline base64 PDFs still bind as before. Previously VERIFY refused this export with "UNSUPPORTED native PDF byte envelope; save remains unverified".
