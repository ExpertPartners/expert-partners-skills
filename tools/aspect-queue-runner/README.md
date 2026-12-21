# Aspect queue runner

Source snapshot for an existing macOS Frame.io preservation queue, not a deployment.
[PINS.json](PINS.json) records SHA-256 values for the three **original** scripts
at handoff. The files here differ: installation and ledger constants moved to private
configuration, entry points share settings and locate the adjacent runner, and the
Python was formatted and linted. No live configuration, worker, media, receipts,
credentials or ledger ship here. Publication does not establish runtime acceptance.

**Recovery correction:** If a mapping was written before the ledger commit,
the original `import_` stored a `Path` from `glob`, which failed JSON serialization
in an isolated fixture. This snapshot stores `str(hits[0])`, matching the normal
path without changing the mapping, digest or state transition. The regression
test uses a temporary ledger and blocks external calls. From the repository root:
`python3 -I -B tools/aspect-queue-runner/tests/test_recovery.py -v`.
This is not evidence of a live failure or independent acceptance.

**Team boundaries:** Fresh plans record each file's team, rule and receipt or
folder basis. Conflicting single-team parent and project precedents park the
source. An ambiguous parent requires an explicit folder rule. Each folder uses
primary then secondary team order and one numbering sequence across teams.
Name and size duplicates are checked within each folder and team. Repeated
source IDs retain only the first occurrence. Imports reject inconsistent or
missing team tags in new cohorts before contacting a provider. Legacy ledgers
without per-file teams resume unchanged; fresh-plan tests do not validate them.
The isolated test is `python3 -I -B tools/aspect-queue-runner/tests/test_team_boundary.py -v`.

## December 19 follow-up (queue exceptions)

Each item has a synthetic test that blocks every provider, worker and volume call.
Run all of them from the repository root with
`python3 -B -m unittest discover -s tools/aspect-queue-runner/tests -v`.
Optional private configuration keys are listed with each item. Without them the
runner behaves as before.

- **Queue-tail reservation (e).** `reservations` is an absolute path to a JSON list
  (or `{"reserved": [...]}`) of source IDs that the owner's disjoint lane holds.
  Before each pin, reserved sources leave pending cohorts and are recorded under
  `external` as `reserved`. Cohorts that have started staging are not changed. The
  runner only reads that lane's files, and the ledger keeps one writer. It reads them
  again after any volume wait. If one is unreadable or half-written, the runner
  waits and pins nothing.
- **Exact external reconciliation (f).** `external_mappings` lists absolute glob
  patterns for that lane's `exact-mapping.json` files. A row merges as
  `imported_external` only when its path is `<root>/<source>/<name>`, its bytes
  equal the planned bytes, it has a 64-character SHA-256, a native ID and the
  planned team. Nothing is re-uploaded. Any differing or conflicting row parks only
  that source. Legacy files without a team are compared with their cohort's
  team. A published receipt is added to the union totals once, only when the
  lane's mapping names the same source, native ID and bytes, and only when adding
  it makes the totals match exactly.
- **Five-team routing (c).** `teams` adds `{key, id, name}` entries and `routes`
  maps a folder `prefix` to a team `key`. Prefixes match whole path components,
  and the longest one wins. A route that
  disagrees with a single receipt precedent parks the source. Team IDs exist only
  in the private configuration, and uploads keep `--keep-both`.
- **Cold resume after writer exit.** `cold_resume.py` validates a retained
  `.partial` against its sidecar (`resume_sidecar_suffix`, default
  `.validator.json`, holding `source_id`, `volume_uuid`, a strong `etag`,
  `total_bytes`, `retained_bytes`, `writer_pid` and `partial`). It checks the same
  source UUID and device, the exact retained length (and optionally inode and
  `retained_sha256`), and that no process holds the recorded writer PID. That PID
  is never adopted or replaced. It validates by default. `--probe` requires HTTP
  206 with the exact `Content-Range` and ETag. `--resume` appends only after the
  retained bytes under one exclusive owner lock. It never restarts from zero,
  truncates or deletes. When an interrupted stage has a retained partial, the
  runner now records this read-only validation result in the cohort's park
  evidence.
- **Per-file isolation (a).** A file without a verified stage row, a staged file
  that fails its checks, or a file whose native readback is unresolved parks
  alone, and its siblings continue. An incoherent stage terminal or an
  interrupted upload still parks the whole cohort.
- **Import-only re-pin (b).** A pinned source with a verified stage row from a
  cohort whose import never started, and whose staged file still has the exact
  bytes, moves to a `<cohort>-io` cohort that goes straight to import. It is not
  refused by the same-source guard. `repin` lists parked source IDs to return
  once to a pending cohort. Mapped sources are never re-pinned.
- **Exact-copy skip (g).** Before a fresh upload, a staged file whose staging
  `local_sha256` and bytes equal a confirmed native mapping in the same team is
  recorded as `skipped_exact_copy`, with the first source and native ID and
  `credit: false`. Legacy worker files are not hashed again. Retained paths must
  first match the staging hash as described below. The pinned worker has no provider
  hash (`provider_sha256=false`), so there is no provider pre-check. Interrupted
  uploads never skip.
- **Restart after reboot (d).** `autostart.py` prints a LaunchAgent that runs the
  same `launch.py` at login. It only prints. The incumbent installs it at the
  queue-drain boundary. The ledger lock and launch.py's live-PID check keep a
  single writer.
## Boundaries

### Retained folder sources

Optional `source_locators` names an absolute metadata CSV and `source_root` the
exact authorized originals tree inside `volume`. The CSV uses the existing
metadata fields `source_id,name,bytes,source_project_id,source_parent_id,local_path`.
Extra planning columns are ignored, never treated as upload authorization.

The crosswalk binds by the source ID and exact name, bytes, project and parent.
It preserves that ID in every file and mapping. Duplicate IDs or paths, changed
active locators, traversal, outside-root paths and symlink components refuse.
It does not search by name, flatten folders, rename media or create UUID folders.
Imported and published history stays unchanged. Staging cohorts keep their pinned
legacy paths and existing worker lifecycle; enabling the crosswalk does not
convert an in-progress download. Importing cohorts and staged cohorts with an
upload result keep their already-uploaded paths for readback. Pending, reserved
and staged-without-result records bind to the explicit path; re-pinned sources
are bound again before pinning.

This mode uses the retained path for import-only selection, import, exact external
mapping and read-only partial validation. A retained external mapping must name
its explicit path and still match the verified-stage SHA-256, bytes and team.
Existing SHA, decode and source-confirmation requirements are not replaced by the
metadata CSV. Retained files are hashed again before import-only selection and
import, and must match the verified-stage SHA-256 with stable file stats. Matching
bytes bind the existing decode evidence to that retained copy. A source without
a locator or verified-stage evidence parks.
Retained-source mode never launches the download worker or overwrites originals.
Legacy installations without these options keep their existing worker paths.

### Invoking user and the unresolved operation boundary

`user_context.py --uid USER_ID --home ABSOLUTE_HOME --aspect ABSOLUTE_USER_LOCAL_CLI`
is a standalone, read-only diagnostic. It does not import `queue_settings`, open
`ASPECT_QUEUE_CONFIG`, read a private packet, run Aspect, touch the ledger or launch
a runner. It checks the real/effective UID, account home, HOME and the user's own
`.aspect/bin/aspect` path, ownership and access. Every JSON result explicitly says
`operation_ready: false` and `scope: "user_context_only"`, including exit zero.

Optional private `runtime_user: {"uid": USER_ID, "home": "ABSOLUTE_HOME"}` applies
the same fail-closed check when settings load, before state directories or child
processes are created. It does not switch users or make unreadable configuration
readable. It is not a migration or activation instruction.

Supported per-user queue operation remains unresolved when the ledger and private
configuration belong to one user but the native executor is another. `launch.py`
executes as its invoking UID, and `listing()` and `import_()` call Aspect in that
same process context. Changing a CLI path or passing a context check does not
change credentials, transfer ledger custody or make those calls a supported
cross-user operation. The existing queue owner and native executor must resolve
that execution-and-receipt boundary without copying private configuration,
widening permissions, impersonation, another ledger writer or a new adapter or
service. This source increment supplies no such handoff, deployment or operation
acceptance. Its diagnostic success must not be used as full-contract readiness.

`runner.py` holds a single ledger lock, screens remaining video, checks the mounted
volume and worker pin, and parks ambiguous or previously mapped sources. It stages
one cohort at a time, checks verification flags, imports with keep-both, compares
native IDs and publishes receipt archives. The plan targets 12 files and 40 GB per
cohort. `launch.py` detaches it. `watch.py` takes an additional published cohort
count and a timeout in seconds. **Do not run these scripts for inspection.**
The runner can transfer data and write records. It depends on the original private
environment, including the external pinned worker, its Python environment with
HTTPX, authenticated Aspect and Droid CLIs and macOS disk utilities. Assertions
are required, never use optimized Python.

## Private configuration contract

`ASPECT_QUEUE_CONFIG` points to a trusted, absolute JSON file outside the checkout.
Keep it private and stable. Use the original values and verify them against the
installation, including all holds and prior mappings. Shape checks cannot verify
their identity or completeness. Never substitute empty data or a fresh scratch
directory for an existing queue.

- Absolute paths: `scratch` (parent of `aspect-queue-runner` state and historical
  mapping directories), `python` (venv executable), `aspect`, `droid`, `worker`,
  `worker_volume` (literal original mount in worker source), `volume` (actual mount),
  `spaces_root`, `census_log`, `screen` (screened census JSON).
- `worker_label` is the original worker description to substitute; `volume_uuid`
  identifies the mount. `base` and `root` are successive relative directories
  below it. `census_marker` is the exact log substring identifying the census.
- `space`, `task`, `record` identify the space, task directory and record filename.
  The mirror is under `spaces_root/<space>/docs/tasks/<task>`. `scope_prefix`,
  `mapping_prefix` and `receipt_prefix` include their original trailing separators.
  Mapping creation, discovery and recovery must use the same prefix.
- `primary_team`, `secondary_team`, `primary_name`, `secondary_name` pair private
  destination IDs with labels. `held` maps all held source IDs to reasons (at least
  the four original entries). `held_folder` is a substring with `held_reason`.
  `priority` lists exact folder names in order. `course_prefix`, `course_basis`
  and `event_prefix` preserve routing and ordering after parent precedence.
- Initialization only: `baseline`, `checkpoint` and `totals` each have positive
  integer `count` and `bytes`; `checkpoint` also has `brief_version`. These are
  respectively the published receipt union, filed checkpoint and technical total.
  `published` and `imported` are the two required prior cohorts, not new uploads.
  Both need `cohort`, `folder`, `bytes`, absolute `mapping` and `stage_log` paths
  and a `receipt` filename. `published` also needs `doc_id` and string `version`;
  `imported` also needs absolute `scope` and `import_log` paths. Existing ledgers
  resume directly, without rebuilding the plan or applying changed holds.
