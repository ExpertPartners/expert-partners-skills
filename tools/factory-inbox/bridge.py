#!/usr/bin/env python3
"""Drive Desktop inbox -> documented Factory Sessions API. No stored API keys."""

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import time
from urllib.parse import quote, urlsplit

MAX_BYTES = 128_000
DOC = "application/vnd.google-apps.document"
TEXT_TYPES = ("text/plain", "text/markdown")
FACTORY = "https://api.factory.ai/api/v0"
DRIVE = "https://www.googleapis.com/drive/v3"
HEADERS = (
    "Request",
    "Session",
    "Mac",
    "Directory",
    "Handoff",
    "Reference",
    "Record",
    "Next-Action",
)
HANDOFF_FIELDS = ("Reference", "Record", "Next-Action")
UUID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
RECORD_HOSTS = ("docs.google.com", "drive.google.com", "github.com")


class BridgeError(Exception):
    """Safe to record, unlike raw HTTP responses or credential errors."""


class TargetRejected(BridgeError):
    """The requested existing session is not served on the requested Mac."""


class Refused(BridgeError):
    """A targeted run whose named request is missing, duplicated, mismatched or already
    journaled. Nothing was sent."""


class Transient(BridgeError):
    """A transport timeout, rate limit or server error: the same read may succeed again."""


# Seconds before each repeat of a read-only scan step. Sends, writes and close-outs are
# never repeated here: a repeated POST could duplicate an accepted message.
RETRY_DELAYS = (2, 5)


def read_only_retry(step):
    for delay in RETRY_DELAYS:
        try:
            return step()
        except Transient:
            time.sleep(delay)
    return step()


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as handle:
        json.dump(value, handle, indent=2)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    temporary.replace(path)


def parse_request(text, machines):
    """One format for a text file, a Google Doc, or a ChatGPT Drive action."""
    header, separator, prompt = text.replace("\r\n", "\n").partition("\nPrompt:\n")
    if not separator or not prompt.strip():
        raise BridgeError("Expected headers then a line containing Prompt: and a nonempty prompt.")
    fields = {}
    for line in header.splitlines():
        key, colon, value = line.partition(":")
        if not colon or key not in HEADERS or key in fields:
            raise BridgeError("Unknown, duplicate, or malformed request header.")
        fields[key] = value.strip()
    if not all(fields.get(key) for key in ("Request", "Session", "Mac")):
        raise BridgeError("Request, Session, and Mac are required.")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}", fields["Request"]):
        raise BridgeError("Request must be a unique filename-safe ID, at most 100 characters.")
    if fields["Mac"] not in machines:
        raise BridgeError("Mac must name a configured machine.")
    if fields["Session"] != "new" and not re.fullmatch(UUID, fields["Session"]):
        raise BridgeError("Session must be new or a session UUID.")
    if "Directory" in fields and not fields["Directory"].startswith("/"):
        raise BridgeError("Directory must be an absolute path on the selected Mac.")
    if fields["Session"] != "new" and "Directory" in fields:
        raise BridgeError("Directory applies only to new sessions.")
    if "Handoff" in fields or any(key in fields for key in HANDOFF_FIELDS):
        validate_handoff(fields)
    return {**fields, "Prompt": prompt.strip()}


def validate_handoff(fields):
    """Same shape as the Factory connection's post_message handoff."""
    if fields.get("Handoff") != "operational":
        raise BridgeError("Handoff must be operational, with Reference, Record and Next-Action.")
    if not all(fields.get(key) for key in HANDOFF_FIELDS):
        raise BridgeError("An operational handoff needs Reference, Record and Next-Action.")
    if fields["Session"] == "new":
        raise BridgeError(
            "An operational handoff goes to the accountable owner's existing session."
        )
    if not re.fullmatch(UUID, fields["Reference"]):
        raise BridgeError("Reference must be a lowercase UUID.")
    if len(fields["Next-Action"]) > 1000:
        raise BridgeError("Next-Action is limited to 1,000 characters.")
    url = urlsplit(fields["Record"])
    if (
        url.scheme != "https"
        or url.username
        or url.password
        or url.port
        or url.hostname not in RECORD_HOSTS
        or url.path in ("", "/")
    ):
        raise BridgeError("Record must link to an existing Drive or GitHub record.")


def handoff_message(request):
    """Matches the Factory connection's handoff text so recipients see one protocol."""
    return "\n".join(
        [
            f"Operational handoff {request['Reference']}",
            f"Existing record: {request['Record']}",
            f"Next action: {request['Next-Action']}",
            "Please acknowledge this reference in this recipient session, then record the actual"
            " outcome and any blocker in the existing record. Do not send raw operational detail"
            " to the founder unless requested.",
            "",
            request["Prompt"],
        ]
    )


def read_secret(reference, op):
    if not reference.startswith("op://"):
        raise BridgeError("Credentials must be 1Password references.")
    try:
        result = subprocess.run(
            [op, "read", reference], capture_output=True, timeout=25, check=True
        )
        secret = result.stdout.decode().strip()
        if not secret:
            raise ValueError()
        return secret
    except subprocess.TimeoutExpired:
        raise Transient(
            "1Password runtime read timed out; no credential output recorded."
        ) from None
    except (OSError, ValueError, subprocess.SubprocessError):
        raise BridgeError("1Password runtime read failed; no credential output recorded.") from None


def close_out(request_id, session_id, python, bridge, config, archives=True):
    """Completion receipt first, then a session this bridge created archives itself.
    An existing session publishes the same receipt and stays open."""
    command = " ".join(
        shlex.quote(part)
        for part in [
            python,
            bridge,
            "--config",
            config,
            "--finish",
            request_id,
            "--session",
            session_id,
            "--note",
            "<one line result>",
        ]
    )
    return (
        "\n\n---\nFactory Inbox close-out. When the requested work is finished, replace "
        "<one line result> with one line naming the result, run this command, and stop.\n"
        f"{command}\n"
        "It publishes your completion receipt to the Factory Inbox Receipts folder"
        + (
            " and then archives this session. Archive only after the work itself is done."
            if archives
            else " and leaves this session open. Do not archive this session."
        )
    )


def settings_path(session_id, cwd=None):
    root = Path.home() / ".factory/sessions"
    found = sorted(root.glob(f"*/{session_id}.settings.json"))
    if found:
        return found[0]
    return root / str(Path(cwd or Path.cwd())).replace("/", "-") / f"{session_id}.settings.json"


def archive_session(session_id, cwd=None):
    """Archive state is the owning machine's session settings file. The documented
    sessionSettings.archivedAt PATCH returns 200 for this account but never persists,
    so the local store is the only durable archive switch."""
    path = settings_path(session_id, cwd)
    settings = {}
    if path.exists():
        try:
            settings = json.loads(path.read_text())
        except ValueError:
            settings = {}
    if settings.get("archivedAt"):
        return settings["archivedAt"]
    settings["archivedAt"] = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
    save(path, settings)
    return settings["archivedAt"]


def reopen_session(session_id):
    """Clear the archive flag so the owning machine serves the session again and report
    the stamp it carried, or None when this machine holds no archived copy of it."""
    path = settings_path(session_id)
    if not path.exists():
        return None
    try:
        settings = json.loads(path.read_text())
    except ValueError:
        return None
    stamp = settings.pop("archivedAt", None)
    if stamp:
        save(path, settings)
    return stamp


def restore_archive(session_id, stamp):
    path = settings_path(session_id)
    settings = json.loads(path.read_text()) if path.exists() else {}
    settings["archivedAt"] = stamp
    save(path, settings)


class Http:
    def __init__(self, config):
        import requests
        from google.oauth2 import service_account

        self.http = requests.Session()
        self.key = read_secret(config["factory_key_ref"], config["op"])
        info = json.loads(read_secret(config["google_key_ref"], config["op"]))
        if info.get("token_uri") != "https://oauth2.googleapis.com/token":
            raise BridgeError("Unexpected Google token endpoint.")
        self.google = service_account.Credentials.from_service_account_info(
            info, scopes=["https://www.googleapis.com/auth/drive"]
        ).with_subject(config["google_subject"])

    def call(self, method, url, *, google=False, **kwargs):
        from google.auth.transport.requests import Request
        import requests

        if google:
            if not self.google.valid:
                from google.auth.exceptions import TransportError

                try:
                    self.google.refresh(Request())
                except TransportError:
                    raise Transient("Google token transport failed.") from None
            token = self.google.token
        else:
            token = self.key
        headers = kwargs.pop("headers", {})
        headers["Authorization"] = "Bearer " + token
        try:
            response = self.http.request(
                method, url, headers=headers, timeout=(10, 90), allow_redirects=False, **kwargs
            )
        except requests.RequestException:
            raise Transient(
                "HTTP transport failed; a submitted POST may have been accepted."
            ) from None
        if response.status_code == 404:
            raise TargetRejected("HTTP 404; response body withheld.")
        if response.status_code == 429 or response.status_code >= 500:
            raise Transient(f"HTTP {response.status_code}; response body withheld.")
        if not 200 <= response.status_code < 300:
            raise BridgeError(f"HTTP {response.status_code}; response body withheld.")
        return response

    def factory(self, method, path, body=None):
        return self.call(method, FACTORY + path, json=body).json()

    def drive(self, method, path, **kwargs):
        params = {"supportsAllDrives": "true", **kwargs.pop("params", {})}
        return self.call(method, DRIVE + path, google=True, params=params, **kwargs)

    def files(self, folder):
        files, cursor = [], None
        while True:
            params = {
                "q": f"'{folder}' in parents and trashed=false",
                "fields": "files(id,name,mimeType),nextPageToken",
                "pageSize": 100,
                "includeItemsFromAllDrives": "true",
            }
            if cursor:
                params["pageToken"] = cursor
            data = self.drive("GET", "/files", params=params).json()
            files.extend(data["files"])
            cursor = data.get("nextPageToken")
            if not cursor:
                return files

    def named(self, folder, name):
        """Only files with this exact name directly in the folder; nothing else is listed."""
        escaped = name.replace("\\", "\\\\").replace("'", "\\'")
        params = {
            "q": f"'{folder}' in parents and trashed=false and name='{escaped}'",
            "fields": "files(id,name,mimeType)",
            "pageSize": 10,
            "includeItemsFromAllDrives": "true",
        }
        return self.drive("GET", "/files", params=params).json()["files"]

    def metadata(self, file_id):
        return self.drive(
            "GET",
            "/files/" + quote(file_id, safe=""),
            params={"fields": "id,name,mimeType,parents,trashed"},
        ).json()

    def text(self, file):
        if file["mimeType"] == DOC:
            response = self.drive(
                "GET", f"/files/{file['id']}/export", params={"mimeType": "text/plain"}
            )
        else:
            response = self.drive("GET", f"/files/{file['id']}", params={"alt": "media"})
        if len(response.content) > MAX_BYTES:
            raise BridgeError("Request exceeds 128 KB.")
        return response.content.decode("utf-8-sig")

    def publish(self, receipt, folder, file_id, name):
        # Caller saves a generated Drive ID before upload. Reusing that ID is safe
        # after an uncertain upload; Factory POSTs have no such documented contract.
        metadata = {"id": file_id, "name": name, "parents": [folder]}
        boundary = "factory-inbox-receipt"
        body = (
            f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n"
            + json.dumps(metadata)
            + f"\r\n--{boundary}\r\nContent-Type: text/plain; charset=UTF-8\r\n\r\n"
            + json.dumps(receipt, indent=2)
            + f"\r\n--{boundary}--\r\n"
        )
        try:
            self.call(
                "POST",
                "https://www.googleapis.com/upload/drive/v3/files",
                google=True,
                params={"uploadType": "multipart", "supportsAllDrives": "true"},
                headers={"Content-Type": "multipart/related; boundary=" + boundary},
                data=body.encode(),
            )
        except BridgeError:
            # Only suppress a failed create when this exact preallocated file exists.
            existing = self.drive(
                "GET", "/files/" + file_id, params={"fields": "id,parents"}
            ).json()
            if folder not in existing.get("parents", []):
                raise BridgeError(
                    "Receipt ID exists outside the configured Receipts folder."
                ) from None

    def replace(self, receipt, file_id):
        self.call(
            "PATCH",
            "https://www.googleapis.com/upload/drive/v3/files/" + file_id,
            google=True,
            params={"uploadType": "media", "supportsAllDrives": "true"},
            headers={"Content-Type": "text/plain; charset=UTF-8"},
            data=json.dumps(receipt, indent=2).encode(),
        )

    def receipt_id(self):
        return self.drive(
            "GET", "/files/generateIds", params={"count": 1, "space": "drive"}
        ).json()["ids"][0]

    def move_done(self, file_id, config):
        self.drive(
            "PATCH",
            "/files/" + file_id,
            params={"addParents": config["done_id"], "removeParents": config["inbox_id"]},
            json={},
        )


class Worker:
    def __init__(self, config, api, config_path):
        self.config, self.api = config, api
        self.state = Path(config["state_path"]).expanduser()
        # The LaunchAgent runs the interpreter that owns this worker's dependencies,
        # so a session told to close out reuses it rather than guessing a python3.
        self.close_out = (sys.executable, str(Path(__file__).resolve()), str(config_path))

    def delivered(self, session_id, computer_id, reference):
        """Read-only check that the recipient thread holds this reference. Accepted is not
        delivered; a failed read stays unverified and never triggers a resend."""
        try:
            data = self.api.factory(
                "GET",
                f"/sessions/{session_id}/messages?limit=30&role=user&computerId={quote(computer_id)}",
            )
        except BridgeError:
            return "unverified"
        marker = f"Operational handoff {reference}"
        for message in data.get("messages") or []:
            for part in message.get("content") or []:
                if part.get("type") == "text" and marker in (part.get("text") or ""):
                    return "verified"
        return "not_found"

    def redirect(self, request, machine):
        """Operational traffic never lands in a founder-facing session. Nothing is sent and
        no archive state changes; the receipt carries everything needed to resend it to the
        accountable owner."""
        return {
            "request_id": request["Request"],
            "status": "not_sent",
            "classification": "operational",
            "mac": request["Mac"],
            "computer_id": machine["computer_id"],
            "requested_session_id": request["Session"],
            "founder_facing": True,
            "reference": request["Reference"],
            "record": request["Record"],
            "next_action": request["Next-Action"],
            "meaning": (
                "Not sent. This session is founder-facing and receives founder decisions and"
                " briefings, not operational handoffs. Resend the same handoff with a new Request"
                " ID to the accountable owner's existing session named in the record or found"
                " through find_owner. Do not guess an owner. The original request stays in Done."
            ),
        }

    def process(self, file, text):
        request = parse_request(text, self.config["machines"])
        rid = request["Request"]
        operational = request.get("Handoff") == "operational"
        founder_facing = request["Session"] in self.config.get("founder_facing_sessions", [])
        digest = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()
        journal = self.state / "journal" / (rid + ".json")
        state = json.loads(journal.read_text()) if journal.exists() else {}
        if state and state["digest"] != digest:
            if state["phase"] != "rejected":
                raise BridgeError(
                    "Request ID already used with different content. Use a new Request ID for a revision."
                )
            # Nothing was sent for a rejected request, so its corrected file keeps the Request ID.
            state = {
                "digest": digest,
                "phase": "ready",
                "request_id": rid,
                "rejections": state.get("rejections", [])
                + [{k: state.get(k) for k in ("digest", "reason", "rejection_receipt_id")}],
            }
        if state.get("phase") == "rejected":
            if not state.get("rejection_published"):
                return self.reject(request, state, journal, state["reason"])
            return None  # Already reported once; wait for a corrected file.
        if not state:
            state = {"digest": digest, "phase": "ready", "request_id": rid}
        machine = self.config["machines"][request["Mac"]]
        if operational and founder_facing and state["phase"] in ("ready", "not_sent"):
            state["phase"] = "not_sent"
            save(journal, state)
            return self.finalize(file, rid, state, journal, self.redirect(request, machine))
        if state["phase"] == "ready":
            try:
                if request["Session"] == "new":
                    state["phase"] = "creating"
                    save(journal, state)
                    result = self.api.factory(
                        "POST",
                        "/sessions",
                        {
                            "computerId": machine["computer_id"],
                            "cwd": request.get("Directory", machine["cwd"]),
                            "sessionSettings": {
                                "model": "auto",
                                "interactionMode": "auto",
                                "autonomyLevel": "high",
                            },
                        },
                    )
                    state["session_id"] = result["sessionId"]
                    state["origin"] = "new"
                else:
                    sid = request["Session"]
                    # An archived session is not served by its machine: the session read and
                    # the message POST both answer 404 until the archive flag is cleared.
                    # Existing sessions are never re-archived by this bridge.
                    state["reopened_from"] = reopen_session(sid)
                    try:
                        result = self.api.factory(
                            "GET", f"/sessions/{sid}?computerId={quote(machine['computer_id'])}"
                        )
                        if result.get("computerId") != machine["computer_id"]:
                            raise TargetRejected("Existing session is not on the requested Mac.")
                    except TargetRejected as error:
                        if state["reopened_from"]:
                            restore_archive(sid, state["reopened_from"])
                        return self.reject(request, state, journal, str(error))
                    state["session_id"] = sid
                    state["origin"] = "existing"
                state["phase"] = "created"
                save(journal, state)
            except BridgeError:
                if state["phase"] == "ready":
                    raise
                state["phase"] = "uncertain"
                save(journal, state)
        if state["phase"] == "created":
            state["phase"] = "sending"
            save(journal, state)
            body = handoff_message(request) if operational else request["Prompt"]
            body += close_out(
                rid, state["session_id"], *self.close_out, archives=state.get("origin") == "new"
            )
            try:
                result = self.api.factory(
                    "POST",
                    f"/sessions/{state['session_id']}/messages",
                    {"text": body, "computerId": machine["computer_id"]},
                )
                state.update(
                    phase="accepted", message_id=result["messageId"], agent_status=result["status"]
                )
            except BridgeError:
                state["phase"] = "uncertain"
            save(journal, state)
        if state["phase"] in ("creating", "sending"):
            # A previous process stopped across a non-idempotent Factory POST.
            state["phase"] = "uncertain"
            save(journal, state)
        if operational and state.get("session_id") and state.get("delivery") != "verified":
            if state["phase"] in ("accepted", "uncertain"):
                state["delivery"] = self.delivered(
                    state["session_id"], machine["computer_id"], request["Reference"]
                )
                if state["phase"] == "uncertain" and state["delivery"] == "verified":
                    # The recipient thread proves the uncertain POST landed; no resend.
                    state["phase"] = "accepted"
                save(journal, state)
        if state["phase"] == "accepted":
            meaning = "Factory accepted the prompt, not proof the requested work is complete."
            if state.get("origin") == "new":
                meaning += (
                    " The session publishes its completion receipt and archives itself once the"
                    " work is done."
                )
        else:
            meaning = (
                "A Factory POST outcome is unknown. Reconcile the session/message before"
                " resubmitting. No automatic resend."
            )
        receipt = {
            "request_id": rid,
            "status": state["phase"],
            "mac": request["Mac"],
            "computer_id": machine["computer_id"],
            "session_id": state.get("session_id"),
            "session_link": (
                "https://app.factory.ai/sessions/" + state["session_id"]
                if state.get("session_id")
                else None
            ),
            "message_id": state.get("message_id"),
            "agent_status": state.get("agent_status"),
            "reopened_from_archive": state.get("reopened_from"),
            "classification": "operational" if operational else "unclassified",
            "meaning": meaning,
        }
        if operational:
            receipt.update(
                reference=request["Reference"],
                record=request["Record"],
                next_action=request["Next-Action"],
                delivery=state.get("delivery", "unverified"),
                acknowledgement="unverified",
                outcome="unverified",
                follow_up=(
                    "Acknowledgement and outcome are verified in the recipient thread and the"
                    " existing record, not by this receipt."
                ),
            )
        elif founder_facing:
            receipt.update(
                founder_facing=True,
                limitation=(
                    "Unclassified traffic is delivered unchanged for compatibility. Producers"
                    " route AI operational detail to the accountable owner with Handoff:"
                    " operational instead of this founder-facing session."
                ),
            )
        return self.finalize(file, rid, state, journal, receipt)

    def reject(self, request, state, journal, reason):
        """A known-invalid target gets one bounded receipt instead of a silent retry. The
        file stays in the inbox so the same file, corrected, is picked up again."""
        rid = request["Request"]
        state.update(phase="rejected", reason=reason)
        save(journal, state)
        receipt = {
            "request_id": rid,
            "status": "rejected",
            "mac": request["Mac"],
            "computer_id": self.config["machines"][request["Mac"]]["computer_id"],
            "requested_session_id": request["Session"],
            "reason": reason,
            "classification": (
                "operational" if request.get("Handoff") == "operational" else "unclassified"
            ),
            "meaning": (
                "Not sent. The requested existing session is not served on the requested Mac,"
                " so nothing was posted and no archive state changed. Correct the Session or Mac"
                " line in this same file, keeping its Request ID, and the next scan picks it up."
                " Find the actual owner through find_owner or the record; do not guess."
            ),
        }
        if request.get("Handoff") == "operational":
            receipt.update(
                reference=request["Reference"],
                record=request["Record"],
                next_action=request["Next-Action"],
            )
        name = rid + "-rejected.json"
        save(self.state / "receipts" / name, receipt)
        if not state.get("rejection_receipt_id"):
            state["rejection_receipt_id"] = self.api.receipt_id()
            save(journal, state)
        receipt["receipt_link"] = (
            "https://drive.google.com/file/d/" + state["rejection_receipt_id"] + "/view"
        )
        save(self.state / "receipts" / name, receipt)
        self.api.publish(receipt, self.config["receipts_id"], state["rejection_receipt_id"], name)
        state["rejection_published"] = True
        save(journal, state)
        return receipt

    def finalize(self, file, rid, state, journal, receipt):
        # Local receipts remain readable even if Drive publication is temporarily down.
        save(self.state / "receipts" / (rid + ".json"), receipt)
        if not state.get("receipt_id"):
            state["receipt_id"] = self.api.receipt_id()
            save(journal, state)
        receipt["receipt_link"] = "https://drive.google.com/file/d/" + state["receipt_id"] + "/view"
        save(self.state / "receipts" / (rid + ".json"), receipt)
        signature = f"{receipt['status']}|{receipt.get('delivery')}"
        if not state.get("published"):
            self.api.publish(
                receipt, self.config["receipts_id"], state["receipt_id"], rid + ".json"
            )
            state.update(published=True, published_signature=signature)
            save(journal, state)
        elif state.get("published_signature", signature) != signature:
            # Reconciliation changed the outcome; the canonical receipt must not stay stale.
            self.api.replace(receipt, state["receipt_id"])
            state["published_signature"] = signature
            save(journal, state)
        # Also move duplicate copies of the exact request without resending it.
        self.api.move_done(file["id"], self.config)
        return receipt

    def finish(self, request_id, session_id, note):
        """Run by the session itself when its work is done. Publishes the completion
        receipt, then archives the session only when this bridge created it. The archive
        step never runs before the receipt is published."""
        journal = self.state / "journal" / (request_id + ".json")
        if not journal.exists():
            raise BridgeError("No inbox request with that Request ID on this machine.")
        state = json.loads(journal.read_text())
        if state.get("session_id") != session_id:
            raise BridgeError("That session does not belong to that Request ID.")
        archives = state.get("origin") == "new"
        receipt = {
            "request_id": request_id,
            "status": "completed",
            "session_id": session_id,
            "session_link": "https://app.factory.ai/sessions/" + session_id,
            "note": note,
            "completed_at": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()),
            "meaning": (
                "The session reported the requested work finished and published this completion"
                " receipt"
                + (", then archived itself." if archives else ". Existing sessions stay open.")
            ),
        }
        if not state.get("completion_receipt_id"):
            state["completion_receipt_id"] = self.api.receipt_id()
            save(journal, state)
        receipt["receipt_link"] = (
            "https://drive.google.com/file/d/" + state["completion_receipt_id"] + "/view"
        )
        save(self.state / "receipts" / (request_id + "-completion.json"), receipt)
        self.api.publish(
            receipt,
            self.config["receipts_id"],
            state["completion_receipt_id"],
            request_id + "-completion.json",
        )
        state["phase"] = "completed"
        save(journal, state)
        if archives:
            state["archived_at"] = archive_session(session_id)
            save(journal, state)
        return receipt

    def run_one(self, request_id, name):
        """Process exactly one named inbox file whose Request header is request_id. The
        inbox is never listed and no other file is read. Any doubt refuses before a send."""
        root = Path(self.config["inbox_path"]).expanduser()
        if not root.is_dir():
            raise BridgeError("Drive Desktop inbox is not mounted.")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}", request_id):
            raise Refused("Named Request ID is not a valid Request ID.")
        if (self.state / "journal" / (request_id + ".json")).exists():
            raise Refused("Request ID already has a journal on this machine; nothing re-sent.")
        path = root / name
        if (
            Path(name).name != name
            or path.suffix not in (".txt", ".gdoc")
            or path.is_symlink()
            or not path.is_file()
        ):
            raise Refused(
                "Named file is missing, not a regular .txt or .gdoc, or not in the inbox."
            )
        if path.suffix == ".gdoc":
            try:
                pointer = json.loads(path.read_text())
            except ValueError:
                pointer = None
            doc_id = pointer.get("doc_id") if isinstance(pointer, dict) else None
            if not isinstance(doc_id, str) or not doc_id:
                raise Refused("Named Doc pointer has no doc_id.")
            try:
                file = read_only_retry(lambda: self.api.metadata(doc_id))
            except TargetRejected:
                raise Refused("Named Doc is deleted or not shared with the bridge.") from None
            if (
                file.get("trashed")
                or file.get("mimeType") != DOC
                or self.config["inbox_id"] not in (file.get("parents") or [])
            ):
                raise Refused("Named Doc is not a live Google Doc in the inbox folder.")
        else:
            matches = read_only_retry(lambda: self.api.named(self.config["inbox_id"], name))
            if len(matches) != 1:
                raise Refused(
                    f"Named file matches {len(matches)} inbox files; exactly one required."
                )
            file = matches[0]
            if file.get("mimeType") not in TEXT_TYPES:
                raise Refused("Named file is not a text file in Drive.")
        try:
            text = self.api.text(file)
        except TargetRejected:
            raise Refused("Named file could not be read from Drive.") from None
        try:
            request = parse_request(text, self.config["machines"])
        except BridgeError as error:
            raise Refused(f"Named file is not a valid request: {error}") from None
        if request["Request"] != request_id:
            raise Refused("Named file's Request header does not match the named Request ID.")
        receipt = self.process(file, text)
        if receipt is None:
            raise Refused("Request was already reported and is waiting for a corrected file.")
        return receipt

    def scan(self):
        root = Path(self.config["inbox_path"]).expanduser()
        if not root.is_dir():
            raise BridgeError("Drive Desktop inbox is not mounted.")
        files = read_only_retry(lambda: self.api.files(self.config["inbox_id"]))
        by_name = {}
        by_id = {file["id"]: file for file in files}
        for file in files:
            by_name.setdefault(file["name"], []).append(file)
        for path in sorted(root.iterdir()):
            if path.is_symlink() or not path.is_file() or path.suffix not in (".txt", ".gdoc"):
                continue
            if time.time() - path.stat().st_mtime < 3:
                continue
            try:
                if path.suffix == ".gdoc":
                    pointer = json.loads(path.read_text())
                    file = by_id.get(pointer.get("doc_id"))
                    if not file or file["mimeType"] != DOC:
                        continue
                else:
                    matches = by_name.get(path.name, [])
                    # Drive keeps the type a file was created with, so a request first
                    # saved as .md and renamed to .txt stays text/markdown.
                    if len(matches) != 1 or matches[0]["mimeType"] not in TEXT_TYPES:
                        continue  # Wait for Drive upload or an unambiguous name.
                    file = matches[0]
                # Read the authoritative content, not a stale hydrated text copy.
                text = self.api.text(file)
                receipt = self.process(file, text)
                if receipt is None:
                    continue
                print(
                    json.dumps({"request_id": receipt["request_id"], "status": receipt["status"]})
                )
            except (BridgeError, ValueError, OSError):
                # Keep partial Docs and revised files eligible on the next scan.
                # No prompts, credentials, or raw provider responses enter logs.
                print(
                    json.dumps(
                        {
                            "file_id": file["id"] if "file" in locals() else None,
                            "status": "deferred",
                            "reason": "Invalid, conflicting, or temporarily unavailable request. Inspect privately.",
                        }
                    )
                )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--finish")
    parser.add_argument("--session")
    parser.add_argument("--note", default="")
    parser.add_argument("--request", help="Process only this Request ID, from --file.")
    parser.add_argument("--file", help="Exact inbox file name holding the --request.")
    args = parser.parse_args()
    if bool(args.finish) != bool(args.session):
        raise SystemExit("--finish needs --session, and --session needs --finish.")
    # Test presence, not truthiness: an empty --request "" must not fall through to a full scan.
    targeted = args.request is not None or args.file is not None
    if targeted and (not args.request or not args.file or args.finish is not None):
        raise SystemExit(
            "--request and --file are both required, non-empty, and never with --finish."
        )
    os.umask(0o077)
    config = json.loads(args.config.read_text())
    state = Path(config["state_path"]).expanduser()
    state.mkdir(parents=True, exist_ok=True)
    with (state / "worker.lock").open("a") as lock:
        if args.finish:
            # A close-out waits for an in-flight scan instead of skipping its receipt.
            fcntl.flock(lock, fcntl.LOCK_EX)
            worker = Worker(config, Http(config), args.config)
            receipt = worker.finish(args.finish, args.session, args.note)
            print(json.dumps({"request_id": receipt["request_id"], "status": receipt["status"]}))
            return
        if targeted:
            # Waits for an in-flight scan; the journal then decides whether anything is new.
            fcntl.flock(lock, fcntl.LOCK_EX)
            worker = Worker(config, read_only_retry(lambda: Http(config)), args.config)
            try:
                receipt = worker.run_one(args.request, args.file)
            except Refused as error:
                print(
                    json.dumps(
                        {"request_id": args.request, "status": "refused", "reason": str(error)}
                    )
                )
                raise SystemExit(2) from None
            print(json.dumps({"request_id": receipt["request_id"], "status": receipt["status"]}))
            return
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        Worker(config, read_only_retry(lambda: Http(config)), args.config).scan()


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # Credential/library exceptions may include secret material. Never echo them;
        # the class name alone tells a transient failure from a deterministic one.
        print(
            "Factory inbox scan failed. Check mount, runtime vault access, and API availability privately."
            f" Cause class: {type(error).__name__}."
        )
        raise SystemExit(1) from None
