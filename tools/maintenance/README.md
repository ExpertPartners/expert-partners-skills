# maintenance

Keeps AI copies from piling up on Allison's Macs.

The rule: AI scratch work, temporary clones, worktrees and local media copies go only in `~/HQ-AI-Workspace-M4/Scratch/<date>-<task>`. Heavy media lives on the M2 or in Drive. Reuse the one canonical clone in `~/HQ-AI-Workspace-M4/Projects` instead of cloning again. A session removes what it created when it ends; the janitor catches anything left behind.

- `m4-scratch-janitor.py` runs every 6 hours at background priority from launchd. In Scratch it removes rebuildable caches idle for 2 days and whole entries idle for 7 days (3 days when less than 15 GiB is free), but only when every git repository inside is clean, has no stash and has every commit on a remote. It also removes leftover linked worktrees in Projects and `~/.codex/worktrees` under the same test. Anything open by a running process is skipped. Entries that were in Scratch before the janitor was installed only lose safe repositories and caches, never other files. Every removal and every item kept for a person is logged in `~/Library/Logs/m4-scratch-janitor/`.
- After Scratch, the same run closes any browser an AI opened on the M4, because AI browser work belongs on the M2. A browser qualifies when a `droid`, `claude` or `codex` process is among its ancestors, when it is a Playwright or Chrome for Testing build, or when it carries an automation flag (`--enable-automation`, `--remote-debugging-pipe`, `--headless`, `-marionette`). Only the root browser process gets SIGTERM, then SIGKILL after five seconds. Each close is logged with time, PID, browser, reason and the opening session ID when the agent's environment shows it. `--browsers-only` runs just this check, with `--dry-run` to preview.
- Boundary: Allison's own Chrome and Safari are never closed. They start from launchd with the standard app and no automation flag, so none of the tests above match them. The check never reads or logs browser arguments beyond these flags, never touches profiles or logins, and never closes anything on the M2.
- `--sweep PATH ...` applies the same safe-repository and cache rules to any folder, for a one-time cleanup. Use `--dry-run` first to see what would go.
- `install-m4-copy-prevention.py` loads the launchd job and adds `tools/hooks/ai-copy-guard.py` to the Factory and Codex PreToolUse hooks. Claude Code runs the guard through `tools/hooks/pre-tool-use-enforcement.sh`. Everything runs from the synced marketplace clone, so there is no hand copy to drift.
- The existing `m4-storage-watch` launchd job records disk, memory pressure, swap, and CPU load every 15 minutes. Below the disk warning, idle maintenance takes the shared heavy-job lock and checks for active Docker clients. Under host pressure it also checks the running Colima builder even when the guest has ample space. Only unshared, reclaimable regular layers qualify. For records last used at least three days ago (relative ages or offset timestamps), it pins exact IDs before cleanup, including disposable shell build outputs. This lets BuildKit release parent layers whose timestamps change when their children expire. Other immutable layers retain the 24-hour eviction filter. Each batch contains at most 128 IDs. Source snapshots, cache mounts and other mutable records are excluded. It keeps the BuildKit reserve and checks for active clients and containers before maintenance. It returns discarded guest blocks to APFS when Colima is already running and has no running containers. It uses uv’s offline, locked cache prune for both the user cache and Claude’s uv-runtime cache, with separate retry timers. Only existing, user-owned cache directories with the standard cache signature qualify. Claude on this Mac uses Homebrew uv 0.11.8. If that version or the verified cache layout changes, Claude cache maintenance skips until compatibility is verified. Below the host admission floor, --ci releases downloaded wheels. Each successful operation has its own six-hour cooldown. Busy resources defer to the next scheduled check. Failed prune and trim commands retry after 15, 30 and then 60 minutes. Colima and Docker use a subprocess search path that includes Homebrew under launchd. The saved reading reflects free space after maintenance. Time Machine retention stays under macOS control.

## Heavy jobs on Allison's Mac

Run local image builds, front-end builds, and other resource-intensive commands through the same host admission command. Pass `--colima` for any script that builds through Colima, including a script that launches more than one Docker command. Start one release or verification build per Mac at a time. Check both the host and Docker guest before relying on a trim or deciding that the builder can proceed.

```bash
watch="$HOME/HQ-AI-Workspace-M4/Workbench/scripts/m4-storage-watch.py"
/usr/bin/python3 "$watch" --status --colima
/usr/bin/python3 "$watch" --colima --run-heavy /path/to/build-script
```

The watcher defers a new heavy job with exit status 75 when another job owns the M4, the disk is low, memory pressure rises, or CPU load is already high. Background and production owners use their existing job queue to retry after capacity recovers. The wrapper lowers host scheduling priority, gives each job its own temporary directory, and reaps processes in that job's process group before releasing the lock. Workers still close any other resources they open and persist receipts before releasing the assignment. Completed Docker experiments remove only their explicitly named temporary images and containers. The wrapper can expire unused BuildKit cache older than one day and return discarded guest blocks to the host. Production and rollback images, repository state, user processes, browser sessions, and credentials stay out of cleanup.

The Factory, Codex, and Claude Code shell hooks catch direct build commands when their host settings load. Enclosing scripts and other launchers use the same wrapper at the job entry point. Existing jobs can finish on their original route.

### FR-15 temporary work on both Macs

Use the installed M4 watcher with `--run-heavy COMMAND` for heavy work. For lightweight foreground temporary tasks on Ember, use `/usr/bin/python3 ~/.claude/plugins/marketplaces/expert-partners/tools/maintenance/m4-storage-watch.py --run-m2-temp COMMAND`. The same cleanup routine assigns a private directory under that Mac’s existing Scratch folder and terminates only that command’s process group at normal exit or handled interruption. Keep outputs outside the private directory. Detached services, forced kills and unrelated jobs are outside this guarantee. Existing browser and media procedures retain their own lifecycle.

On either Mac use that watcher’s `--compare-copies FIRST SECOND` to verify two candidate files byte for byte. It returns 0 for identical independent copies, 1 for different contents and 2 for uncertain or unsafe inputs. It rejects links, changes during comparison and the same file twice. Comparison never deletes anything. Retain originals, active and unsaved work, and recovery copies.

Removal is permanent because the Trash is on the same disk and would free nothing. Only verified pushed clones and rebuildable caches qualify.

## Commands

```bash
bash tools/maintenance/tests/test-m4-scratch-janitor.sh
bash tools/hooks/tests/test-ai-copy-guard.sh
python3 tools/maintenance/m4-scratch-janitor.py --dry-run
python3 tools/maintenance/install-m4-copy-prevention.py
```
