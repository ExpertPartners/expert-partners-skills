# Automatic AI tab ownership

Cleanup applies to an AI tab's lifetime, rather than only to a registered browser
job. The existing M2 profiles remain the only browser host. Human Chrome on the
M4 stays untouched.

## Native opens

Use the existing `chrome_profile_state.py` opener with the assigned profile,
the native session id and the actual task purpose. Add `--session <native-id>`
and `--purpose <task>` to its normal `--open` command. The hook supplies the
native session id. No browser job or separate assignment is required.

The opener checks the Keychain and profile identity, records its opening intent,
creates one window with a unique temporary anchor, and captures its exact tab
and window ids before navigation. A manual human launch without a native session
is kept separate and is never adopted through a global before and after delta.

The native hooks cover Factory, Claude Code and Codex. They reject direct unowned
Chrome creation and GUI new-window shortcuts, and point the worker to the owned
opener. Existing registered browser tools continue to work. Their exact allocation
anchors enter the same tab ownership ledger automatically, including failed jobs.
An unsupported opener must use this adapter before it opens Chrome.

## Background observer

The packaged MV3 observer runs in every configured M2 Chrome profile. It has only
tabs, local storage and native messaging permissions. It does not attach a
debugger, inject scripts into websites, read cookies, or change website access.
It opens no control tab or browser window.

Chrome supplies parent-tab, creation-window and movement events. The observer retains
provenance when a popup immediately moves into another window. The native host correlates
those ids with proven AI roots and extends their ownership transitively. Unknown
roots remain protected. The observer exports only ids, URL classes, its generated
profile instance id and recognized AI allocation metadata. Other URLs and query
parameters are discarded inside Chrome.

At first installation, load the producer-built observer directory through the
existing profile's Extensions page. The stable public manifest key preserves its
extension id. The lifecycle installer installs its native host manifest and the
stable native host entry point. Verify all configured profiles independently.

For an already installed observer, refresh its code without restarting Chrome or
changing desktop permissions. Open its packaged `refresh.html#<32-hex-nonce>`
through the owned profile opener with a new nonce and the upgrade purpose. The
page persists that nonce before reloading only this extension, preventing a reload
loop. Mark the upgrade scope terminal and verify the current observer protocol
and absence of its temporary tabs. Other browser work continues throughout.

## End and failure behavior

Text-only reads, searches, edits and messages do not establish browser ownership.
Only an actual browser-start tool response or the originating route binds a job;
IDs quoted in wrapper output or used in a status lookup are not claims. Scripted
callers without native tool events must supply their own `owner_session_id` when
starting the job, rather than relying on output inspection.

A session marker is a cleanup trigger, not proof that a window exists. At normal
Stop, a session with no job owner rows, unresolved native windows or pending opens
completes without querying Chrome. Its hook writes the completion receipt before
removing only its own marker. Real jobs and pending opens still require exact
reconciliation. Read the actual receipt and `--cleanup-line <session-id>` afterward.
Calling the remote `finish_session` action alone does not remove a caller's marker;
an asynchronous `queued` response is not proof of completed cleanup.

Completion and interruption persist terminal ownership and close exact owned
tabs. A failed browser tool closes its native scope. Failed allocation receipts
keep their failed result while their tabs are removed. A background sweep runs
each minute, and observer events supply an additional reconciliation path.

Every active scope has a five-minute browser activity lease. Actual browser calls
renew it. Observer heartbeats alone do not. If a worker disappears without its
end hook, expiry is recorded as an expired activity lease and its proven AI tabs
close. It is never reported as a successful business task.

The native host requests exact closes through the connected profile's Chrome tab
API. Chrome checks the tab id, window id and URL class again before closing. The
next complete profile census proves absence before the ledger records closure.
This path requires no desktop focus or Apple Events. The existing signed desktop
helper remains a fallback for reconciliation outside the observer connection.

Closing uses current exact ids, including moved tabs, and verifies their absence.
Human tabs, active peer claims and reused ids from another Chrome process are
preserved. Do not infer ownership from a label, a tab index, a global newest-tab
pointer, or another session's opening interval.

## Saved state and restart verification

Tab cleanup never signs out, deletes a profile, clears cookies, resets site
storage or changes website permissions. A future registered browser call checks
Keychain readiness and can start the existing Chrome profiles on demand without
opening an unused startup window.

A full process restart requires a quiet browser boundary. A temporary restart
reservation permits current browser steps to finish while deferring new opens.
The reservation names its owner, expires automatically, and exempts its owner's
test. After the last active browser step ends, record signed-in website checks
and permission state, quit Chrome gracefully, relaunch the same profiles and
verify both again. Close the test's entire browser session and release the
reservation. Never terminate active peer work or claim a full restart from a
window-only test.
