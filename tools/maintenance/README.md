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
/usr/bin/python3 "$watch" --colima --projected-write-gib 8 --run-heavy /path/to/build-script
```

The watcher defers a new heavy job with exit status 75 when another job owns the M4, the disk is low, memory pressure rises, or CPU load is already high. New heavy jobs also require a finite, nonnegative conservative upper bound for **all host writes**, including caches, outputs and sparse guest-disk growth. The example's 8 GiB is illustrative, not a measured budget for an arbitrary script. Missing or invalid budgets fail closed with usage status 2, not a retryable capacity deferral; place `--projected-write-gib GIB` before `--run-heavy COMMAND`. Ordinary status, scheduled observation and nonheavy work do not require one. After the projected writes, at least the warning reserve (35 GiB by default, never below the unchanged 24 GiB heavy floor) must remain. Exact available bytes prevent rounded readings from admitting a job one byte below reserve. The projection is an admission contract, not an OS filesystem quota; a caller without a defensible upper bound must not supply a guessed budget. Existing active jobs are not changed or killed by this new admission check.

Background and production owners use their existing job queue to retry after capacity recovers. The wrapper lowers host scheduling priority, assigns a private managed folder and reaps only that command's process group before releasing the lock. It preserves the job's `work` directory and unique/unregistered output, including failed or interrupted work. Workers still close other resources they open and persist their outputs before releasing the assignment. Completed Docker experiments remove only explicitly named temporary images and containers. The existing wrapper can expire unused BuildKit cache older than one day and return discarded guest blocks to the host. Production and rollback images, repository state, user processes, browser sessions, and credentials stay out of cleanup.

### Confirmed disposable managed-job artifacts

Only newly managed M4 jobs receive `M4_MANAGED_JOB_ID`, `M4_DISPOSABLE_DIR`, `M4_PRESERVED_WORK_DIR` and `M4_COMPLETION_RECEIPT`. `TMPDIR`, `TMP` and `TEMP` point to `M4_DISPOSABLE_DIR`, so default temporary build output participates in the same receipt-gated cleanup. Put recoverable unique work in the separate `M4_PRESERVED_WORK_DIR`, which is never removed here. Failed, interrupted or unverified jobs retain even their temporary artifacts. Successful jobs without a valid durable completion receipt also retain them; commands must implement the completion contract below to enable cleanup. No sweep of existing jobs or other Scratch entries occurs. Filesystem failures in final receipt bookkeeping are reported to stderr without masking the child exit status; absent durable cleanup evidence prevents deletion.

After saving durable local output outside Scratch in the existing workspace's Projects, Workbench or Backups, the command can write the following JSON to `M4_COMPLETION_RECEIPT`:

```json
{
  "version": 1,
  "job_id": "<M4_MANAGED_JOB_ID>",
  "status": "complete",
  "durable_outputs": [
    {
      "path": "/absolute/stable/output",
      "identity": ["st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns"]
    }
  ]
}
```

Replace the identity placeholders with numeric `stat` values. At successful foreground exit, after its process group is reaped, the wrapper checks output identity, ownership, local non-symlink/non-dataless paths and stable file metadata, then fsyncs the output and an atomic completion receipt under `m4-storage-watch/managed-jobs`. Only then may it remove that job's explicit disposable directory. Failed/missing/stale/mismatched completion, linked or special files, incomplete bounded metadata, unknown/active open handles, changed files or failed durable receipt writing retain the artifacts. The regular job work, durable output and peer jobs are not removed. A remote delivery without locally verifiable durable output does not silently qualify.

### Growth across normal watcher cycles

The existing scheduled cycle, including cycles whose load gate defers maintenance, retains its current and previous bounded allocation observations and their category net deltas in its existing state. It does not overwrite the only baseline. Selected stores cover Colima, Factory sessions/logs, the existing B-roll gallery, Codex native sessions and root SQLite files, Claude Code projects and newly managed Scratch jobs. Legacy Scratch, dependency trees, other caches, personal app stores and denied areas are not continuous coverage. Each category names its selection and producer provenance, timestamps, exact before/after host readings, completeness and denied/changed/dataless/mount/cap flags. Store provenance identifies where blocks are observed, not the process that wrote them.

The walk has a shared 30,000-entry/two-second bound, deduplicates device/inode pairs across roots and counts regular-file allocated blocks, not sparse logical capacity. It skips symlinks and never traverses dataless directories or other mounts. Incomplete or incompatible endpoints produce an unknown delta, not a false zero or lower-bound growth claim. No filenames or file contents are retained by this observation. APFS clones can share extents, so allocated blocks are not exclusive APFS space and the walk is not an atomic filesystem snapshot. This is part of the existing schedule, not a new collector.

The Factory, Codex, and Claude Code shell hooks catch direct build commands when their host settings load. Enclosing scripts and other launchers use the same wrapper at the job entry point. Existing jobs can finish on their original route.

### FR-15 temporary work on both Macs

Use the installed M4 watcher with `--projected-write-gib GIB --run-heavy COMMAND` for heavy work. The managed-completion protocol above applies only to newly managed M4 jobs. For lightweight foreground temporary tasks on Ember, use `/usr/bin/python3 ~/.claude/plugins/marketplaces/expert-partners/tools/maintenance/m4-storage-watch.py --run-m2-temp COMMAND`. Its existing private-temporary-directory cleanup and owned process-group behavior are unchanged. Keep outputs outside that M2 temporary directory. Detached services, forced kills and unrelated jobs are outside this guarantee. Existing browser and media procedures retain their own lifecycle.

On either Mac use that watcher’s `--compare-copies FIRST SECOND` to verify two candidate files byte for byte. It returns 0 for identical independent copies, 1 for different contents and 2 for uncertain or unsafe inputs. It rejects links, changes during comparison and the same file twice. Comparison never deletes anything. Retain originals, active and unsaved work, and recovery copies.

Removal is permanent because the Trash is on the same disk and would free nothing. Only verified pushed clones and rebuildable caches qualify.

## Commands

```bash
bash tools/maintenance/tests/test-m4-scratch-janitor.sh
bash tools/hooks/tests/test-ai-copy-guard.sh
python3 -m unittest tools.maintenance.tests.test_m4_idle_cache tools.maintenance.tests.test_m4_managed_prevention
python3 tools/maintenance/m4-scratch-janitor.py --dry-run
python3 tools/maintenance/install-m4-copy-prevention.py
```
