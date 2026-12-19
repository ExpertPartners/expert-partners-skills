# Browser job windows

## Explicit existing-instance selection

The route config's `browser_selection` names `uid`, `user`, `session` (`gui/<uid>`),
`chrome_data` and `executable`. The invoking OS identity must match. A Chrome
account such as Allison's can live in Ember's `Profile 3`; never derive the OS
user from that account. Cross-user access requires the existing authorized
per-user transport, not impersonation or copied credentials.

The canonical selector reads the existing data root's `SingletonLock` and verifies
that exact PID's UID, process session, start time and executable twice. Other
users and transient handoff processes cannot change the chosen instance. A
missing, foreign, replaced or stale lock refuses, with no arbitrary process
fallback. The window adapter receives an immutable instance pin and a separate
profile pin, rechecks both and hands off only to the verified existing data root.
Cleanup stays in the same GUI domain and checks the same instance. A restarted
Chrome invalidates old handles; it never transfers their tab IDs to the new
process. Ambiguous native automation targets still refuse rather than guessing.

For a content-free producer check, run the installed runtime's
`scripts/browser_jobs.py --config <route.json> --inspect-selection`. It opens no
browser and reports OS identity, instance, profile metadata verification and a
fixed failure code. This is not website identity or independent acceptance.

Upgrade every existing entry point through `install_job_route.py --upgrade
--config <route.json> --runtime <producer-output> --python <python>
--browser-selection <owner-only-selection.json>`. Preserve each protected
bootstrap, extension credential and shared transport. Existing processes remain
running; verify both new invocations, not just the lifecycle runtime.

Codex, Factory and Claude Code use their configured `playwright-*` MCP entry
points. North and Ember reuse those same supported routes through their existing
execution connection. Private work uses `codex-private-browser --route allison`
with task text on standard input, outside company workspaces. It retains the
temporary HOME, no-history run, disabled company tools and exact-handle cleanup.
Only sanitized readiness and proof go to company coordination.

## Alexa identity capability preflight

The route advertises `browser_identity_check` for `alexa_web`
(`https://alexa.amazon.com/`) and `alexa_history`
(`https://www.amazon.com/alexaprivacysettings`). Call it before opening a job:

```json
{"name":"browser_identity_check","arguments":{"surface":"alexa_web","expected":"owner@example.invalid"}}
```

Use the expected value only in the isolated private caller, never company
coordination. Do not pass `job_id`, URLs, selectors, scripts or observed page
content. The closed schema accepts only `surface` and `expected` (3–254
characters, without control characters). The tool opens no job, performs no
browser operation, writes no receipt and does not echo the expected value.

**Current exact limitation:** Amazon's public help establishes the surface names,
not an offline-verifiable first-party visible account-control contract. Both
surfaces therefore return only
`{"identity":"unavailable","code":"identity_contract_unavailable"}` with
`isError: true`. Invalid arguments return `identity_arguments_invalid`.
This is a supported capability preflight, not a working account check. It cannot
return `match` or `mismatch` in this release.

An exact identity string elsewhere on a page could be authored chat/history text.
It is not account evidence. Profile metadata, display names, a retail login or a
signed-out landing page also cannot establish the Alexa account or active Alexa
profile. No page-wide text scan, generic evaluation, cookie read or speculative
selector is used. Current active-profile verification and filtering the writer's
own interaction on either surface are unsupported. Do not use this preflight to
authorize history access or any dependent private action. A future comparison
requires an established account-control contract and independent acceptance by
the existing private writer; no live probe or replay is part of rollout.

### Separate job-bound account-field comparison

`browser_identity_verify` is separate from the unchanged no-job preflight. Pass
only `job_id` (this caller's exact live owned handle), `surface` and `expected`.
The existing OS-user, Chrome-generation, saved-profile and connection-ownership
checks run before discovery and ownership is checked again afterward. No new
job, navigation, click or retry is performed.

The fixed probe discovers visible account links inside top-level header or
navigation chrome. It requires a first-party HTTPS account/settings destination
from a closed path list, then recognizes a whole-leaf email or a greeting-bound
display-name field within that control. Main content, chat/history, forms,
editable/hidden ancestors, frames, unrelated links and lookalike origins are
excluded before reading text. Discovery is capped at 16 chrome roots, 128 links,
128 nodes per control and eight descendant levels; overflow is unavailable, not
a partial match. No caller-supplied code, selectors, URLs, storage or raw DOM
output is accepted.

`alexa_web` pins `https://alexa.amazon.com`. `alexa_history` pins
`https://www.amazon.com` under `/alexa-privacy` or `/alexaprivacysettings`.
Comparison normalizes NFKC, collapsed whitespace and case. Expected stays in the
facade; only per-call salted HMAC digests leave the page. Digests, salt, expected
and observed values are not included in receipts or responses. Results contain
only `identity` (`match`, `mismatch`, `unavailable`) and a fixed `code`.
Conflicting fields, missing fields, signed-out controls, wrong origins,
discovery limits or failed ownership checks return unavailable.

This is structural discovery, not a claim that the live Amazon DOM has been
observed or accepted. A display-name result is display identity only. Supply an
email to require an email field; even that proves neither account ownership nor
the active Alexa household/profile. A retail login alone never yields a match.
The first-party page's scripts are trusted because evaluation runs in its main
world. Synthetic fixtures verify the boundary, not the live application.
Only the existing private writer may perform live acceptance in its authorized
isolated caller. Never put expected values, handles or private results in
company coordination, and never authorize a dependent action from unavailable.

## Payment popup ownership and focus

A payment opened by a subframe may omit both Playwright's opener and Chrome's
openerTabId. The runtime accepts it only when the exact attached native target
identifies an already owned parent in the same owned window and group. A matching
URL or group alone never proves ownership.

After that proof, select the popup with this job's browser_tabs select operation.
Keep it as the working page while completing checkout. Selecting the parent again
can leave the popup hidden and a payment wallet on its loading screen. Bring the
owned popup to the front and verify document.visibilityState and document.hasFocus.
If the window remains unfocused, use the job's own connector to focus its exact
proven window and activate its exact proven popup tab. Never focus a peer window.

Use the ordinary payment controls only after the wallet has finished loading.
Confirm the selected sandbox funding method before a single payment approval.
Reconcile an uncertain result with the original invoice or order before another
payment action. Close the popup and the entire owned job window when the step is
done, preserving the existing profile and every peer window.

The route waits up to ten seconds for the extension to reannounce the same
proven tab after a redirect. It does not repeat the click or attach a debugger.
If no exact replacement appears, stop actions in that job. Inspect the native
agreement's payment state before any further payment attempt.

For a failed connector allocation, retain the failed job handle and use
browser_job_recover. It first proves the original allocation's disposition and
only then creates a replacement connection. A closed source window is not proof
of cleanup: use the allocation birth journal's actual created window. Never
close a shared source window. Run consecutive stages of one payment check in
sequence, finishing the previous stage's job before allocating the next.

The packaged `scripts/chrome_job_window.py` is a narrow executable-path adapter for Playwright MCP
extension mode on the browser host. It forwards the existing profile and connector
URL to the existing Chrome executable with `--new-window`. Chrome creates the window
before the extension attaches. No profile, credential, browser setting or installed
launcher is changed by this file.

Pass its absolute executable path through the existing launcher's
`--executable-path` argument. The existing protected launcher still chooses its
pinned MCP version, profile and credential. Configure `EP_BROWSER_EXPECTED_ACCOUNT`
from the current assigned account before enabling this route. The adapter reads the
existing profile directory, Chrome's current profile identity metadata and that
profile's account metadata, and refuses if the expected account is missing or does
not match. It also refuses while Chrome is stopped. Right before the handoff it
waits up to 20 seconds for a Chrome main process that has been up at least 15
seconds, and refuses if none appears. A connector page handed to a Chrome that is
still starting loads before the extension and shows ERR_BLOCKED_BY_CLIENT. It does not create a profile,
choose a fallback account, start a stopped browser or perform a sign-in.

Extension 0.6.0 can move the first client group into the last-focused window,
even after this adapter created a fresh window. Upstream
[Playwright issue 44302](https://github.com/microsoft/playwright/issues/44302)
fixes first-group creation by specifying the tab's original window. Until that
fix is published in an extension release, `owned_pages.js` isolates a misplaced
connector by moving its existing group into a fresh window. It first requires
that the group contain exactly that connector. It never ungroups or regroups
the attached connector, because the extension treats that as an ownership
release. It removes only the fresh window's exact blank seed tab, and verifies
the resulting window contains only the connector with its original group ID.
Ambiguous membership or placement fails closed. Before isolation, the route saves
a per-allocation nonce and intent in its private receipt directory. The private
Node process fsyncs `births/<nonce>.json` before creation and before moving the
group. Its seed uses that allocation's unique `about:blank#ep-isolation-<nonce>`
marker, including Chrome's pending-URL form. Thus a lost creation response retains
an exact marker, and a lost move/removal response retains the returned birth IDs.
Both consumer and temporary maintenance allocations use this journal.

For an interrupted isolation without normal metadata, finish stops the old
transport first. In the same Chrome generation, a fresh owned maintenance
connector checks the journal identity, exact client connector, seed marker/IDs,
current extension claims and debugger attachments twice before removing only
those proven tabs. It records removal intent before that call and verifies both
tab disappearance and the created window's disposition. Foreign tabs and the
original shared window survive. An ambiguous, changed, claimed, older-generation
or pre-journal allocation stays held; the initial snapshot alone never authorizes
closing its window. A failed maintenance allocation leaves its own failed receipt
and journal, without recursively allocating another cleanup connection.

Remove the compatibility fallback after
a released upstream fix and an owned start/finish check prove original-window
placement through the installed route.

`EP_BROWSER_EXECUTABLE` may name the
already installed Chrome executable when its path differs from the macOS default.
Do not pass a new user-data directory or use this adapter to launch a fresh profile.

The normal marketplace producer delivers the adapter alongside this skill on the
browser host. The SOP records its actual installed host path. Do not substitute
the copy on the calling computer or hand-copy a cache file to create another source.

The adapter accepts only an explicit `Default` or `Profile N` directory and the
Playwright extension's connect page. It forwards the full connector URL unchanged
and never prints it. Failure messages omit exception details because launch
arguments can contain a profile-specific token.

Identity metadata is a routing preflight. It does not prove that a website's session
is live. Before business actions, verify the target application's own signed-in
account and selected location. A blank connector page or a successful connection is
not application authentication evidence. If the assigned browser or website is
signed out, follow the existing authorized sign-in route. Never change profiles or
create a new one to get past the check.

## Per-job MCP route

### Installed headless policy

Do not pin `route.json`'s `headless_hook` to a versioned plugin cache. Run the
packaged `scripts/install_headless_policy.py` with one `--config` per installed
profile route. It installs a stable adapter under the user's private
`~/.config/expert-partners/browser-policy/` directory and retains an exact backup
of each changed config. It changes no protected launcher, credential or live job.
The adapter reads Claude Code's enabled user-installation receipt on startup and
before policy calls, so the next plugin update reaches every route without
another config edit. It refuses missing, disabled or ambiguous installations
instead of silently using a stale policy. Policy cache refresh still comes from
the installed hook. Verify each actual launcher after migration, not only the
adapter in isolation.

The packaged `scripts/browser_jobs.py` supplies the per-job stdio MCP route. It
runs on the browser host around the existing protected launcher. It has no network
listener, scheduler or background dispatch. The caller starts one browser job per
task and passes the returned opaque `job_id` on every ordinary browser tool call.
A missing or unknown handle is refused. There is no shared-current-tab fallback.

The route process lives as long as its client's stdio connection. It exits when
the client closes stdin or stops reading stdout, never on a timer. MCP clients
start a stdio server once per session and do not respawn it, so an idle timer
would leave the session's tools failing with "Not connected" until a manual
`/mcp` retry. An idle route holds no Chrome connection, control socket or job.

- `browser_job_start` takes a short task name and creates a separate persistent
  MCP connection, Chrome window, extension group and working page.
- Ordinary browser tools require that job's `job_id`. The current working page is
  selected from a retained Page reference in that job's private MCP process.
  `browser_tabs` uses the same indices shown by ordinary tools' Open tabs and
  lists only working pages. The connector's index is reserved and cannot be
  selected or closed. Different jobs may execute concurrently; calls within one
  job serialize.
- `browser_job_status` returns only that job's lifecycle and ownership receipt.
- Ordinary vendor error replies keep their original result and add an uncertain-outcome
  warning. Receipt timings record only an allowlisted error class, never vendor text.
  Post-call ownership verification also checks the retained working Page. If Chrome
  detached that Page while its tab survived, the job fails with `working_page_lost`.
  Finish or recover that job before further work. The route never rebinds the Page or
  replays the action. A vendor error with a live working Page leaves the job ready
  for inspection, not automatic retry.
- `browser_job_finish` and `browser_close` close only the job's own pages,
  connector and subprocess group. A peer keeps its connection and pages.
- `browser_job_recover` first reconciles a failed job's saved pages, then creates
  a new connection under the same job handle. It closes the old working pages,
  loses their task state and never replays an action. Inspect uncertain business
  results before deciding what to do on the new page.

The extension ungroups its pages on disconnect. Failed-job cleanup therefore
checks the saved browser process generation, exact tab IDs and window, the
connector's client identity, debugger attachment and the extension's current
connection claims. A moved, claimed or ambiguous page is refused. Cleanup never
chooses tabs by color, title, active focus or a guessed blank URL.

Creation provenance is separate from group membership. The private MCP process
retains an exact set of Pages it created. Chrome's tab-creation API receives the
explicit owned window and returns the new tab's birth ID. A unique nonce fragment
on the blank page binds the SDK Page to that ID before business navigation. Later
cleanup uses proven IDs and retained Pages, not the URL. An opener-owned popup is accepted only through the retained parent,
and its ID is bound using Chrome's matching opener metadata in the original
window and group. Separate-window or ambiguous popups require reconciliation;
this route does not claim arbitrary OAuth popup support. Unknown arrivals
are refused and are never adopted simply because they entered the group. Cleanup
preserves those unknown pages. An interrupted operation whose page inventory was
not checkpointed requires explicit reconciliation before recovery; it is never
reported clean from an incomplete list of IDs.
Disconnected cleanup also checks for unrecorded arrivals in the isolated window
and opener descendants across all windows, before and after closing saved IDs.
Live cleanup checks for late descendants after closing the parent pages. If the
inventory changed, cleanup stays incomplete and preserves unknown tabs.
Chrome removes opener metadata when the opener disappears, so closure also checks
all-window tab-ID deltas and refuses missing saved IDs. Close auxiliary pages with
`browser_tabs` and finish with `browser_job_finish`; a raw Page close that bypasses
the inventory checkpoint cannot be certified as clean. A concurrent unrelated
tab birth during closure can conservatively leave cleanup uncertain, while that
other tab remains untouched.

Each route checks the existing profile before starting its protected launcher.
It passes the window adapter as `--executable-path`; the launcher still owns the
profile-specific credential. It checks the launcher's configured source hash and
the MCP server version before opening a browser connection. The server reports
the Playwright core version, which differs from the launcher's MCP package version.
Do not substitute one for the other when configuring a pin.

The route calls the canonical `headless_route_check.py` policy before forwarding
URL or browser-code tools. It preserves the policy's host logging and reporting
notes, refuses a denied host and fails closed on policy execution errors. Native
consumer hooks stay enabled. Browser installation is not exposed as a job tool.

Local configuration names `host`, `profile`, `expected_account`, `launcher`,
`launcher_sha256`, `mcp_version`, `headless_hook`, `state_dir` and `bootstrap_lock`.
All facades on one host must use the same bootstrap lock. Use the hook from the
same installed operating-doctrine plugin. Run the packaged Python entry point
with `--config` and the absolute local configuration path, through the existing
SSH route where needed. Configuration and receipts are private host files. They
must not contain tokens. The owning SOP records actual installed paths and pins.

Receipts contain only lifecycle and ownership metadata, never connector queries,
page contents or tool arguments. EOF and normal termination of the facade attempt
owned-job cleanup. After an abrupt facade kill, preserve its receipts and reconcile the
exact orphan pages under the owning repair procedure. A restarted facade does
not silently adopt old handles or replay work. If Chrome restarted, saved tab IDs
are insufficient to authorize cleanup and the route refuses.

Opening another window through a shared connection does not implement ownership.
Shared cookies, sign-ins, application state and business-record ownership remain
outside tab scoping. There is no two-job limit or promise of unlimited capacity.
Report the workload and concurrency actually tested on the target host.

Create the job's window and working page before starting another bootstrap. Once
both exist, their page operations may run concurrently. Use the direct Page
reference through navigation. Do not navigate the connector page or move attached
tabs between groups as a substitute for a new connection.

The private browser pilot records actual runtime results, source hashes and host
paths. Source tests exercise forwarding, rejection, redaction, ownership routing,
policy refusal, concurrency and owned-process cleanup. They do not establish
native consumer adoption.

```sh
python3 -m unittest discover -s tools/browser-worker -p 'test_*.py'
```

## Window lifecycle

Each job owns one whole Chrome window, and the window closes when the job is done.
Completion is proven, never guessed from age or idle time.

- Binding. The lifecycle hook (`scripts/browser_window_cleanup.py`, entered through
  `hooks/browser_window_cleanup.py` and the stable user hook
  `~/.local/bin/ep-browser-window-cleanup`) adds the native `owner_session_id` to every
  `browser_job_start`. The route records the job's owner in a private ledger under the
  receipt directory (`owners/<job_id>.json`). One job has one owner session and a peer
  session cannot rebind it.
- Terminal evidence. Stop and SessionEnd mark only that session's jobs terminal. Sessions
  that never started a job never reach the M2. Codex allows SessionEnd only three
  seconds, so SessionEnd saves the terminal mark and finishes in a detached helper.
- Closure. A live facade finishes through its private same-user socket
  (`control-<id>.sock`), which accepts only a terminal job whose owner matches. After the
  owned pages close, the connector closes the whole window and the route confirms the
  window is gone. If the window also holds a tab the job did not open, only the job's own
  tabs close and the receipt records `window_disposition: preserved_shared`. A facade
  that has exited is reconciled through exact saved IDs, and any uncertainty preserves
  the receipt as `preserved_uncertain`.
- Null-ID failed allocations. A failed receipt whose `metadata` and `initial_connector`
  are both null, with no pending ownership, relay claim or disposition, has no exact ID
  to reconcile, so it would stay `preserved_uncertain` forever. Take a census of the
  signed-in Chrome by process ID (not by application name, which can reach a separate
  temporary Playwright Chrome). If no window or tab is left unmapped, record it with
  `browser_lifecycle.py --config <route.json> --record-census <job_id> --census-at
  <epoch> --windows <n> --tabs <n> --reference <where the note lives>`. The recorder
  refuses a receipt with any ID and a census taken before the allocation's last
  activity. The sweep then reports `failed_no_artifacts_by_census`. Stop no longer
  blocks on it, the hook reports it as failed, and the receipt stays failed.
- Dead browser generation. A terminal failed job from an earlier Chrome process can
  be reconciled with `browser_lifecycle.py --config <route.json>
  --reconcile-generation <job_id> --reference <evidence note>`. The command reads
  the unique running main Chrome process identity and refuses the original generation,
  active owners, missing generation evidence and relay jobs. It writes a separate
  generation receipt, not a closure receipt. The original failed receipt and IDs stay
  unchanged. The sweep rechecks the observed process identity and reports
  `failed_no_artifacts_by_generation` without contacting a transport or sending old
  IDs to Chrome. This means the original process is gone, not that restored tabs were
  closed or that the current browser has no unattributed tabs.
  An existing note that is stale, unreadable or ambiguous stays
  `preserved_uncertain`, with no live transport fallback.
- Failed-job reconciliation. A fresh maintenance connector first proves ownership
  without closing anything, records `window_removal_issued`, then removes the exact
  saved window and polls briefly until Chrome stops listing it. A missing connector is
  accepted only when every saved working page survives in the saved window, and no
  extra, claimed, attached or descendant tab is present. A retry after an interrupted
  removal finishes idempotently. Once a receipt is finished, a stale facade adopts it
  and never writes it back. A failed owned step records a static code from this
  route's own browser code (`owned_operation_failed:<code>`), or else a fixed
  Playwright or extension failure class such as `vendor_target_closed`, never vendor
  text.
- Interrupted calls. Every proven inventory also saves the newest Chrome tab ID as a
  watermark. When a call fails after it may have opened a page, cleanup reconciles
  through the same two phases only if no surviving tab anywhere is newer than that
  watermark, apart from the maintenance connector itself, so an orphaned popup cannot
  escape. A newer tab is excused only when exactly one live, ready, not pending,
  same-generation peer receipt in the same state directory, with an active owner,
  recorded it as its own birth tab, it sits in that peer's saved window, the peer's
  exact connector page carries the peer's client name, and exactly one extension
  session with that name holds both the connector and the tab. Client names are
  same-user assertions, not a privilege boundary. The rule guards against counting
  this job's orphan as a peer's tab. An excused tab is never closed, attached or
  read. Target-window extras, opener descendants and missing working tabs refuse
  first, whatever a peer claims. Every other newer tab refuses and is preserved.
  Phase two must observe the same content-free inventory digest at its start, after
  each asynchronous check and just before removal, the excusing peer receipts must
  be byte-identical, and the browser generation is checked again before and after
  removal. Chrome has no compare-and-remove, so a change after the last read is
  reported as uncertain, never success. A receipt with no watermark still requires
  manual reconciliation. `browser_jobs.py --config <file> --diagnose-failed <job_id>`
  prints the same inventory as integer IDs and static codes. It writes no receipt,
  opens only a temporary maintenance connector whose closure it verifies, and is
  never authority for a close. Finish records each cleanup step
  and the static failure code in the receipt timings, including a swallowed live
  cleanup failure.
- Connection diagnostics. At a job's first route-side failure (allocation, prime,
  the tool call, post-call verification or a sealed call) and again when failed-job
  reconciliation runs, the receipt gains one `connection_diagnostics` snapshot,
  `first_failure` and `dispose_failed`. Each holds `stage`, `at`, `connector_present`,
  `connection_lists_owned_tabs`, `debugger_attached` keyed by saved tab ID,
  `close_reason` and `unavailable`. Values are `yes`, `no` or `unknown`. A first-failure
  snapshot is read from a fresh maintenance connector, and reconciliation reuses its
  own. Both only read `chrome.tabs.query`, `getConnectionStatus` and
  `chrome.debugger.getTargets`, count only this job's exact client name and saved tab
  IDs, and never select, attach or close a tab. `close_reason` is
  `all_controlled_tabs_detached` or `user_disconnect` only when the relay's own
  disconnect wording reports it, `connector_closed` when the job's connector tab is
  gone, and otherwise `unknown`. The extension gives no reason for a reload or crash.
  A failed read records `diagnostics_unavailable:<code>` and never changes the job's
  outcome. A recovered job keeps the earlier snapshots under `previous`.- Transport close. The route kills the job's own MCP process group with SIGKILL before
  closing its stdin. A graceful Playwright MCP exit closes pages one at a time and was
  cut off part way, which left windows without their connector. A hard kill only drops
  the relay. The extension ungroups the tabs intact, and reconciliation closes them by
  exact ID.
- Isolation at birth. Chrome can place a new connector in the newest existing window when
  two jobs start close together. Each connector that finds another tab in its window
  moves itself to a new window before ownership is recorded.
- 15 minute sweep. The M2 LaunchAgent `com.expertpartners.browser-window-sweep` runs
  `browser_lifecycle.py --sweep-unowned` every 900 seconds. It finishes a job only when
  its owner row is terminal, the owning session holds no live marker, the receipt has an
  exact window ID and is not failed, pending, shared, relayed or of unknown creation
  outcome, and a read-only census shows the window holds no Grok or x.ai tab and no tab
  from another group. Everything else is held and logged, and one held job holds its
  whole session. Every decision is one JSON line in `unowned-sweep.log` in the route
  state folder, with time, action, reason, job, session and window ID; a run with
  nothing to do logs `nothing_to_close`. An owner row whose job finished more than
  thirty days ago is dropped; its receipt stays. `--sweep` still runs the plain
  terminal-owner finish.
- Cleanup receipt. When the Stop or SessionEnd finish succeeds, the hook writes
  `~/.cache/expert-partners/browser-lifecycle-receipts/<session>.json` before it
  removes the session marker, so a session that opened a browser job always leaves a
  marker or a receipt. A failed finish keeps the marker and blocks Stop once.
  `ep-browser-window-cleanup --cleanup-line [session]` prints the browser part of the
  session-wrap `Cleanup done:` line from that evidence.
- Install. `scripts/install_browser_lifecycle.py` writes the stable user hooks for
  Factory, Claude Code and Codex on either Mac, so a pinned plugin version still runs
  them. On the M4 it forwards every request to the M2 over SSH. On the M2 it also
  installs the sweep. `install_job_route.py --upgrade` points future facades at a new
  produced runtime and leaves running transports alone.
## Deployment and acceptance

### Extension 0.6 ownership

The token-authenticated 0.6 launch blanks its connector before Playwright can
inspect it. The default facade restores the connection's single initial blank
to its own extension connector, without a relay URL or token, and verifies
freshness before using the existing window isolation and exact-ID cleanup.
Extension 0.5.0 keeps its connector and status fallback.

The separate experimental relay and Aqua recovery are disabled by default.
They cannot recover default-route jobs because those jobs do not record relay
claims. When explicitly enabled, the facade verifies the enabled profile manifest and uses the
vendor protocol-v2 initial Chrome tab event followed by `extension.initialized`.
A private relay broker checkpoints the Chrome tab and window IDs before it
forwards a claim, and binds the Playwright page by matching a transient random
marker through the exact relay-owned tab. A blank page without that binding
never qualifies. Version 0.5 keeps
the existing connector-page checks and cleanup rules.

The experimental route owns tabs, not entire windows or groups. Protocol v2 does not
provide explicit window placement, a global window census, or window/group
control. A browser job can therefore own tabs in different windows. Normal
finish removes only exact live claims. It never explicitly closes a window,
and it verifies that the recorded IDs disappeared. Popup ownership requires
an opener already owned by the job. Moves and ambiguous claims fail closed.

After relay loss, an Aqua LaunchAgent invokes a signed, digest-pinned Swift
helper. It lists only tab ID, window ID and URL class and closes only the
requested exact ID in the recorded window after checking the URL class again.
The durable ledger serializes recovery with facade claims; the Chrome
generation and latest claim must match, and a superseding claim is never
treated as released back to an old job. Unknown dispositions stay on the
receipt instead of being counted as closed. Only facade consumers are in this
ledger. A prohibited non-facade connection can take ownership without a
ledger event; keep all consumers on the existing jobs facade.

The signed helper needs macOS Automation permission in Ember's Aqua login
session. Routine inventory and removal never prompt. Use the helper's
`request-consent` action explicitly in Aqua only for initial setup. Use a
stable certificate-leaf signing requirement for replacement builds; pin
each verified binary by digest. The normal `install_job_route.py --upgrade`
accepts an owner-only `--relay-v2-settings` file containing absolute `node`,
`bundle` and `helper` paths, plus `bundle_sha256` and `helper_sha256`. The
installer validates the independent census. Recording dependencies alone
does not enable the relay, including on previously configured hosts. The
separate `--enable-experimental-relay-v2` flag opts in on 0.6 only. Upgrading
with the settings file and without the enable flag returns future jobs to
the default connector; it does not reconcile old claims or restart Chrome.

Use the existing producer and owning runtime configuration. Do not hand-edit a
marketplace cache or change a shared launcher while another job owns it. Keep the
previous executable-path setting so rollback is one step, and start a fresh job
connection after the old job finishes. Never restart Chrome to roll back this adapter.

The packaged `scripts/install_job_route.py` is the shared-entry producer. Given
the verified produced skill, private route settings and the exact existing
launcher hash, it preserves the protected bootstrap byte-for-byte in an
owner-only backup, writes private configuration, then atomically replaces only
the entry script. Future MCP starts receive the job facade. Existing transports
keep running until their own safe boundary. No browser, native app, daemon,
credential source or scheduler is restarted. The same installer restores the
original script only after verifying both installed and backup hashes.

Use `--settings`, `--runtime`, `--config` and the existing absolute `--python`
interpreter path for installation. Use `--config` and `--rollback` to restore
the entry. Settings contain the existing protected launcher's path and hash;
the generated private configuration points its child launches at the retained
bootstrap. Never point a facade's child launcher back at its facade entry.

A source change is not an installed route. Verify Codex, Claude Code and Ember
separately with multiple distinct connections, windows, groups and owned test pages,
overlapping real page operations, peer-tab exclusion and cleanup that preserves
the other job. Exercise a supported reconnect path with the original owned-page
disposition established before replacement. Preserve headless-route policy checks
and the visited-host feed on every consumer. A terminal helper that bypasses those
checks is not an accepted integration.

Describe the route as installed only on the consumers where it actually runs.

## Known site conflicts by profile

Replit workspace in the Ember profile. On the playwright-ember route, loading the
signed-in https://replit.com/@theallisongaddy/expert-partners-hq workspace makes Chrome
detach the debugger from the working tab. The tab stays open, so the next call finds the
page closed and the job fails with "Operation outcome uncertain". The cause was confirmed
on November 28, 2026. With the Ember profile's ChatGPT extension (version 1.26.1120.11331,
debugger permission) turned off, the same page passed twice, and it failed three of three
before. Other Replit pages, such as the profile page, work on the Ember route. In a Replit
workspace editor page, block the `*.replit.dev` preview frame first, as browser-automation
Rule 2 shows. Replit work that must act as Allison belongs on `playwright-allison`.
