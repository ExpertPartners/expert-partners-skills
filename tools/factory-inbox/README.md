# Factory Inbox

This bridge belongs to Factory Operator. It connects an explicitly authorized shared Drive folder to the documented [Factory Sessions API](https://docs.factory.com/api-reference/sessions.md). It is an execution adapter, not the retired Chat to Code job system.

## Send work

Find Factory Inbox at the root of HQ Business Brain. Create one Google Doc or UTF-8 `.txt` file directly in that folder with this exact plain text. A `.txt` file that Drive still types as Markdown, for example one first saved as `.md` and renamed, is read the same way. Use a unique file name and Request value for each new instruction.

```text
Request: north-20261109-001
Session: new
Mac: M4
Prompt:
Do the requested work and report the result with links.
```

To message an existing session, replace `new` with its session UUID from a receipt. A follow-up into an archived session works: the bridge clears the archive flag first and records the stamp it cleared, and never archives an existing session again. `M2` is also supported when configured. An optional `Directory: /absolute/path` header before `Prompt:` selects the working directory for a new session. Everything after `Prompt:` is the prompt, including multiple paragraphs. Do not wrap the request in Markdown fences inside the file. The bridge uses Auto Model and High autonomy for new sessions, leaving existing session settings unchanged.

Read `<Request>.json` in Receipts for the session ID, session link, message ID and submission status. `accepted` means Factory received the prompt, not that Factory finished the work. Read `<Request>-completion.json` for the finished result, which the session publishes itself when the work is done. The original request moves to Done only after its acceptance receipt is published. Neither API keys nor prompts appear in receipts.

## Operational handoffs

An AI-to-AI operational handoff, such as a technical repair, parser error, deploy hash or formatting fix, goes to the accountable owner's existing session, not to a founder-facing chat. Add four headers before `Prompt:`. This is the same shape as the Factory connection's `post_message` handoff.

```text
Request: hr-20261202-repair-001
Session: <accountable owner's session UUID>
Mac: M4
Handoff: operational
Reference: <new lowercase UUID>
Record: <existing https Google Docs, Drive or GitHub link>
Next-Action: <one line naming what the owner does next>
Prompt:
Operational detail for the owner.
```

The posted message starts with the reference, record and next action, plus a request to acknowledge the reference in that thread and record the outcome in the existing record. After posting, the bridge reads the recipient thread once and sets `delivery` to `verified`, `not_found` or `unverified`. `accepted` and `verified` still are not acknowledgement or outcome. Both stay `unverified` in the receipt and are checked in the recipient thread and the record. An uncertain POST whose reference already appears in the thread becomes `accepted` without a resend. Otherwise it stays `uncertain`.

The private config can list founder-facing session IDs in `founder_facing_sessions`. An operational handoff addressed to one of them is not sent, and no archive state changes. Its receipt has status `not_sent` and carries the reference, record and next action, so the producer can resend the same handoff with a new Request ID to the accountable owner named in the record or found through `find_owner`. The bridge never guesses an owner. Requests without a `Handoff` header are unclassified. They are delivered unchanged for compatibility, and a founder-facing target is marked in the receipt with that limitation. This bridge only reaches Factory sessions. It does not control what Claude, ChatGPT or Codex chats display.

For a revision, write a new Request ID. Reusing an ID with identical content does not send twice. Reusing it with different content is deferred, never silently treated as new work. Invalid or partially written requests stay in the inbox so they can be corrected.

## Run one named request

To process exactly one request without scanning the inbox, name its Request ID and its exact file name in the inbox folder.

```sh
python3 ~/.factory/session-inbox/bridge.py --config ~/.factory/session-inbox/config.json --request <Request ID> --file <inbox file name>
```

The targeted run never lists the inbox and never reads another request. For a `.txt` file it asks Drive only for files with that exact name in the inbox folder, and exactly one must match with a text type. For a `.gdoc` pointer it reads only that Doc's metadata, which must be a live Google Doc whose parent is the inbox. The file's `Request:` header must equal the named Request ID. It then uses the same parsing, worker lock, journal, founder-facing guard and receipt lifecycle as a scan, so it publishes the same `<Request>.json` receipt and moves the file to Done.

It refuses, sends nothing, writes no journal and exits 2 with `{"status": "refused"}` when the ID or file name is invalid, the local file is missing, a symlink or of another type, Drive has zero or several matches, the Doc is outside the inbox, the header names a different request, or a journal for that Request ID already exists on this machine. Because an existing journal refuses, a repeat targeted run never sends again, and a later scan of the same file only finds the identical journal entry and does not resend. The run waits for an in-flight scan before it starts.
## North in one paragraph

North, use your writable Google Drive action to create one plain Google Doc or UTF-8 text file directly in HQ Business Brain → Factory Inbox, with a unique name and the exact five-line format above, replacing Request with a fresh unique ID, Session with `new` or the existing session UUID, Mac with `M4` or `M2`, and the last line with the full prompt. This is one file-creation action with content, not an empty-file action followed by an edit. Do not use Markdown fences or send credentials. Then read the matching `<Request>.json` in Receipts for the session link and submission status, and `<Request>-completion.json` for the finished result. A read-only Drive search connection cannot submit work; use the already authorized writable action instead. No paste or session-start step belongs to Allison.

## Close-out and archiving

Every message carries a close-out instruction naming its Request ID and session ID. When the work is finished the session runs it, which publishes `<Request>-completion.json` to Receipts. A session the bridge created with `Session: new` then archives itself. An existing session is told to leave itself open, and `--finish` never archives it. Journals from before this rule have no recorded origin and are never archived. Submission never archives anything: the acceptance receipt is written before the work starts.

An archived session is not served by its machine, so the session read and the message POST both answer 404 while the flag is set. A follow-up therefore clears it before submitting and records the stamp it cleared in the acceptance receipt as `reopened_from_archive`. Archive state is the owning machine's session settings file, `~/.factory/sessions/<working directory>/<session ID>.settings.json`, and the close-out sets `archivedAt` there, keeping the rest of the file intact. The documented `sessionSettings.archivedAt` field on `PATCH /api/v0/sessions/{id}` returns 200 with the timestamp but does not persist it for this account, and `/archive` sent through the messages endpoint arrives as plain text rather than a command, both verified on November 9, 2026. Verify archiving against the settings file, not an API response.

When the requested existing session is not found on the requested Mac (the session read answers 404, or the session belongs to another machine), nothing is sent and any archive flag the bridge cleared is put back. The bridge publishes one receipt, `<Request>-rejected.json`, with status `rejected`, the requested session and the reason, and leaves the file in the inbox. Correct the Session or Mac line in that same file, keeping its Request ID, and the next scan delivers it. Transient read failures still wait for the next scan without a receipt. When a later scan reconciles an uncertain send, the published `<Request>.json` is replaced with the new status rather than left stale.

## Why this design

The Control Room can write connected files and read `~/.factory`, and other chats can write Drive. The existing Google Drive for Desktop mount supplies one common folder. One macOS LaunchAgent scans that folder on filesystem changes and every 30 seconds to catch coalesced sync events. There is no inbound port, web service, new credential store or separate dispatcher. Google Docs sync as `.gdoc` pointers, not text, so the worker reads their `doc_id` and exports them through the official Drive API. It also reads synced text files through that API to avoid stale local content. This follows the requested integration design, not a claim that Cal taught this transport.

The worker ignores files not directly in the configured Drive folder, symlinks, folders, unsupported formats and ambiguous text-file names. Drive upload must finish before a local file is dispatched. Native Docs must sync their pointer before dispatch. The Mac must be awake, signed in, with Drive Desktop mounted and Factory Remote Control connected. End-to-end latency includes Drive sync, the 30-second scan and Factory execution.

## Install on the M4

Use [Remote Control](https://docs.factory.com/remote-control.md) and its documented `droid computer ssh` command for invisible installation. Never start a browser on the M4.

The installer copies canonical code and this guide into `~/.factory/session-inbox`, then installs `com.expertpartners.factory-inbox` in `~/Library/LaunchAgents`. Two symlinks expose the same synced folder as `~/HQ-AI-Workspace-M4/Factory Inbox` and `~/.factory/Factory Inbox`. Local receipt mirrors and the durable journal live in `~/.factory/session-inbox`.

Use a Python with [google-auth](https://google-auth.readthedocs.io/en/latest/reference/google.oauth2.service_account.html) and requests, as listed in `requirements.txt`. Reuse the existing machine environment when those versions are already installed. The Google service identity needs authorized Drive access and domain-wide delegation for the configured subject. Reuse existing authorization, do not widen sharing.

Write a private machine config outside the repository with the following fields. Resolve IDs from the live Drive folder and `droid computer list`, never from a copied business document.

```json
{
  "inbox_path": "/absolute/GoogleDrive/Shared drives/HQ Business Brain/Factory Inbox",
  "inbox_id": "LIVE_INBOX_FOLDER_ID",
  "done_id": "LIVE_DONE_FOLDER_ID",
  "receipts_id": "LIVE_RECEIPTS_FOLDER_ID",
  "state_path": "~/.factory/session-inbox",
  "op": "/opt/homebrew/bin/op",
  "factory_key_ref": "op://VAULT/FACTORY_ITEM/credential",
  "google_key_ref": "op://VAULT/GOOGLE_SERVICE_ACCOUNT_ITEM/credential",
  "google_subject": "AUTHORIZED_WORKSPACE_USER",
  "founder_facing_sessions": ["OPTIONAL_FOUNDER_FACING_SESSION_ID"],
  "machines": {
    "M4": {"computer_id": "LIVE_M4_COMPUTER_ID", "cwd": "/absolute/M4/workspace"},
    "M2": {"computer_id": "LIVE_M2_COMPUTER_ID", "cwd": "/absolute/M2/workspace"}
  }
}
```

```sh
python3 tools/factory-inbox/install.py --config /absolute/private/config.json --python /absolute/python3
```

The LaunchAgent uses the Mac's existing `~/.zshenv` 1Password service-account bootstrap. `op read` resolves the Factory key and Google service-account JSON into process memory on each scan. The key is not stored in the config, plist, receipts, logs or source. The installer never creates a new token store.

## Delivery and recovery

An exclusive file lock serializes scans. A private, fsynced journal records progress before every non-idempotent Factory POST. A known created session is reused if the process stops before message submission. If a crash or transport error leaves a create/message POST outcome unknown, the receipt says `uncertain`. The worker does not resend it automatically because the Sessions API documents no idempotency key. Inspect that session's messages through the API and reconcile before issuing a new Request ID. This is duplicate prevention, not a founder approval gate.

Receipt publication and moving to Done can retry without resending the prompt. Receipt uploads use a preallocated Drive file ID, making upload retries safe. Local receipt mirrors are available even during a Drive publication outage. Deferred files log only a file ID and generic status. Secrets and raw provider responses are withheld.

Run a scan or inspect the service without touching any desktop UI.

```sh
python3 ~/.factory/session-inbox/bridge.py --config ~/.factory/session-inbox/config.json
launchctl print gui/$(id -u)/com.expertpartners.factory-inbox
```

## Tests

```sh
python3 -m unittest discover -s tools/factory-inbox/tests -v
```

The contract for a new bridge is the request format and expected receipts above. Unit checks cover new sessions, same-session messages, local text and native Doc pointers, identical duplicates, conflicting revisions, partial writes, machine mismatch, interrupted POSTs and publication recovery. Live acceptance uses a local synced file, a Drive API text upload and a native Doc containing exactly the plain-text North format, plus a follow-up message into an archived session. Acceptance receipts demonstrate submission. Completion receipts, the `archivedAt` value in each session's settings file, API message reads and session-created proof files demonstrate execution, close-out and archiving separately.
