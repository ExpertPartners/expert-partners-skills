---
name: browser-automation
description: >
  Scripted browser work through the signed-in Chrome on Ember's M2, the computer set aside
  for AI browser work. Fires when a task needs a browser to get something done, above all
  GoHighLevel jobs that need authorized browser recovery or a UI-only operation (such as
  merging contacts, settings and UI-only screens), and also any site with no API, page
  checks, screenshots, or data pulls. Always works in the already signed-in Chrome through
  the shared Playwright Extension connector, which never raises Chrome's debugging prompt,
  never opens a fresh or signed-out browser, assumes Chrome and 1Password access until a
  real failure, picks the most durable and fastest path, keeps one working tab per task,
  and closes its owned Chrome session before it reports.
  Claude Code and Codex reach it through the playwright-ember, -don or -allison tool. Defers to
  ember-browser-routing on which machine runs browser work. It inherits the
  operating-doctrine and never overrides it.
# --- skill-map metadata (zone, tier, status required -- ruling 14) ---
# Approved by Allison 2026-10-20 (session on Ember's M2).
tier: plugin
zone: hands
status: live
inherits: operating-doctrine
defers-to: [ember-browser-routing, connection-first-implementation]
brand-scope: null
subtitle: "signed-in Chrome automation on Ember's M2, GHL first"
---

# Browser Automation

Allison is the CEO. AI is the implementer. Ember's M2 is a computer set aside for AI to use
the browser, and its Chrome is already signed in to the tools the business runs on. This
skill is how any AI session does real work there, especially in GoHighLevel, where much of
the work has no background API.

## Rule 0. Headless route first

<!-- RULED-BY: HQ Business Brain, [HQ][V1.0] Decision Log, Headless first, then the M2 browser, never a block date:2026-11-08 -->

Check the exact action, not just the domain. Use a live headless route when it can
complete the task. A connector that attaches next turn is not available this turn.
Use an authorized alternative now, without asking the founder to reply “Continue”.
If a provider boundary genuinely prevents progress, state that limit, not a permission request.

Codex handles authorized routine browser work directly on the M2. A browser job is a technical window handle. It creates no company assignment, project, log entry or Factory dispatch. Keep company work with its existing owner and record. For personal founder work use the isolated private browser launch outside company workspaces. Keep private details out of company records, searches, delegation, labels and titles. Preserve platform permissions, account selection, credential protection and owned-window cleanup.

For a private request, use the installed `codex-private-browser` command from a personal terminal with the task on standard input. It defaults to the existing Ember route; `--route allison` or `--route don` explicitly selects that configured Chrome account route. Chrome account selection never implies a different macOS user. Never put the request in arguments or copy a private result into company chat. When a run fails or is interrupted, the launcher prints one fixed status line (`failed` or `interrupted`) that says cleanup was not confirmed; it never reruns the task and never copies the result. For company work use the ordinary configured browser tools. In both cases, finish the exact handle before reporting.

For Alexa+ Web identity capability and its current fail-closed limitation, see
[the narrow identity preflight](references/owned-connections.md#alexa-identity-capability-preflight).
It requires no browser job. An `unavailable` result is not account verification.

Before any browser work, check the system in this order and stop at the first step that
applies.

1. **A connected MCP server or connector.** If one covers the action, use it.
2. **An API or CLI with its 1Password item.** Use it if it covers the action. Read the secret from 1Password at the
   moment it is needed and never print it.
3. If setup is pending or the authorized operation is available only in the UI, use the
   approved M2 browser when route policy permits it. A missing integration does not require
   commissioning a build. Keep live route restrictions and genuine denials in force.

The access map, a Google Sheet owned by Keys and Sign-Ins, lists each system, its hosts, its
headless route, its 1Password item and its status. The plugin's headless route check hook
(`hooks/headless_route_check.py`) checks browser navigation and `browser_tabs` new tabs
against it, and the URLs that `browser_run_code_unsafe` and `browser_evaluate` code
navigates to. A live map entry normally directs you to the named route.
For Time Doctor, use the read route for data. Only if the authorized review needs
the actual rendered dashboard, activity summary, timeline or screencast frames and no headless route
can provide it, navigate directly on Ember's M2 to the corresponding view at
https://2.timedoctor.com/dashboard, https://2.timedoctor.com/activity-summary,
https://2.timedoctor.com/timeline or https://2.timedoctor.com/screencasts.
Screencast metadata is not image evidence. Never substitute a browser for a provider, account,
access or privacy denial. These views grant no permission to inspect other data.
It lets a host whose system is setting up through, because the M2 browser is the next route
until the headless route is live (headless first, then the M2 browser, never a block). It lets a
vendor with no API through, and it lets an unmapped host through and logs it for Star's
nightly miss check. In browser code, write every navigation target as a full `https://`
URL, because the hook refuses a relative one it cannot resolve. It cannot see a URL held in
a variable, and a host shared with a feature that has no API stays open, so the order above
binds even when the hook lets a call through. A refusal names the route to use.
Switch to it. If the refusal is only out of date, update the hook.

## Rule 1. Signed-in Chrome only, through the shared connector

Open connections through the installed route's preflight, which checks the assigned
existing profile and signed-in account. Don't create a profile or pick another browser
to get past a failed preflight. A connector page or blank working tab is not a website
login, so check the application's own signed-in account and location as you work.

Every browser action runs in the signed-in Chrome on Ember's M2, reached through the
Playwright Extension with the shared connector below.

- Never launch a browser. No `chromium.launch()`, fresh profile, `--isolated`, incognito,
  headless, or copied cookies or logins.
- Do not attach through Chrome's remote-debugging port (`connect_over_cdp`). Chrome asks
  "Allow remote debugging?" on every new connection there, which stops unattended work.
  Use it only when the connector itself is down, and say so.
- If the connector cannot reach Chrome, that is a problem to report, not a reason to open
  a signed-out browser.

## Rule 2. Assume access until proven otherwise

Start every task assuming Chrome is signed in and 1Password is available. Do not ask
Allison whether you have access. Try first.

Report a block only after one of these really happens. A sign-in page by itself is not a
block.

- The connector fails to connect twice in a row.
- A sign-in page appears and neither the 1Password fill in Chrome nor single sign-on gets you
  in.
- MFA, CAPTCHA, or a human approval screen appears.
- A sign-up page or a new consent screen appears, which is new account access.

Check which kind of failure happened before starting any sign-in flow.

- A connector or blank page, a profile preflight error, or a `working_page_lost` error is a browser connection issue. Start with ownership and cleanup. After an uncertain action, use a fresh owned page in the same assigned profile to verify the original outcome before retrying.
- A verified application page in the assigned profile can show a real sign-in prompt because the application's session expired or its policy requires reauthentication. Use the existing saved login or linked single sign-on flow on that page. An account chooser alone does not require a human.
- Use Rule 2b when the verified page requires an action only the person can complete, such as a passkey or device approval, MFA, CAPTCHA, new consent, or a sign-in the approved routes cannot complete. Report the specific visible prompt and the required action.

## Rule 2a. Follow the trail before you ask

Allison leaves a trail. The Ember Chrome on the M2 is already signed in to the business
tools, its bookmarks bar goes straight to them, and 1Password holds every login. Asking her
about access before following that trail is the most common way AI stalls her work.

1. Follow Rule 0. Use the MCP server, connector, API or CLI when it covers the operation.
   Otherwise use the permitted existing M2 route directly.
2. Otherwise open the page with the route the Which profile section picks for the account
   the task needs, `playwright-ember` by default. You are almost always already signed
   in. Look before you assume you are not.
3. On a real sign-in page, use 1Password before anything else, every time. Saying you
   cannot sign in without an actual 1Password attempt is a failure of this rule.
   - If the 1Password inline menu or icon appears in the username or password field, use
     it to fill the saved login.
   - Otherwise fill from the matching 1Password item with one sealed call, as the
     1Password section below shows. The password goes from 1Password to the page inside
     that call and never enters the session.
   - Or use the site's Sign in with Google or other single sign-on button for an account
     already linked to it.
4. Only if all of that truly fails, follow Rule 2b and tell Allison the one thing only
   she can do.

<!-- RULED-BY: HQ Business Brain, [HQ][V1.0] Decision Log, 2026-11-03 entry "AI uses the sign-ins Allison set up, without waiting for her" date:2026-11-03 -->

When 1Password in Ember's Chrome on the M2 offers a saved login, or a site offers Sign in with
Google or another single sign-on for an account already signed in there, sign in and keep
working. 1Password fills the credential itself, so no AI types or sees a password. If an
account chooser appears, pick the identity already linked to that site, the one its 1Password
item or saved account names. A sign-up page or new consent screen is a human step, so leave it
open and tell Allison.

Never ask her which browser to use or whether you are signed in. Do not use the Claude in Chrome extension for this work. It
drives Allison's own Chrome on the M4. `playwright-ember`, `playwright-don` and
`playwright-allison` are the browser routes to the M2.

### Which profile

<!-- RULED-BY: HQ Business Brain, [HQ][V1.0] Decision Log, 2026-12-02 entry "On-demand concurrent access restored as the browser-profile operating direction" date:2026-12-02 -->

All three company Chrome profiles on the M2 are maintained routes. Every AI, in Factory,
Claude Code, Codex and Claude projects, picks the route by the signed-in account the task
needs:

| Route | Profile | Account |
|---|---|---|
| `playwright-ember` | `Default` | ember@expertpartners.com |
| `playwright-don` | `Profile 2` | don@expertpartners.com |
| `playwright-allison` | `Profile 3` | allison@expertpartners.com |

Use `playwright-ember` when the task names no account. Use `playwright-don` or
`playwright-allison` when the work must act as Don or Allison, or the site is only signed
in there. Each route opens only its own profile, so never sign in, sign out or switch
accounts inside a profile to reach another identity, least of all in the shared `Default`.
If the account the task needs isn't signed in on any profile, report it as a gap with the
site, the account and the exact error.

All three routes are on in the client configs on both Macs. A route that has no job open
holds no Chrome connection. `browser_job_start` makes the connection and the job's own
window only when the task needs it. Several AIs can run jobs at the same time, in the same
profile or in different ones. Each job gets its own window, and each AI finishes only its
own job. The Dec 1 rollback notes stay in
`~/.config/expert-partners/client-route-rollback-20261201/` and the Dec 2 restore notes are
in `~/.config/expert-partners/client-route-restore-20261202/` on each Mac.

If the working page loses its connection right after a navigation, with "Target page,
context or browser has been closed", check whether a password manager or other extension
that runs on every page was added or reset to run on all sites, and set it to On click.
This fixed the same error in Don's profile on Nov 22, 2026.

In a Replit workspace editor page, the open app preview pane loads the app inside a
`*.replit.dev` frame. In Ember's profile a frame attached inside that preview makes Chrome
drop the debugger from the tab about 7 to 12 seconds after load, and Playwright reports
"Target page, context or browser has been closed". The 1Password extension loads into
every frame there, which matches the known Chrome behavior of detaching when another
extension's frame appears in a debugged tab. Other replit.com pages are not affected.
Before the first navigation to a Replit workspace editor page in a job, block the preview
frame for that page only, in one `browser_run_code_unsafe` call:

```js
async (page) => {
  await page.route((url) => url.hostname.endsWith('.replit.dev'), (route) => route.abort('blockedbyclient'));
  await page.goto('https://replit.com/@<owner>/<app>?tool=deployments');
}
```

With the route in place the editor, Publishing pane and Git pane stayed open past 40
seconds; only the preview pane shows an error. After `browser_job_recover` the job has a new page, so add the route again before
going back to the editor. Do not use this on the published site or the preview URL itself.

## Rule 2b. When Allison is watching, pause and let her help

Allison sometimes watches the M2 screen and wants to help get a sign-in through. Pause
whenever she says she is watching or offers to help, and whenever MFA, a CAPTCHA, a
consent screen or a sign-in that 1Password and single sign-on could not clear appears.

1. Stop every browser action in this job at once. No clicks, typing, navigation, reloads
   or retries while she is acting.
2. Bring this job's window to the front so she can see it. From the job's connector page,
   `chrome.windows.update(windowId, {focused: true})` on the job's own window only.
3. Tell her in one short message which window, what is on the screen and the one thing to
   do, for example "The HighLevel window is asking for the code sent to your phone. Type it
   there and tell me done."
4. Wait for her answer in the same turn. In Factory use AskUser so the turn stays open.
   Ending the turn lets the lifecycle hook close the job's window and lose her screen.
5. When she says done, read the page to confirm she got through, then carry on. If she
   says she is not at the screen, keep the job open, record the pending tab as Rule 4
   says, and continue any work that does not need that page.

Never finish the job, close her screen or move to another page while she is helping.

## Rule 3. Most durable and fastest, not easiest

Choose the path that finishes the whole job reliably and quickly.

1. **Headless whenever the system has it.** Rule 0 decides. Contacts, tags, custom fields,
   opportunities, and messages in GHL have API routes, so they never go through the
   browser. Do not split one job across tools just because one step is easier somewhere.
2. **Use Ember for genuine gaps or authorized recovery.** For HighLevel workflows, first check
   native operational MCP, then authorized Marketplace or API operations, then existing
   PartnerSync or n8n automations. Workflow v3 support depends on the operation's grant
   and the destination location's eligibility. An inventory read proves only inventory.
   Diagnose connector failures first where practical. Record the reason for browser use,
   including the affected operation. Check current support for contact merges, settings
   and other features when beginning a new kind of job.

Durable also means scripts that survive GHL interface changes. Use visible text, roles, and
labels to find things, not fragile CSS paths. Wait for the page to be ready instead of
using fixed sleeps. GHL draws much of its app inside iframes, so look inside frames before
deciding an element is missing.

## Rule 4. Browser tabs stay clean

Every AI-opened tab is covered, including native opens without a registered job
and popup descendants. Follow [automatic AI tab ownership](references/all-ai-tabs.md)
for the owned opener, background observer, native hooks, activity lease and full
Chrome restart verification. Preserve saved sign-ins and website permissions.

Closing a job's tabs or windows must preserve its existing profile's saved sign-ins
and permissions. See [saved profile state on macOS](references/chrome-profile-state.md)
for the Keychain readiness helper and the distinction between window cleanup and
retaining browser data. Never clear cookies, delete a profile or sign out to clean up.

The M2 is shared by every project and agent. Leftover tabs slow it down and confuse other
sessions. Follow the HQ Rulebook's Chrome session cleanup rule and the November 27, 2026 Decision Log.

Close the whole Chrome session you opened as soon as the browser step ends and before reporting, except a recorded pending human-handoff tab, which stays open only until its return or closure condition is met. This applies to a new instance, window or profile session opened with Playwright, Claude in Chrome or any other route on either Mac. If you used a Chrome session someone already had open, close only the tabs you opened and leave their browser running.

- One working tab per task. Reuse it by navigating in place instead of opening a new tab
  for each page.
- Open a second tab only when you truly need two pages side by side, and close it right
  after.
- Keep the job's own "Welcome" connector page while its connection is active. Create
  and retain a separate owned working Page. Do not navigate the connector page as the
  working page or reuse another job's connector.
- Finish the owned window with `browser_job_finish` as soon as the browser step ends.
  In a pre-existing human session, close your exact tabs.
  `browser_close` alone leaves the tab open in extension mode.
- After a crash or reconnect, reconcile and close the leftover session or tabs you own before starting again.
- Keep a human verification handoff, such as a sign-in or MFA step, in this job's own
  owned working tab, where the job can recover and close it. Before opening any page
  outside the job, verify an authorized route that can close it. Without one, do not open
  it unless an explicit exception is recorded.
- No completed owned tab survives your report. While a human step is still pending,
  record the exact tab, its owning job, the return condition and when it closes.
- Never close another AI's tabs or Allison's. The extension gives each connection its own
  tab group and shows it only those tabs, so work only inside your own group.
- Each job owns one whole Chrome window. When the job is done, the whole window closes.
  `browser_job_finish` closes it, and the lifecycle hook closes it at Stop and SessionEnd
  for every job the session started. A sweep on the M2 every 15 minutes closes windows of
  jobs whose session has ended and holds and logs anything it cannot prove, including
  the signed-in Grok session. A window that also holds a tab the job did not open, Allison's
  or another job's, stays open and only the job's own tabs close. Preserve other sessions.
  If you started a separate browser instance or profile session, close that entire owned session.

## The setup on Ember's M2

The route itself lives in one place, the AI Implementation SOP in HQ Company Core
(sections 5 and 8, and How code sessions reach the M2). If this table and the SOP ever
differ, the SOP wins. Verified live Nov 2, 2026, after the Nov 1 M2 rebuild.

| Item | Value |
|---|---|
| Machine | Ember's M2 only. Each installed route names its authorized macOS user and GUI domain independently from the Chrome profile account. Concurrent macOS users are not interchangeable |
| Chrome profiles | Three, all in the one Chrome, each with the Playwright Extension. `Default` is Ember (ember@expertpartners.com, allison@ also added in Google). `Profile 2` is Don (don@expertpartners.com). `Profile 3` is Allison (allison@expertpartners.com). Verified Nov 21, 2026 |
| Routes | `playwright-ember` reaches `Default` through `/Users/ember/maintenance/chrome-signed-in-mcp.sh`. `playwright-don` reaches `Profile 2` through `chrome-don-mcp.sh` and `playwright-allison` reaches `Profile 3` through `chrome-allison-mcp.sh`. All three are maintained and on in the client configs on both Macs (Decision Log, December 2, 2026) |
| Factory on the M2 | The Factory daemon on the M2 runs as a background launchd agent, and macOS refuses its child processes reads of Chrome's `Local State` and `Preferences` (`Operation not permitted`). A route launched straight from the daemon then fails every `tools/list` with "Browser job request refused" while the UI shows it connected. So each M2 Factory route starts through SSH, which runs the route with normal file access: `playwright-ember` and `playwright-allison` over loopback SSH to `ember@::1`, each with its own key whose forced command is its route script and its own short `ControlPath`, and `playwright-don` through `droid computer ssh`. Never point two routes at the same `ControlPath`, because a shared master would run the first key's route. Verified Dec 2, 2026 |
| Shared connector | `/Users/ember/maintenance/chrome-signed-in-mcp.sh` (Playwright MCP 0.0.83, pinned, `--extension`) |
| Extension tokens | One per profile, in the 1Password Automation vault. Ember is item ID `2i4x6x47noqy4ec475ez3zovpu`, Don is `Playwright MCP Extension Token - Don`, Allison is `Playwright MCP Extension Token - Allison`. Each route reads an owner-only copy in `~/.config/ember/` (`playwright-extension-token`, `-don`, `-allison`), because SSH sessions cannot unlock the Keychain |
| Job runner | None since the rebuild. `pw-run` is gone |

Claude Code and Codex start on Allison's M4 and reach that Chrome through the named
`playwright-ember`, `playwright-don` and `playwright-allison` routes. The name does not prove that each chat received a separate
physical connection. Read the SOP for the installed per-job consumer route.

```text
command: ssh
args:    -T -o BatchMode=yes -o ConnectTimeout=8 ember /Users/ember/maintenance/chrome-signed-in-mcp.sh
```

- There is no `playwright` or `playwright-atlas` server. Any config or note naming them, a
  `/Users/allison` path, or a separate browser profile is out of date. Do not guess a route;
  read the SOP.
- Never use Claude in Chrome, the Codex browser, Chrome or computer-use plugins, or a local
  Playwright plugin. Each one drives Allison's M4 or a signed-out browser.

Concurrent jobs require distinct persistent connections, owned windows and working
pages. Create each window before extension attachment. A group color organizes the
connection's tabs but does not isolate cookies, application identity or business
records. Each record still has one editor. The AI acts as whoever is signed in, and
changes show under that person's name. Follow the full ownership and recovery steps
in [ember-browser-routing](../ember-browser-routing/SKILL.md).

### Chrome settings that keep the M2 clean

- Chrome must run with `--silent-debugger-extension-api`, which hides the "Playwright
  Extension started debugging this browser" bar. The login item
  `~/Library/LaunchAgents/com.expertpartners.chrome-quiet.plist` opens
  `~/Applications/Chrome AI.app`, which starts Chrome with that flag, last-session restore
  and the Default profile. Chrome started any other way (a crash relaunch, Finder,
  Spotlight, a link from another app) runs without the flag and the bar comes back.
- Check it at the start of browser work with `ps -axo args | grep "Google Chrome.app/Contents/MacOS/Google Chrome"`.
  If the flag is missing, restart Chrome only when the extension's `getStatus` lists no
  other connected AI job and Allison is not using the M2 screen. Quit Chrome normally with
  `osascript -e 'quit app "Google Chrome"'`, reopen it with
  `open "$HOME/Applications/Chrome AI.app"`, and confirm the flag with `ps`. If another
  job is connected, leave Chrome running and say the bar stays until the next clean
  restart.
- The job's first tab is the extension's connector page. It shows "Connected. This tab
  belongs to the AI browser job ..." and closes when the job finishes. A connector page
  that says "Missing mcpRelayUrl parameter in URL." comes from a facade started before
  that fix was installed. The connection still works, and a fresh job shows the new text.
- In both profiles, Settings, Appearance, "Automatically pin new tab groups to the bookmarks
  bar" and "Show tab groups in bookmarks bar" are off, so AI tab groups never pile up on the
  bar. If buttons ever reappear, turning "Show tab groups in bookmarks bar" off clears them
  all at once.

### Running a job

Use the installed owned-connection route from the SOP. Keep its transport handle and
the exact working Page reference for this job. For a scripted job, create that Page
once from the owned context and retain it through navigation. `browser_run_code_unsafe`
receives the current Page, which may initially be the connector rather than the
working Page. Verify the exact target before acting. Use ordinary browser tools only
through this job's verified connection.

When the installed route exposes `browser_job_start`, start a new named job for
this task and pass its returned `job_id` on every browser tool call. Finish it with
`browser_job_finish` before reporting. Never borrow another task's handle. A failed
action has an uncertain outcome and is not automatically replayed. The packaged
route supplies the separate connection and window, retains the working Page and
checks headless policy internally as well as through native consumer hooks.

For one call that reveals or moves a secret, pass `sealed: true` with only `code` to
`browser_run_code_unsafe`. The route then captures no console, page errors, network
events, snapshot or tab headers, does not echo the code, and answers only
`{"sealed": "ok"}` or a fixed error code. Stage the page with ordinary read-only calls
first. After the sealed call the job accepts only `browser_job_status` and
`browser_job_finish`; confirm the result with a fresh job. Treat any sealed error as an
uncertain outcome: reconcile and stop, never repeat the call. Each job receipt keeps
stage timestamps for its recent calls, with no page content.

The existing-profile window adapter is packaged with this skill. Its
[connection procedure](references/owned-connections.md) explains its boundaries. Do not replace a failed connection or replay an uncertain tab creation until the original
owned-page disposition is known.

### Health check

Open a new tab at `https://accounts.google.com/SignOutOptions`, read the signed-in emails
with `browser_evaluate`, and expect `ember@expertpartners.com`. Finish the job and confirm
the owned Chrome window closed.

### Rotating the token

Open the extension's status page in the `Default` profile, click "Generate new token",
copy it, and replace the value in the 1Password item. Copying it with its
`PLAYWRIGHT_MCP_EXTENSION_TOKEN=` label is fine, because the connector strips the label.
Then copy it from 1Password into `~/.config/ember/playwright-extension-token` (owner-only)
with `op read`, and run the health check. Repairing or reinstalling the extension in
Chrome also makes a new token, and the extension then answers "invalid token provided"
until both copies are updated. Never print, log, or paste the token anywhere else.

## 1Password

For a browser sign-in, use 1Password as Rule 2a says, every time a sign-in page appears.
When the 1Password inline fill is not offered in the page, fill the login from its
1Password item with one sealed `browser_run_code_unsafe` call. Inside that call, read the
AI Workers service-account token from `/Users/ember/.config/ember/op-sa-token` and run
`/opt/homebrew/bin/op read "op://<vault>/<item id>/password"` (and `username`) with
`OP_SERVICE_ACCOUNT_TOKEN` set only in that child process, then fill the fields and submit.
Find the item and its ID first with `op item list` metadata, never `op item get` with
fields revealed. Stage the page with ordinary read-only calls first, and confirm the result
with a fresh job, because a sealed job then accepts only status and finish. Run the sealed
call while the job's current page is its working page. A sealed call that fails returns
only `sealed_outcome_uncertain` and leaves the job failed, so check the page from a new job
before trying again.

```js
async (page) => {
  const proc = Buffer.constructor('return process')();
  const fs = proc.getBuiltinModule('node:fs');
  const cp = proc.getBuiltinModule('node:child_process');
  const env = {...proc.env, OP_SERVICE_ACCOUNT_TOKEN:
    fs.readFileSync('/Users/ember/.config/ember/op-sa-token', 'utf8').trim()};
  const read = (f) => cp.execFileSync('/opt/homebrew/bin/op',
    ['read', 'op://VAULT/ITEM_ID/' + f], {env, encoding: 'utf8'}).trim();
  await page.getByLabel(/email|user/i).fill(read('username'));
  await page.getByLabel(/password/i).fill(read('password'));
  await page.getByRole('button', {name: /sign in|log in|continue/i}).click();
}
```

Never print, log, save or commit a secret, and never read a password into the session's
own context. Use the `op` command the same way for secrets a script or the connector
needs, such as the extension token. If a GHL session has expired, sign back in with the 1Password fill or single sign-on
before reporting anything.

## GoHighLevel guardrails

- **Right location.** Work in the right sub-account, not Legacy Expert Partners.
- **Capture state first.** A screenshot plus the values you are about to change gives you
  a way back.
- **Bulk changes** follow the ghl-tag-audit-and-cleanup pattern, with a rollback export.
- **Contact merges, deletes, sends and workflow publishing** can't be undone, so export
  what you need first, then go ahead.
- **Say what is there.** Report what the API or screen shows after the change.

## Writing and keeping jobs

- A job that will run again lives in the repo that owns the work. One-time work runs from
  the session scratchpad. Never in this skills repo, never in a business brain.
- Respect site terms, keep the pace human, and never get around a CAPTCHA or bot block.
- There is no scheduled browser runner since the Nov 1 rebuild. A browser job that needs
  to run on a schedule is a build for the Ember Rebuild room, not a cron line.

## Every AI on the M2

This skill ships in the operating-doctrine plugin of the expert-partners marketplace, which
Claude Code, Claude surfaces, and Codex load. Claude Code and Codex reach the M2 browser
through the installed per-job `playwright-ember`, `playwright-don` and `playwright-allison`
routes. Each job needs a distinct
retained connection and a window created before attachment. The shared skill teaches
the procedure, while the installed launcher and consumer prove its actual behavior.
Verify source publication, local delivery and real use separately.

## Execution by surface

Claude Code, Codex and Factory sessions with the installed `playwright-ember`,
`playwright-don` and `playwright-allison` routes run browser jobs directly as this skill describes.

Loading this skill in ChatGPT, Claude chat or Cowork does not give that chat a
shell. On those surfaces use the existing Factory connection, following
`factory-operator`. Call `find_owner` first and reuse a matching existing
assignment. Otherwise call `start_and_watch` once with the first prompt line
`Control Room - Browser job`, Auto Model and High autonomy, on Ember's M2, the only machine for
browser and visible work. Never open or control M4's browser. Give the
session the inputs, the user's request, this canonical skill path and the steps
below. Read the completed result and its saved outputs before reporting. A
session ID or accepted dispatch is not completion. Never put credentials in a
dispatch, and never ask the user to paste a prompt or relay output. If the
connection is absent, use the `factory-operator` Control Room direct line. If
neither route can be reached, report the attempted route and the execution gap.

The session runs its own browser job, finishes it, saves any evidence or document
to its existing Drive home, and returns the links and the two report lines.

## Reporting

Say what ran, where, and what came back, with real output and links. A page that loaded is
not proof the change landed, so look at what GHL shows.

A session that used a browser ends its report with these two lines, which the headless
route hook supplies.

```text
Headless route checked, <system>, <result>
Tabs left open, none
```

The result is one of `live, used <route>`, `setting up, browser used`,
`no API, <reason>`, `not on the access map, <what you did>`, `not checked, <why>`, or
`Ember browser, <operation and observed gap or recovery reason>`. For example, when the
location returns the named error and an authorized operator uses the workflow builder,
report `Headless route checked, GoHighLevel workflows, Ember browser, definition read returned WORKFLOW_API_NOT_ENABLED_FOR_LOCATION`.
The headless route check hook hands the session the line to use, both when it refuses a call
and when it lets one through.
