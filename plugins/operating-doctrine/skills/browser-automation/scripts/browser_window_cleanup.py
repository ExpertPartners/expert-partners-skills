#!/usr/bin/env python3
"""Native Factory, Claude and Codex hook. All browser cleanup runs on the M2."""

import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import time


def browser_operation(name, args):
    # This capability preflight never allocates a job or touches browser state.
    if re.fullmatch(r"(?:.*(?:__|\.))?browser_identity_check", name):
        return False
    # Drive queries and document bodies are data, including any browser job
    # names in them. Shell and mixed execution tools still need inspection.
    if name.rsplit(".", 1)[-1] in {
        "Read",
        "Grep",
        "Glob",
        "LS",
        "Edit",
        "Write",
        "MultiEdit",
        "NotebookEdit",
        "ApplyPatch",
        "SendMessage",
        "MessageUser",
    }:
        return False
    if name.startswith(("mcp__codex_apps__google_drive_", "mcp__google_drive__")) or name in {
        "mcp__google_workspace__google_api",
        "mcp__google_ember__google_api",
        "mcp__google-ember__google_api",
    }:
        return False
    text = json.dumps(args)
    return bool(
        re.search(r"browser_|playwright|remote_desktop|computer_use", name, re.I)
        or re.search(
            r"browser_[a-z]+|playwright|chrome_profile_state\.py|Google Chrome\.app|tell application.{0,8}Google Chrome|osascript|open.{0,50}Chrome|chromium\.launch",
            text,
            re.I,
        )
    )


# Claude Code tools that only read, search or write text. When one of them is
# classified as browser work purely because its command or file text mentions a
# browser word, nothing was opened, so a failed observation has nothing to
# reconcile. The Stop and SessionEnd hooks still clean up any session whose
# marker exists.
TEXT_ONLY_TOOLS = {"Bash", "Read", "Grep", "Glob", "Edit", "Write", "MultiEdit", "NotebookEdit"}


def text_only_observation(payload):
    if not isinstance(payload, dict) or payload.get("hook_event_name") != "PostToolUse":
        return False
    if payload.get("tool_name") not in TEXT_ONLY_TOOLS:
        return False
    text = json.dumps(payload.get("tool_input") or {})
    return "chrome_profile_state.py" not in text and "browser_job_start" not in text


def opening_guard(name, args, owner):
    text = json.dumps(args)
    if name == "functions.exec" and "tools.exec_command" not in text:
        return None
    if re.search(r"remote_desktop|computer_use", name, re.I) and re.search(
        r"new.?window|(?:command|cmd|ctrl|control).{0,5}(?:\+|down).{0,5}n|open_application|launch_app",
        text,
        re.I,
    ):
        return (
            "Open the requested existing M2 Chrome profile with chrome_profile_state.py --session "
            + owner
            + " --purpose first. GUI creation of unowned root windows is disabled; work in the returned exact window."
        )
    if not re.search(r"Bash|exec_command|shell|Execute|functions.exec", name):
        return None
    if "chrome_profile_state.py" in text and "--open" in text:
        if "--session" not in text or "--purpose" not in text:
            return (
                "AI browser opens must include --session "
                + owner
                + " and --purpose with the actual task. The opener enrolls its tabs automatically; no browser job registration is needed."
            )
        return None
    if (
        re.search(
            r"chromium\.launch\s*\(|--user-data-dir|make new (?:window|tab)|tabs\.push\(|(?:/usr/bin/open|\bopen)\s+(?:-n\s+)?-a\s+.{0,50}Chrome",
            text,
            re.I,
        )
        or "Chrome.app/Contents/MacOS/Google Chrome" in text
    ):
        return (
            "Use the existing M2 chrome_profile_state.py opener with --session "
            + owner
            + " --purpose and the assigned --open profile. Direct unowned browser creation is disabled so cleanup can close every AI tab while preserving human tabs."
        )
    return None


def job_ids(value):
    if isinstance(value, str):
        try:
            yield from job_ids(json.loads(value))
        except ValueError:
            pass
    elif isinstance(value, list):
        for item in value:
            yield from job_ids(item)
    elif isinstance(value, dict):
        job_id = value.get("job_id")
        if isinstance(job_id, str) and re.fullmatch(r"[0-9a-f]{32}", job_id):
            yield job_id
        for key in (
            "content",
            "text",
            "result",
            "tool_response",
            "output",
            "stdout",
            "structuredContent",
            "data",
            "results",
        ):
            if key in value:
                yield from job_ids(value[key])


def handle(payload, dispatch):
    session_id = payload.get("session_id")
    if not isinstance(session_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,160}", session_id):
        return {}
    event = payload.get("hook_event_name")
    name = payload.get("tool_name", "")
    args = payload.get("tool_input") or {}
    is_browser = browser_operation(name, args)
    if event in ("PreToolUse", "PostToolUse") and not is_browser:
        return {}
    marker = marker_dir() / session_id
    native_enabled = os.environ.get("EP_NATIVE_TAB_TRACKING") == "1"
    if native_enabled and event == "PreToolUse" and is_browser:
        reason = opening_guard(name, args, session_id)
        if reason:
            return {"decision": "block", "reason": reason}
        if (
            name.endswith("browser_job_start")
            or "browser_job_start" in json.dumps(args)
            or ("chrome_profile_state.py" in json.dumps(args) and "--open" in json.dumps(args))
        ):
            status = dispatch({"action": "browser_open_preflight", "session_id": session_id})
            if status and status.get("maintenance"):
                return {
                    "decision": "block",
                    "reason": "Chrome's full shutdown test has a brief maintenance reservation. Existing browser steps may finish; new browser opens resume when the test releases it.",
                }
        marker.touch(mode=0o600)
    if native_enabled and event == "PostToolUse" and is_browser:
        response = payload.get("tool_response") or {}
        failed = bool(payload.get("tool_error")) or (
            isinstance(response, dict)
            and (
                response.get("isError") or response.get("is_error") or response.get("exit_code", 0)
            )
        )
        dispatch(
            {
                "action": "finish_native_session" if failed else "observe_tabs",
                "session_id": session_id,
            }
        )
    if event == "PreToolUse" and name.endswith("browser_job_start"):
        marker.touch(mode=0o600)
        rewrite = {
            "hookEventName": "PreToolUse",
            "updatedInput": {**args, "owner_session_id": session_id},
        }
        # Codex supplies both unprefixed plugin variables and requires an allow
        # decision alongside the input rewrite.
        if os.environ.get("PLUGIN_ROOT") and os.environ.get("PLUGIN_DATA"):
            rewrite["permissionDecision"] = "allow"
        return {"hookSpecificOutput": rewrite}
    if event == "PostToolUse" and name.endswith("browser_job_start"):
        # Wrapper output and lookup arguments can contain historical or peer
        # IDs. Only the creation event (or the route itself) establishes ownership.
        ids = set(job_ids(payload.get("tool_response")))
        if ids:
            bound = False
            for job_id in ids:
                # A failed bind must never block the browser call itself.
                try:
                    dispatch({"action": "bind", "session_id": session_id, "job_id": job_id})
                    bound = True
                except Exception:
                    pass
            if bound:
                marker.touch(mode=0o600)
    elif event in ("Stop", "SessionEnd", "Interrupt") and marker.exists():
        # Sessions that never started a browser job never reach the M2, so an
        # unreachable browser host cannot hold up ordinary turns.
        report = dispatch({"action": "finish_session", "session_id": session_id, "event": event})
        # The receipt is written before the marker goes, so a session that
        # opened browser jobs always leaves either a marker or a receipt.
        write_receipt(session_id, event, report)
        marker.unlink(missing_ok=True)
        unresolved = sorted(
            x["job_id"]
            for x in (report if isinstance(report, list) else [])
            if isinstance(x, dict) and x.get("status") == "failed_no_artifacts_by_census"
        )
        generations = sorted(
            x["job_id"]
            for x in (report if isinstance(report, list) else [])
            if isinstance(x, dict) and x.get("status") == "failed_no_artifacts_by_generation"
        )
        messages = []
        if unresolved:
            # Not clean: these receipts stay failed. They only stop blocking.
            messages.append(
                "Browser jobs "
                + ", ".join(unresolved)
                + " failed, no artifacts by census. Receipts remain failed, not finished."
            )
        if generations:
            messages.append(
                "Browser jobs "
                + ", ".join(generations)
                + " failed, old browser generation gone. No browser close issued. "
                + "Receipts remain failed, not finished."
            )
        if messages:
            return {"systemMessage": " ".join(messages)}
    return {}


def receipt_dir():
    path = Path(
        os.environ.get(
            "EP_BROWSER_LIFECYCLE_RECEIPTS", "~/.cache/expert-partners/browser-lifecycle-receipts"
        )
    ).expanduser()
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def write_receipt(session_id, event, report):
    rows = [x for x in (report if isinstance(report, list) else []) if isinstance(x, dict)]
    receipt = {
        "session_id": session_id,
        "event": event,
        "at": time.time(),
        "queued": isinstance(report, dict) and bool(report.get("queued")),
        "closed": sorted(
            x["job_id"] for x in rows if x.get("status") in ("finished", "native_ui_closed")
        ),
        "other": sorted(
            (x["job_id"], x["status"])
            for x in rows
            if x.get("status") not in ("finished", "native_ui_closed")
        ),
    }
    path = receipt_dir() / (session_id + ".json")
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(receipt))
    os.chmod(temporary, 0o600)
    os.replace(temporary, path)
    return receipt


def cleanup_line(session_id):
    """Browser part of the session-wrap Cleanup done line, from evidence only."""
    if (marker_dir() / session_id).exists():
        return "browser cleanup NOT done, this session still owns browser jobs"
    try:
        receipt = json.loads((receipt_dir() / (session_id + ".json")).read_text())
    except (OSError, ValueError):
        return "browser windows closed: none opened"
    if receipt.get("queued"):
        return "browser windows: close queued at " + receipt["event"]
    text = "browser windows closed: " + str(len(receipt.get("closed", [])))
    if receipt.get("other"):
        text += ", held " + ", ".join(job + " " + status for job, status in receipt["other"])
    return text


def marker_dir():
    path = Path(
        os.environ.get(
            "EP_BROWSER_LIFECYCLE_SESSIONS", "~/.cache/expert-partners/browser-lifecycle-sessions"
        )
    ).expanduser()
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def dispatch(request):
    path = Path(
        os.environ.get(
            "EP_BROWSER_LIFECYCLE_CONFIG", "~/.config/expert-partners/browser-jobs/lifecycle.json"
        )
    ).expanduser()
    settings = json.loads(path.read_text())
    command = settings["command"]
    if not isinstance(command, list) or not command or not all(isinstance(x, str) for x in command):
        raise ValueError("invalid_lifecycle_command")
    # The M4 config uses ssh with a single quoted remote command. No browser
    # executable runs on the caller and no hook payload is put into shell code.
    if settings.get("ssh_target"):
        command = [
            "/usr/bin/ssh",
            "-T",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=8",
            settings["ssh_target"],
            shlex.join(command),
        ]
    result = subprocess.run(
        command, input=json.dumps(request), text=True, capture_output=True, timeout=150
    )
    if result.returncode:
        raise RuntimeError("browser_cleanup_incomplete")
    try:
        return json.loads(result.stdout)
    except ValueError:
        return None


def main():
    if sys.argv[1:2] == ["--cleanup-line"]:
        session_id = sys.argv[2] if len(sys.argv) > 2 else os.environ.get("FACTORY_SESSION_ID", "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,160}", session_id):
            print("session id required", file=sys.stderr)
            return 2
        print(cleanup_line(session_id))
        return 0
    payload = {}
    try:
        # The host sends one JSON event. Truncating a large API or browser
        # response before decoding misreports a parse error as failed cleanup.
        payload = json.load(sys.stdin)
        result = handle(payload, dispatch)
        if result.get("decision") == "block" and payload.get("hook_event_name") == "PreToolUse":
            print(result["reason"], file=sys.stderr)
            return 2
        print(json.dumps(result))
        return 0
    except Exception:
        if text_only_observation(payload):
            # Words in a command or file are not an owned browser. Say nothing.
            return 0
        # Do not echo tool input, command argv or remote output.
        message = "Owned browser window cleanup incomplete. Preserve unknown and active jobs; reconcile this session's exact receipts before reporting clean."
        if payload.get("hook_event_name") == "Stop" and not payload.get("stop_hook_active"):
            print(json.dumps({"decision": "block", "reason": message}))
        elif payload.get("hook_event_name") == "Stop":
            # A second block would loop the turn; the nightly sweep retries.
            print(json.dumps({"systemMessage": message}))
            return 0
        else:
            print(message, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
