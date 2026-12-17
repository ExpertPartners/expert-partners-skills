"""Register a vetted owner checkpoint, signal a return, or release a verified slot.

Run as the existing controller account. No command here starts Claude.
"""

import argparse
import fcntl
import hashlib
import json
import os
import platform
import pwd
import re
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from urllib.parse import urlsplit

HOME = Path.home()
ROOT = HOME / ".config/flight-controller"
ADAPTER = ROOT / "claude_follow_through.py"
CONFIG = ROOT / "config.json"


def insist(condition, reason):
    if not condition:
        raise SystemExit(reason)


def private(p):
    info = p.lstat()
    insist(
        p.resolve() == p
        and p.is_file()
        and info.st_uid == os.getuid()
        and not info.st_mode & 0o077,
        "Private file required",
    )
    return p.read_bytes()


def digest(p):
    return hashlib.sha256(private(p)).hexdigest()


def write(p, value, previous=None):
    raw = (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()
    with tempfile.NamedTemporaryFile(dir=p.parent, delete=False) as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
    try:
        if previous is None:
            if os.path.lexists(p):
                insist(private(p) == raw, "Existing file differs")
            else:
                os.link(f.name, p)
        else:
            insist(private(p) == previous, "Configuration changed")
            os.replace(f.name, p)
    finally:
        Path(f.name).unlink(missing_ok=True)
    insist(private(p) == raw, "Readback mismatch")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["register", "signal", "retire"])
    parser.add_argument("workspace", type=Path)
    opts = parser.parse_args()
    base = opts.workspace
    folder = base / "delivery"
    for p in (base, folder):
        insist(
            p.resolve() == p
            and p.is_relative_to(HOME / "workspace")
            and p.is_dir()
            and p.stat().st_uid == os.getuid()
            and not p.stat().st_mode & 0o077,
            "Private workspace and delivery directory required",
        )
    raw = private(CONFIG)
    cfg = json.loads(raw)
    state = Path(cfg["state_dir"]).expanduser()
    with (state / "lock").open("r+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        insist(raw == private(CONFIG), "Configuration changed")
        insist(
            not any(os.path.lexists(p) for p in [state / "STOP", base / "HOLD", base / "DENIED"]),
            "Held",
        )
        cp = base / "checkpoint.json"
        active = cfg.get("recovery")
        ledger = json.loads(private(state / "state.json"))["ledger"]
        job = json.loads(private(base / "owner.json" if opts.action == "register" else cp))
        key = hashlib.sha256(job["assignment"].encode()).hexdigest() + "|recovery|checkpoint"
        if opts.action == "register":
            insist(
                active is None and key not in ledger,
                "Active binding or retained assignment. Keep existing owner.",
            )
            for field in (
                "assignment",
                "owner",
                "incident",
                "outcome",
                "dependency_owner",
                "trigger",
                "organization",
                "output_format",
                "event",
            ):
                insist(
                    isinstance(job[field], str) and job[field].strip(),
                    "Missing " + field,
                )
            insist(
                isinstance(job["sources"], list) and job["sources"],
                "Source links required",
            )
            for link in [job["program"], job["owner_record"], *job["sources"]]:
                url = urlsplit(link)
                insist(
                    url.scheme == "https" and url.hostname and url.username is None,
                    "Invalid link",
                )
            insist(
                str(uuid.UUID(job["session_id"])) == job["session_id"],
                "Session ID required",
            )
            insist(
                type(job["origin_pid"]) is int and 1 < job["origin_pid"] < 2**31,
                "Bad PID",
            )
            insist(
                re.fullmatch("[0-9a-f]{64}", job["account_sha256"]),
                "Account pin required",
            )
            insist(
                re.fullmatch(r"[a-zA-Z0-9_]+\.py", job["verifier"]),
                "Local check required",
            )
            names = job.pop("input_files")
            insist(
                isinstance(names, list)
                and names
                and "sources.md" in names
                and "continuity.md" in names,
                "Missing inputs",
            )
            for name in [*names, job["dependency"], job["artifact"]]:
                insist(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name), "Unsafe filename")
            insist(
                job["artifact"] != "receipt.json" and not any(folder.iterdir()),
                "Destination in use",
            )
            insist(not os.path.lexists(base / "ready.json"), "Preexisting event")
            links = private(base / "sources.md").decode()
            insist(
                all(
                    item in links
                    for item in [
                        job["program"],
                        *job["sources"],
                        job["owner_record"],
                        job["owner"],
                    ]
                ),
                "Missing source",
            )
            job["inputs"] = {n: digest(base / n) for n in names}
            job["verifier_sha256"] = digest(ROOT / job["verifier"])
            job["adapter_sha256"] = digest(ADAPTER)
            started = subprocess.run(
                ["/bin/ps", "-p", str(job["origin_pid"]), "-o", "lstart="],
                capture_output=True,
                text=True,
                env={"LC_ALL": "C", "TZ": "UTC"},
            )
            insist(started.returncode == 0 and started.stdout.strip(), "Register before exit")
            write(cp, job)
            binding = {
                "checkpoint": str(cp),
                "checkpoint_sha256": digest(cp),
                "host": platform.node(),
                "account": pwd.getpwuid(os.getuid()).pw_name,
                "event": job["event"],
                "origin_pid": job["origin_pid"],
                "origin_started_at": started.stdout.strip(),
                "runner": [sys.executable, "-I", "-B", str(ADAPTER)],
                "artifact": str(folder / job["artifact"]),
                "delivery": str(folder / "receipt.json"),
                "trigger": str(base / "ready.json"),
            }
            write(base / "binding.json", binding)
            cfg["recovery"] = binding
            write(CONFIG, cfg, raw)
        else:
            insist(
                active
                and active == json.loads(private(base / "binding.json"))
                and active["checkpoint"] == str(cp)
                and digest(cp) == active["checkpoint_sha256"],
                "Binding changed",
            )
            if opts.action == "signal":
                insist(
                    not ledger.get(key, {}).get("claim"),
                    "Claim exists. Leave delivery to the controller.",
                )
                write(
                    Path(active["trigger"]),
                    {
                        "schema": 1,
                        "assignment": job["assignment"],
                        "owner": job["owner"],
                        "checkpoint_sha256": digest(cp),
                        "event": active["event"],
                        "dependency_sha256": digest(base / job["dependency"]),
                    },
                )
            else:
                entry = ledger[key]
                receipt = json.loads(private(Path(active["delivery"])))
                insist(
                    entry["status"] == "verified"
                    and entry["next_action"] == "closed"
                    and receipt["claim"] == entry["claim"]
                    and receipt["verified"] is True
                    and receipt["artifact_sha256"] == digest(Path(active["artifact"]))
                    and receipt["checkpoint_sha256"] == digest(cp)
                    and receipt["outcome"] == job["outcome"],
                    "Unverified assignment",
                )
                del cfg["recovery"]
                write(CONFIG, cfg, raw)
        print(opts.action, job["assignment"], digest(cp))


if __name__ == "__main__":
    main()
