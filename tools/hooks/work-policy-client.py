"""Read live ordered preflight through the existing authenticated connector.

Private config contains only an endpoint and 1Password references. Credentials
stay in memory. Failure never silently restores an old owning-record snapshot.
"""

import json
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import urllib.error
import urllib.request

# One live read serves every hook call that follows within this window, so a
# burst of tool calls does not re-read an unchanged owning record each time (a
# read costs about 4.5 seconds). A failed read is remembered for the same window
# so the next calls fail open at once instead of each waiting out the deadline.
# Set EP_WORK_PREFLIGHT_FRESH_SECONDS=0 to read live on every call.
FRESH_SECONDS = 30.0
POLICY_FILE = "work-preflight-policy.json"
UNAVAILABLE_FILE = ".work-preflight-unavailable"
STAGES = ["company_tool_builder", "skills_marketplace", "gap_build_list"]


def _window():
    try:
        return float(os.environ.get("EP_WORK_PREFLIGHT_FRESH_SECONDS", FRESH_SECONDS))
    except ValueError:
        return FRESH_SECONDS


def _age(path):
    try:
        return time.time() - path.stat().st_mtime
    except OSError:
        return None


def _valid(policy):
    return (
        isinstance(policy, dict)
        and [x.get("stage") for x in policy.get("checks", [])] == STAGES
        and policy.get("version") == 1
        and bool(policy.get("source", {}).get("revision"))
        and bool(policy.get("items"))
    )


def session_state_path(event):
    session = event.get("session_id")
    if not session:
        return None
    root = Path.home() / ".config/expert-partners/work-preflight-sessions"
    root.mkdir(parents=True, exist_ok=True)
    return root / (hashlib.sha256(session.encode()).hexdigest() + ".json")


def refresh():
    """Return the live policy, reusing a read made moments ago."""
    root = Path.home() / ".config/expert-partners"
    window = _window()
    if window > 0:
        age = _age(root / POLICY_FILE)
        if age is not None and 0 <= age < window:
            try:
                policy = json.loads((root / POLICY_FILE).read_text())
            except (OSError, ValueError):
                policy = None
            if _valid(policy):
                return policy
        down = _age(root / UNAVAILABLE_FILE)
        if down is not None and 0 <= down < window:
            raise RuntimeError("live preflight was unavailable moments ago")
    try:
        policy = _live_refresh(root)
    except BaseException:
        # A deadline raised by the caller's alarm lands here too.
        if window > 0:
            try:
                (root / UNAVAILABLE_FILE).touch()
            except OSError:
                pass
        raise
    (root / UNAVAILABLE_FILE).unlink(missing_ok=True)
    return policy


def _live_refresh(root):
    config = json.loads((root / "work-preflight-client.json").read_text())
    endpoint = config["endpoint"]
    if not endpoint.startswith("https://") or not endpoint.endswith("/api/tools/work_preflight"):
        raise ValueError("invalid connector endpoint")
    op = shutil.which("op") or "/opt/homebrew/bin/op"
    raw = subprocess.run(
        [
            "/bin/zsh",
            "-lc",
            'exec "$@"',
            "work-preflight",
            op,
            "item",
            "get",
            config["credentialItem"],
            "--vault",
            config["vault"],
            "--format",
            "json",
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=12,
    )
    item = json.loads(raw.stdout)
    token = next(f["value"] for f in item["fields"] if f["id"] == "credential")
    request = urllib.request.Request(
        endpoint,
        data=json.dumps({"workIntent": {"action": "inspect", "capabilityId": "all"}}).encode(),
        headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
            "User-Agent": "ExpertPartners-Work-Preflight/1.0",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            result = json.load(response)["result"]
    except urllib.error.HTTPError as error:
        # Close the error response so a 5xx fails open without a ResourceWarning.
        error.close()
        raise
    policy = result["policy"]
    stages = [x["stage"] for x in policy["checks"]]
    if stages != STAGES:
        raise ValueError("invalid preflight source order")
    if policy["version"] != 1 or not policy["source"]["revision"] or not policy["items"]:
        raise ValueError("incomplete owning policy")
    # Runtime view only, never an assignment or tracker. Atomic to concurrent hooks.
    fd, name = tempfile.mkstemp(prefix=".work-policy-", dir=root)
    try:
        with os.fdopen(fd, "w") as output:
            json.dump(policy, output)
        Path(name).replace(root / POLICY_FILE)
    finally:
        Path(name).unlink(missing_ok=True)
    return policy
