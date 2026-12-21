---
date: 2026-12-17
source: local tooling implementation
topic: apple-photos-intake
classification: public
---

# Apple Photos background intake

Read the entire existing Apple Photos catalog and retain new, edited and unavailable resources in private durable state. Transfer already-local resources through the official Aspect CLI. Never fetch cloud resources, request PhotoKit permission, use AppleScript or open Photos.

## Scope and current limits

The default is scan-only. Enumeration is not an import. Enable transfers only with current destination and included-capacity evidence, an explicit bounded byte allowance and a configured editable string provenance attribute with generation disabled. Capacity evidence expires, and each launch consumes its allowance before the upload command. This is an adapter budget, not a workspace reservation or a provider hard cap.

Original, Live Photo, RAW, edited and adjustment descriptors retain exact source, UUID, role and SHA-256 version identities. Unknown source inventory prevents asset completion but does not discard available resources. Plain-photo inventory supports original datastore subtype 1 and generated preview subtypes 0/4. Video inventory supports only asset kind 1, asset subtype 0, exactly one original descriptor and exactly one resource row of type 1, datastore subtype 1, with positive bytes matching the declared original size (or supplying a missing zero size). Any additional video row, companion descriptor, unknown kind or asset subtype 100 remains inventory-unverified. This narrow mapping does not establish live video arrival or complete inventory for videos with companions.

Native completion requires a matched private destination, original download hash and size, stable content manifest, and exact source/capture provenance readback. Metadata edits preserve original bytes. Ambiguous launches retain their staged bytes and recover by deterministic native name; they never blindly upload again. An absent asset after a failed native command is not sufficient proof to retry.

Genuine new iPhone photo/video arrival, edit propagation, real scheduled no-repeat and interruption acceptance remain separate from synthetic tests or historical-photo proof. No automatic cloud hydration is implemented.

Production/backfill scale is not validated. Original readbacks currently share the CLI's 120-second timeout, and exact-name recovery pages through the destination folder. Large originals or large folders can exceed the intended scan interval. Verify size-aware download behavior and supported exact-name lookup before activating those workloads.

## Private configuration

For scheduled authentication readiness only, set `verify_team_read` to `true` while keeping `transfer_enabled` false. The same scan job resolves the existing credential in its child environment and issues only `GET /teams/<configured-team-id>`. It checks the exact team and workspace and active status, then saves only a sanitized verification status and time. The default scan still skips credentials entirely. This optional read does not construct the transfer sink, stage media, upload, download, generate or write Aspect metadata.

Use absolute paths. Keep configuration, source identifiers, credentials and media outside Git.

```json
{
  "library": "/absolute/Photos.sqlite",
  "source": "stable-private-library-namespace",
  "transfer_enabled": false,
  "workspace_id": "existing-workspace-uuid",
  "team_id": "existing-team-uuid",
  "parent_id": "existing-root-directory-uuid",
  "aspect_binary": "/usr/local/bin/aspect",
  "op_binary": "/opt/homebrew/bin/op",
  "op_token_file": "/absolute/existing-service-account-token",
  "credential_reference": "op://ExistingVault/ExistingItem/ExistingField",
  "provenance_attribute_id": "existing-custom-string-attribute-uuid",
  "reserve_bytes": 5000000000,
  "run_seconds": 240
}
```

The existing 1Password token is read only into the `op` child environment. Only the resolved Aspect key reaches the consuming CLI environment or REST header supplied over stdin. Neither secret is stored in state or the LaunchAgent.

### Known receipts from another source

When an item may already be in Aspect from an earlier run on another machine or library, list that run's verified receipts in `known_native_receipts`. Each entry needs `sha256` (64 lowercase hex), `bytes`, `native_id`, `verified_manifest_id` and `name`. The runner refuses an invalid list before it reads credentials.

```json
"known_native_receipts": [
  {
    "sha256": "64-lowercase-hex-of-the-original-bytes",
    "bytes": 3945615,
    "native_id": "existing-aspect-asset-uuid",
    "verified_manifest_id": "manifest-id-from-the-earlier-receipt",
    "name": "apple-photos-<sha256>.jpeg"
  }
]
```

A local resource whose SHA-256 and size match exactly one receipt is not uploaded. The adapter first reads the asset (`GET /assets/<id>`) and its provenance metadata. It skips the upload only when the asset is in the configured workspace, team and folder, has the same name, size and manifest, and its provenance SHA-256 matches. It then writes this library's provenance (identity, SHA-256, source metadata) onto that asset and reads it back, exactly as after a normal upload, and records the asset locally so later capture-date edits update it. The saved receipt is marked `deduplicated_known_receipt`. Give a receipt to one feed only, because the provenance field holds one source. Edited bytes produce a different SHA-256 and upload normally. More than one matching receipt, a size mismatch, a changed or missing asset, or a failed check holds the item as pending, uploads nothing and does not advance its checkpoint.

### Scoped photo/video proof

For an explicitly authorized proof run, `proof_assets` can restrict an enabled transfer to one photo, one video, or one of each:

```json
"proof_assets": {
  "photo": {"uuid": "current-photo-uuid", "fingerprint": "current-photo-fingerprint"},
  "video": {"uuid": "current-video-uuid", "fingerprint": "current-video-fingerprint"}
}
```

A photo-only stage lets a verified photo proceed while video inventory is still unverified. It is a partial receipt, not completion: each user's photo and video arrival and the same-resource next cycle remain required. Each selection must occur exactly once in the current scan with the expected media type and unchanged fingerprint. The full resource inventory must be verified, each canonical resource key must match its source/UUID/role, and every selected resource must be a readable, nonempty local file with any declared size matching. The runner checks this before credentials or staging. Invalid or missing selections fail closed; retained-but-not-current assets cannot stand in for a scheduled arrival. Other pending or newly discovered assets remain in the catalog but are not processed. Without `proof_assets`, the ordinary bounded queue behavior is unchanged. A video selection may add `"scope": "original_resource"`. It is accepted only when the reader verified that video's public original: pinned osxphotos reports no adjustments, Live Photo, RAW, original adjustments, shared album, Shared with You, reference or burst; the asset is kind 1, subtype 0; exactly one row has datastore subtype 1 and it is type 1, with bytes matching the declared size. Only that original resource is transferred. Every other private row is recorded in `unclassified_resources`, the asset keeps `inventory_verified` false and stays `awaiting_inventory`, so the receipt never completes the asset or counts as full video acceptance. Without that scope, such a video still fails closed. The selector neither enables transfers nor validates unknown companions; videos with unverified companions and zero-byte subtype-100 resources remain pending.

## Run and install

Use Python 3.12 with osxphotos 0.78.3 installed. The supplied interpreter must already have authorized headless access to the library. Installation does not grant access.

```sh
python3 run.py --initialize /absolute/private-config.json
python3 run.py
python3 install.py --python /absolute/python3 --activate
```

Runtime defaults to `$HOME/Library/Application Support/ExpertPartners/AspectApplePhotos`. Directories use 0700, files 0600, and checkpoints use atomic replacement plus fsync under a nonoverlapping lock. Initialization refuses existing or missing-after-initialization state instead of resetting it. Preserve existing state and receipts during upgrades.

The installer creates an immutable checksum-named release and `com.expertpartners.aspect-apple-photos`, every 300 seconds, with low-priority background I/O. It refuses an existing LaunchAgent rather than replacing another deployment. To stop a job this installer created, use `launchctl bootout gui/$(id -u) "$HOME/Library/LaunchAgents/com.expertpartners.aspect-apple-photos.plist"`. Keep the runtime and recovery receipts.

## Checks

From the repository root

```sh
python3 -m unittest discover -s tools/aspect-apple-photos -p 'test_*.py'
tools/validate-job.sh
```

Synthetic tests exercise descriptors, durable private state, byte versions, metadata changes, ambiguous launch recovery, capacity refusal, the actual runner and installer. They are not native or new-capture acceptance.
