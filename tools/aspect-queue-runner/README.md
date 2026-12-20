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

**Frame.io-exact layout:** With the optional `frameio_layout` configuration,
each verified original from a configured project also appears at
`<layout root>/<project name>/<Frame.io folder path>/<displayed name>`, so
files, file names and folders match Frame.io. Each entry is a hard link to the
verified staged file. Nothing is copied, re-encoded or renamed, and the staging
tree, mappings and receipts are unchanged. The displayed name is the Frame.io
asset name exactly, with no Unicode normalization, trimming or added extension.
Some Frame.io assets show no extension, while their original download name has
one. For those, the layout drops that one trailing extension and records it,
with the original basename, in the ledger's `layout` tracking record. Source IDs
appear only in that record, never in a path. The step refuses, and records the
reason without parking the cohort or blocking an import, when a name cannot be
one file or folder name, when the staged name differs in any other way, when a
different file already holds the exact name (for example, two Frame.io assets
with the same name in one folder), or when a symbolic link is involved. It never
overwrites. A volume that cannot make hard links is also a refusal. The step
runs only when the existing volume check passes (mount, device and volume UUID).
A missing staged directory, or a volume or permission error, is retried on the
next pass. Publish-blocked cohorts are laid out too. Project names are checked
when the configuration loads. The step runs on every loop and
is idempotent, so verified originals of earlier cohorts are also laid out. A path
that already holds the same file counts as already linked. Laid-out names count
toward the existing same-basename guard, because that guard scans the whole base.
The isolated test is `python3 -I -B tools/aspect-queue-runner/tests/test_frameio_layout.py -v`.

## Boundaries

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
- Optional `frameio_layout`: `root` is a relative directory below `base`.
  It must not contain `root`'s staging tree or sit inside it. `projects` maps
  each private Frame.io project ID to its displayed project name, for example the
  AGI and EP Shared projects. Census folder paths are taken as written below the
  project.
- Initialization only: `baseline`, `checkpoint` and `totals` each have positive
  integer `count` and `bytes`; `checkpoint` also has `brief_version`. These are
  respectively the published receipt union, filed checkpoint and technical total.
  `published` and `imported` are the two required prior cohorts, not new uploads.
  Both need `cohort`, `folder`, `bytes`, absolute `mapping` and `stage_log` paths
  and a `receipt` filename. `published` also needs `doc_id` and string `version`;
  `imported` also needs absolute `scope` and `import_log` paths. Existing ledgers
  resume directly, without rebuilding the plan or applying changed holds.
