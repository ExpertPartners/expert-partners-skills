# plugin-sync

Local jobs that keep Codex and Claude Code on each Mac carrying every plugin in this repo, plus a daily check that flags any surface that falls behind. They live here, not loose on a Mac. The GitHub repo stays the canonical source, and delivery uses only the native `codex plugin` and `claude plugin` commands. Cloud surfaces (claude.ai, Cowork, ChatGPT) sync on their own and never depend on either Mac.

| File | What it does |
|---|---|
| `codex-sync.sh` | Fast-forwards to `origin/main`, checks the selected source, refreshes the primary marketplace and verifies installed versions. An adopted Codex pair also requires separate workspace and effective provider checks. Only the guidance member of that pair can refresh automatically. Names in `codex-skip.txt` are never added. |
| `claude-code-sync.sh` | Fast-forwards this checkout to `origin/main`, runs `claude plugin marketplace update expert-partners`, updates every enabled plugin that is behind, installs any that is missing, then reads the versions back with `claude plugin list --json`. |
| `factory-update.sh` | Updates Expert Partners plugins in Factory with `droid plugin marketplace update` and `droid plugin update <plugin>@expert-partners-skills --scope user`. A running Factory session resolves plugin hooks to the absolute release folder it started with, and the update removes that folder, so every running session's hooks fail with "No such file or directory" until restart. While the update runs (every 50 ms) and again after it, the script points each removed release folder at the plugin's current release, so running sessions keep working on the current hooks. It never edits plugin content. Run it instead of the bare `droid plugin update`. |
| `drift-check.py` | 8:00 AM. Reports per-plugin source publication, installed delivery, enabled state and runtime use separately as JSON. Missing cloud evidence stays unknown or unverified; local Claude caches are supporting evidence only. Judges installed content against the plugin folder fingerprint, not a moving repository HEAD. Exits 0 verified, 3 unverified, 2 behind, 1 failed. Only maintains an existing open legacy tracker row; never appends or reopens one, and never marks Done unless structured verification is verified. `--dry-run` writes nothing; `--offline` uses the local checkout without GitHub, Google or writes. |
| `com.expertpartners.codex-plugin-sync.plist`, `com.expertpartners.claude-code-plugin-sync.plist` | Launch agent templates. Each runs its sync script at login and at every five-minute mark while the Mac is awake. `@HOME@` and `@CHECKOUT@` are filled in by `install.sh`. |
| `install.sh` | Renders the two templates for this user's home and the checkout it runs from, backs up any different installed copy as `<name>.plist.bak.<time>`, lints them, reloads both jobs, and prints which `codex` and `claude` binaries they will use. It refuses a checkout whose origin is not ExpertPartners/expert-partners-skills. Safe to run again. It does not touch the drift-check plist. |
| `legacy-skills.py` | Called by both sync scripts after each full delivery run. Retires the ten audited old user-tier helpers once the operating-doctrine plugin that replaces them is proven installed, enabled and byte-equal to the repo on that surface. See "Old user-tier copies" below. |
| `chatgpt-import-check.py` | Checks every plugin against OpenAI's published import rules, and checks source coverage: a live `SKILL.md` (front matter with `name` and `description`) outside a marketplace plugin's `skills/` folder, or a plugin missing from `.claude-plugin/marketplace.json`, fails. Retired pointers without front matter, deployed copies and git history pass. `tools/validate-job.sh` runs it. |

## How a run behaves

- **When it runs.** At login, then at minutes 0, 5, 10 and so on. A slot missed while the Mac sleeps runs once on wake. A run that fails because the network is down is tried again at the next slot. Nothing wakes the Mac, and nothing depends on a chat staying open.
- **One run at a time.** Each surface holds its own lock, so a second run of the same job exits quietly while the first finishes. The lock is released by the system when its holder exits, so a crashed run never blocks the next one. The two jobs share a short wait for the checkout and otherwise run side by side.
- **Source first.** The checkout must be on `main`. The job fetches `origin/main` and fast-forwards only. If the fetch fails, the checkout is on another branch, local commits are not on GitHub, or a local edit is in the way, the run stops and reports a failure without running the CLIs. It never resets, stashes, or discards local work. After a fast-forward the updated script runs, not the old one.
- **Stable working directory.** Launch agents start in the user's home, and both scripts leave any caller checkout before updating or running native commands. Source, state and binary override paths remain absolute. Native marketplace refresh may replace its checkout; inventory and readback must not inherit that deleted directory.
- **Quiet when current.** A current receipt for a combined plugin permits a fetch-only run until the next commit, failure, daily check or `PLUGIN_SYNC_FORCE=1`. Paired Codex installs recheck the source and both providers every time.
- **What it leaves alone.** Installed but disabled plugins, other marketplaces, and plugins that are no longer in this repo.
- **Binaries.** `CLAUDE_BIN` or `CODEX_BIN` win when set. Otherwise Codex is looked for in the ChatGPT app (`/Applications`, then `~/Applications`), then on `PATH`, in `~/.local/bin`, Homebrew, `/usr/local/bin`, Volta, and the newest nvm Node version. Claude Code is looked for on `PATH`, then in `~/.local/bin`, `~/.claude/local`, Homebrew, `/usr/local/bin`, Volta, and the newest nvm Node version. `<script> --locate` prints the one it picked.

## Receipts

After a successful operating-doctrine Factory update, `factory-update.sh` also
refreshes an already-installed `~/.local/bin/codex-private-browser` from the new
native plugin release. It never runs the launcher, creates a missing shortcut,
changes `/opt/homebrew/bin/codex-private-browser`, or edits cached plugin content.
The local executable's mode, group and extended metadata are retained, including
a read-only mode. Before atomic replacement, the previous bytes are verified in a
content-addressed backup under `~/maintenance/browser-shortcut-backups/`, recopied
on each run so it carries the executable's current metadata; the output records the source,
SHA-256 and backup path. A failed plugin update or missing packaged launcher
leaves the shortcut unchanged and reports failure. Future updates use this same
producer. To roll back, copy the reported backup over the local executable with
metadata preserved; the Homebrew symlink stays untouched. The next successful
producer update rolls forward again.

Each run writes small JSON receipts to `~/Library/Application Support/plugin-sync/`:

- `source.json` is the source receipt: the checkout, its commit, the commit published on GitHub `main`, and whether the fast-forward worked.
- `codex-delivery.json` and `claude-code-delivery.json` are delivery receipts: the commit delivered, each plugin's repo version, installed version, enabled state, and result, and any failure.

A delivery receipt shows what is installed on this Mac. Runtime use stays unverified until a new or reloaded session actually loads the skill, and no local file proves delivery to a cloud surface.

## Old user-tier copies

`intake`, `new-project`, `session-home` and `verify-docs` were once deployed by hand into `~/.claude/skills` and `~/.agents/skills`. The same mounts also held `handoff`, `park`, `resume-work`, `session-audit`, `session-closeout` and `implement`. Their useful behavior now belongs to existing operating-doctrine owners rather than new standalone skills (`verify-docs` as part of `research-before-guessing`). The bounded `REQUIRES` table in the helper lists every required owner for each continuity helper. Plugin delivery cannot reach those old folders, so `legacy-skills.py` retires recognized old copies during the normal five-minute catch-up:

- **Only known copies.** An exact whole-file SHA256 from the twenty audited historical deployment variants works even in a shallow or recloned checkout. For the original four helpers only, a `SKILL.md` minus the verified skill-deploy DEPLOYED COPY header naming `skills/<name>/SKILL.md` may instead equal a version in this checkout's first-parent history. The six continuity helpers require an exact audited fingerprint; other platform variants remain unrecognized until audited. Names and headers alone never establish ownership. Unknown bytes and symlinks are left alone and reported as `attention`, never fully retired.
- **Replacement first.** The old copy stays on until the operating-doctrine plugin is installed and enabled on that surface and every required owner's skill folder holds the bytes committed at HEAD. A missing, disabled, skipped or different replacement is reported as waiting and checked again on the next full run.
- **Claude Code.** Reads existing `skillOverrides` choices and preserves them; an unreadable file fails visibly. Without an existing choice, it archives only that obsolete `SKILL.md` outside the native discovery roots. It never rewrites the shared settings file, so unrelated native settings writes cannot be lost. Other files in the old folder remain untouched. The moved inode and bytes are checked; a concurrent file replacement is restored without clobbering any newly created source, or both versions are preserved and the run reports failure/attention.
- **Codex.** Reads explicit per-path choices through native `config/read`, preserving both explicit enabled and disabled settings. A failed read is a visible failure, never permission to guess. For eligible default-on copies it uses `skills/config/write` with the exact old `SKILL.md` path and `enabled: false`, then reads the skill list back and checks every required owner remains enabled. Nothing runs when operating-doctrine is in `codex-skip.txt`.
- **Backups and safety.** Before a Claude archive or a Codex native setting write, the original file is copied to a private backup (folder mode 0700, file mode 0600) under `legacy-skill-backups/` and read back. Each Claude archive contains a private durable `restore.json` with the original path, SHA256, mode, backup and archive location, so a later no-work receipt cannot lose rollback information. Load that JSON and pass its object to `restore_archive(backup_record)` in the same helper to restore verified original bytes atomically only when the source path is absent. It retains the backup/archive/manifest and refuses to overwrite a newer file. No plugin cache or skill body is edited.
- **Failures.** Each run writes `claude-code-legacy-skills.json` or `codex-legacy-skills.json` with the state of every old name, and the delivery receipt carries the same summary as `legacy_skills`. `waiting`, `attention` and `failed` are distinct from all targeted copies retired. Delivery success does not imply retirement or runtime use. A failure fails the run, so the next slot retries it. A pending `waiting` retirement also bypasses the same-commit quiet path and retries at the next five-minute slot, even if replacement bytes arrive without a new source commit; a repeated run with nothing to do changes nothing.

Runtime use stays unverified until a new or reloaded session lists the skills.

## Install and test

Run `tools/plugin-sync/install.sh` from the checkout the jobs should keep current, on each Mac. The ChatGPT marketplace import uses ChatGPT's own native daily sync, and claude.ai syncs on its own, so neither depends on these jobs. Neither documents a way to read which version a workspace holds (checked 2026-10-13 for ChatGPT), so without a receipt in `~/.claude/plugin-sync/` the drift check reports that cloud delivery as unknown. Unknown is the expected answer when a platform exposes nothing, and nobody has to write receipts by hand. The copies in `~/.claude/plugins/synced` are supporting evidence only, and reading the source is never proof of installation. Installation and runtime use are separate states: runtime use stays unverified until a new or reloaded session loads the skill.

Logs are in `~/Library/Logs/plugin-sync/`. Tests: `python3 -m unittest discover -s tools/plugin-sync/tests`. `test_legacy_skills.py` runs both sync scripts against fake homes for the old-copy migration, including failure, retry and reconnect cases. `test_local_sync.py` runs both sync scripts and the installer against stub CLIs and local git remotes, so it needs no network and touches no real machine. Its tests name the stub CLIs through `CODEX_BIN` and `CLAUDE_BIN`, and point `PLUGIN_SYNC_SYSTEM_ROOT` at a fake root, so they never run the Mac's own `codex`, `claude` or `launchctl`.

## Shared discovery checks

Run `python3 tools/plugin-sync/chatgpt-import-check.py` and `npm run --prefix tools/skill-map validate-native` from the repository root. CI runs both. The first checks every skill, including YAML, folder names and collisions between plugins on clients with a single namespace. The second uses the native Claude CLI on each manifest. A clean manifest alone can miss invalid skill metadata.

After the existing checkout refresh, Claude Code sync also repairs Gemini links that point to the old nested company checkout. The repair checks the published commit and the skill files before replacing those links. It leaves other targets and missing or disabled skills alone. A failed repair appears in the existing sync log and Claude delivery continues. Check `gemini skills list --all` for the enabled names and resolved locations. Listing alone does not demonstrate automatic invocation.

## Offline Codex packaging review

`codex_runtime.py` reads one full Git commit ID. With no option it prints the package fingerprints, including whether the candidate runtime matches. Run from the repository root with an existing temporary directory in `$review`.

```sh
commit=$(git rev-parse HEAD)
python3 tools/plugin-sync/codex_runtime.py "$commit" --out "$review/pair"
python3 tools/plugin-sync/codex_runtime.py "$commit" --verify "$review/pair"
```

The two plugin archives, native catalog overlay and receipt are for review. Verify the entire set against the intended commit. A partial, mixed or extra artifact fails verification. The independent 1.0.2 version is an offline candidate. Generating these files publishes nothing.

The candidate changes exactly two Python import sites in the generated runtime. The save hook loads the formatter and the formatter loads the hook. Each suppresses bytecode writes only while loading the other, then restores the prior process setting even on failure. This change requires fresh native review. The hook declarations and source plugin remain intact. The verifier rejects additional files, including bytecode.

- The [native Codex package](https://developers.openai.com/codex/plugins/build) retains the operating-doctrine name, original hooks directory and complete browser-automation, ember-browser-routing, document-formatting-standard and deliverable-link trees. It keeps the paired skill reads, formatter and their tests together. The existing lifecycle service configuration remains an external prerequisite. There is no new executable indirection.
- Every other skill travels in operating-doctrine-guidance at the source release version. The two packages use separate compatibility manifests. The Claude manifest and source changelog stay in the original distribution. Changes to those documents or ordinary guidance leave the runtime bytes stable.
- Review the dependency set whenever a hook, declaration, script, mode or bound file changes. Update the independent version and reviewed digest together only after checking the full closure. A mismatch blocks output. The checksum is a build check. [Native hook review](https://developers.openai.com/codex/hooks) stays with Codex.

### Native Codex distribution

This branch contains source and offline tests only. It does not publish a catalog, change a release workflow, install a plugin or make a trust decision.

1. In an isolated candidate repository, `python3 tools/plugin-sync/codex_runtime.py --prepare-catalog` stages the first native catalog and both complete plugin trees from one Git index. It requires an existing commit and no previous projection. It only stages generated paths. Review the staged tree directly. A second `git add -A` would replace the staged output with worktree files.
2. After adoption, `python3 tools/plugin-sync/codex_runtime.py --stage-release` runs against the staged release inputs before the release commit. It checks the prior pair, peer manifests, ownership, versions and dependency closure. A missing initial catalog leaves the combined distribution untouched. A changed runtime or namespace needs a separate reviewed migration. No automated release invocation is enabled here.
3. The native `.agents/plugins/marketplace.json` points to `./codex-plugins/operating-doctrine` and `./codex-plugins/operating-doctrine-guidance`. [Local paths resolve from the marketplace root](https://developers.openai.com/plugins/build/plugins). Peer plugins keep their original paths. The original Claude catalog and plugin files remain the source for other clients.
4. Normal `codex-sync.sh` reads versions through the committed native catalog, checks the full projection against the same source commit and rechecks the marketplace after refresh. A previous guidance version must match a complete published pair in first-parent history, including every byte and mode. A shallow checkout without that proof stops. On a verified, enabled pair, the only allowed update to the pair is `codex plugin add operating-doctrine-guidance@expert-partners`.
5. The client must explicitly report both workspace copies disabled, both primary members enabled and a single enabled provider at the expected path for every qualified Skill and handler. The updater checks `skills/list` and `hooks/list` before and after delivery. It compares event, matcher, command, timeout, origin, native review state and the hashes returned by Codex. An empty workspace inventory, another active legacy copy or a changed hash stops delivery.
6. `codex-plugins/release.json` maps old qualified names to their single current owners. The browser and save Skill names stay stable. Other names move to `operating-doctrine-guidance:<skill>`. Generated guidance rewrites its own qualified references. Migrate external callers using the same mapping before adoption. The delivery receipt and drift report distinguish installed content from fresh-session use.

### Coordinated recovery

[Workspace marketplace sync](https://learn.chatgpt.com/docs/enterprise/plugin-management) can retain the previous version of an individual plugin after an import error. A successful local refresh cannot establish workspace state. Keep publication on hold until the workspace owner can coordinate both imports at one revision, confirm the effective enabled providers and restore the previous pair together if either member fails. The updater has no supported atomic operation for that change across both sources.

If a member is missing, stale, disabled or duplicated, retain the working copies. Use the recorded commit and the workspace sync report to reconcile the pair and the old provider through their native controls. Never add a second handler as a fallback or copy trust across versions. The next run must check both sources again. A changed runtime needs genuine native review. Fresh-session activation and an actual save with both full Skill reads remain separate acceptance steps.
