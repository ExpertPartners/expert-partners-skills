"""Official Aspect CLI and REST transport with private, durable receipts."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from uuid import UUID

from apple_photos_adapter import canonical, metadata_hash, SubmissionRefused
from apple_photos_state import private_directory


def clean_environment():
    return {k: v for k, v in os.environ.items() if not k.startswith(("OP_", "ASPECT_"))}


def credential(config):
    env = clean_environment()
    token = Path(config["op_token_file"]).read_text().strip()
    env["OP_SERVICE_ACCOUNT_TOKEN"] = token
    result = subprocess.run(
        [config["op_binary"], "read", config["credential_reference"]],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if result.returncode or not result.stdout.strip():
        raise RuntimeError("Existing runtime credential could not be resolved")
    return result.stdout.strip()


class Transport:
    def __init__(self, config, key):
        self.config = config
        self.key = key

    def cli(self, args):
        env = clean_environment()
        env["ASPECT_API_KEY"] = self.key
        result = subprocess.run(
            [self.config["aspect_binary"], *args, "--json"],
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        # Some terminal transfer outcomes use exit 1 with a valid JSON report.
        try:
            return json.loads(result.stdout)
        except ValueError:
            raise RuntimeError("Native command returned no structured receipt") from None

    def api(self, method, endpoint, body=None):
        if not endpoint.startswith("/") or "\n" in self.key or "\r" in self.key:
            raise ValueError("Invalid API request")
        header = self.key.replace("\\", "\\\\").replace('"', '\\"')
        lines = [
            f'header = "Authorization: Bearer {header}"',
            'header = "Content-Type: application/json"',
        ]
        if body is not None:
            payload = canonical(body).replace("\\", "\\\\").replace('"', '\\"')
            lines.append(f'data = "{payload}"')
        result = subprocess.run(
            [
                "/usr/bin/curl",
                "--silent",
                "--show-error",
                "--fail-with-body",
                "--max-time",
                "30",
                "--config",
                "-",
                "--request",
                method,
                "https://api.aspect.inc" + endpoint,
            ],
            input="\n".join(lines) + "\n",
            env=clean_environment(),
            capture_output=True,
            text=True,
            timeout=40,
        )
        if result.returncode:
            raise RuntimeError("Aspect API request failed; no raw private response logged")
        return json.loads(result.stdout)


def identity_key(intent):
    return hashlib.sha256(canonical(intent["identity"]).encode()).hexdigest()


class NativeSink:
    def __init__(self, config, state, checkpoint, directory, transport, now=time.time):
        self.config = config
        self.state = state
        self.checkpoint = checkpoint
        self.transport = transport
        self.directory = directory
        self.now = now
        for field in ("workspace_id", "team_id", "parent_id"):
            UUID(config[field])
        self.destination = f"aspect://{config['workspace_id']}/{config['team_id']}"
        if config.get("remote_path"):
            self.destination += "/" + config["remote_path"].strip("/")
        self.uploads = directory / "uploads"
        private_directory(self.uploads)

    def _permit(self, size):
        capacity = self.state.get("capacity", {})
        if (
            not capacity.get("no_extra_spend_verified")
            or not capacity.get("evidence")
            or self.now() >= capacity.get("expires_at", 0)
        ):
            raise SubmissionRefused("Current no-extra-spend capacity evidence is required")
        if size <= 0 or size > capacity.get("remaining_adapter_bytes", 0):
            raise SubmissionRefused("Bounded adapter capacity exhausted")

    def submit(self, path, intent):
        key = identity_key(intent)
        existing = self.state["native"].get(key)
        if existing and existing["status"] != "failed":
            return self.recover(intent)
        self._permit(intent["bytes"])
        name = "apple-photos-" + key + path.suffix
        try:
            found = self._find(name)
        except Exception:
            raise SubmissionRefused("Native lookup failed before upload launch") from None
        if found:
            raise RuntimeError("Existing native name has no durable receipt; no upload")
        owned = self.uploads / name
        if owned.exists() or owned.is_symlink():
            raise RuntimeError("Unexpected upload staging file requires recovery")
        os.link(path, owned)
        record = {
            "status": "launching",
            "name": name,
            "intent": dict(intent),
            "upload_path": str(owned),
        }
        self.state["native"][key] = record
        self.state["capacity"]["remaining_adapter_bytes"] -= intent["bytes"]
        self.checkpoint()
        result = self.transport.cli(["upload", str(owned), self.destination, "--detach"])
        if not isinstance(result, dict) or not result.get("id"):
            return {"state": "unknown"}
        record.update(status="in_flight", transfer_id=result["id"])
        self.checkpoint()
        return self.recover(intent)

    def _find(self, name):
        offset = 0
        matches = []
        while True:
            page = self.transport.api(
                "POST",
                "/assets/list",
                {
                    "parent_id": self.config["parent_id"],
                    "limit": 100,
                    "offset": offset,
                },
            )
            if not isinstance(page, list):
                raise RuntimeError("Unexpected asset listing")
            matches.extend(a for a in page if a.get("name") == name)
            if len(page) < 100:
                break
            offset += 100
        if len(matches) > 1:
            raise RuntimeError("Ambiguous native identity")
        return matches[0] if matches else None

    def _owned_asset(self, asset, record):
        return (
            asset.get("workspace_id") == self.config["workspace_id"]
            and asset.get("team_id") == self.config["team_id"]
            and asset.get("parent_id") == self.config["parent_id"]
            and asset.get("name") == record["name"]
            and asset.get("size_bytes") == record["intent"]["bytes"]
            and asset.get("is_uploaded") is True
            and bool(asset.get("manifest_id"))
        )

    def _read_bytes(self, record, asset):
        size = record["intent"]["bytes"]
        reserve = self.config["reserve_bytes"]
        if shutil.disk_usage(self.directory).free < size + reserve:
            raise RuntimeError("Original readback requires local headroom")
        with tempfile.TemporaryDirectory(prefix="readback-", dir=self.directory) as tmp:
            self.transport.cli(
                [
                    "download",
                    self.destination + "/" + record["name"],
                    tmp,
                    "--variant",
                    "original",
                ]
            )
            files = list(Path(tmp).iterdir())
            if len(files) != 1 or not files[0].is_file() or files[0].is_symlink():
                raise RuntimeError("Exact original readback missing")
            with files[0].open("rb") as handle:
                digest = hashlib.file_digest(handle, "sha256").hexdigest()
            if files[0].stat().st_size != size or digest != record["intent"]["sha256"]:
                raise RuntimeError("Original native bytes did not match")
        latest = self.transport.api("GET", "/assets/" + asset["id"])
        if latest.get("manifest_id") != asset["manifest_id"] or not self._owned_asset(
            latest, record
        ):
            raise RuntimeError("Native version changed during readback")
        record["verified_manifest_id"] = asset["manifest_id"]
        record["native_id"] = asset["id"]
        self.checkpoint()

    def adopt_known(self, receipt, intent):
        """Adopt an unchanged prior import of these bytes, then record this source on it."""
        if receipt["sha256"] != intent["sha256"] or receipt["bytes"] != intent["bytes"]:
            return {"state": "unverified"}
        native_id = self._unchanged_known(receipt)
        if not native_id:
            return {"state": "unverified"}
        key = identity_key(intent)
        record = self.state["native"].get(key)
        if record and record.get("native_id") != native_id:
            return {"state": "unverified"}
        if not record:
            # No upload_path: this source never staged or sent these bytes.
            record = {
                "status": "adopted",
                "name": receipt["name"],
                "intent": dict(intent),
                "native_id": native_id,
                "verified_manifest_id": receipt["verified_manifest_id"],
                "known_receipt": True,
            }
            self.state["native"][key] = record
            self.checkpoint()
        outcome = self.set_metadata(native_id, intent)
        record.update(status="imported", receipt=outcome)
        self.checkpoint()
        return {**outcome, "deduplicated_known_receipt": True}

    def _unchanged_known(self, receipt):
        native_id = str(UUID(receipt["native_id"]))
        asset = self.transport.api("GET", "/assets/" + native_id)
        record = {"name": receipt["name"], "intent": {"bytes": receipt["bytes"]}}
        if (
            not isinstance(asset, dict)
            or asset.get("id") != native_id
            or asset.get("manifest_id") != receipt["verified_manifest_id"]
            or not self._owned_asset(asset, record)
        ):
            return None
        metadata = self.transport.api("GET", f"/resources/{native_id}/metadata")
        values = {v["attribute_id"]: v["value"] for v in metadata["values"]}
        try:
            provenance = json.loads(values.get(self.config["provenance_attribute_id"]) or "")
        except ValueError:
            return None
        if not isinstance(provenance, dict) or provenance.get("sha256") != receipt["sha256"]:
            return None
        return native_id

    def recover(self, intent):
        record = self.state["native"].get(identity_key(intent))
        if not record:
            return {"state": "unknown"}
        if record.get("status") == "failed":
            return {"state": "failed"}
        terminal = None
        if record.get("transfer_id"):
            terminal = self.transport.cli(["transfer", "status", record["transfer_id"]])
        asset = self._find(record["name"])
        if not asset or not self._owned_asset(asset, record):
            # A failed CLI alone cannot prove that no partial native write exists.
            return {"state": "in_flight" if terminal else "unknown"}
        if record.get("verified_manifest_id") != asset["manifest_id"]:
            self._read_bytes(record, asset)
        receipt = self.set_metadata(asset["id"], intent)
        record.update(status="imported", receipt=receipt)
        if "upload_path" in record:
            owned = Path(record["upload_path"])
            if owned.parent != self.uploads or owned.name != record["name"]:
                raise ValueError("Unsafe native staging cleanup")
            owned.unlink(missing_ok=True)
        self.checkpoint()
        return receipt

    def set_metadata(self, native_id, intent):
        record = self.state["native"].get(identity_key(intent))
        if (
            not record
            or record.get("native_id") != native_id
            or not record.get("verified_manifest_id")
        ):
            return {"state": "unknown"}
        provenance = canonical(
            {
                "identity": intent["identity"],
                "sha256": intent["sha256"],
                "source_metadata": intent["source_metadata"],
            }
        )
        attribute = self.config["provenance_attribute_id"]
        UUID(attribute)
        endpoint = f"/resources/{native_id}/metadata/attributes/{attribute}"
        metadata = self.transport.api("GET", f"/resources/{native_id}/metadata")
        values = {v["attribute_id"]: v["value"] for v in metadata["values"]}
        if values.get(attribute) != provenance:
            self.transport.api("PUT", endpoint, {"value": provenance})
            metadata = self.transport.api("GET", f"/resources/{native_id}/metadata")
            values = {v["attribute_id"]: v["value"] for v in metadata["values"]}
        if values.get(attribute) != provenance:
            raise RuntimeError("Native source metadata readback did not match")
        asset = self.transport.api("GET", "/assets/" + native_id)
        if asset.get("manifest_id") != record["verified_manifest_id"] or not self._owned_asset(
            asset, record
        ):
            raise RuntimeError("Native bytes changed during metadata update")
        return {
            "state": "imported",
            "native_id": native_id,
            "identity": intent["identity"],
            "sha256": intent["sha256"],
            "metadata_sha256": metadata_hash(intent["source_metadata"]),
        }
