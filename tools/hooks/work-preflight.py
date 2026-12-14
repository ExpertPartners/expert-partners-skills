#!/usr/bin/env python3
"""Host backstop using a private derived view of the existing owning records.

The shared Factory connector enforces structured dispatch. This hook also stops
recognized source searches and duplicate commissions before local tool execution.
Arbitrary semantic equivalents and vendor web tools without hooks remain unverified.
"""

import json
import importlib.util
import os
from pathlib import Path
import re
import signal
import sys

# A Factory outage must never hold up work. Hard 5 second budget, then allow.
LIVE_DEADLINE_SECONDS = 5
UNAVAILABLE_CONTEXT = (
    "Preflight unavailable, proceed and route new builds through the existing owner."
)


class LiveDeadline(Exception):
    pass


def _on_deadline(signum, frame):
    raise LiveDeadline()


# Writing a file or patch authors content; it never searches or commissions,
# so naming a closed capability inside a requirements draft cannot reopen it.
AUTHORING_TOOLS = {
    "ApplyPatch",
    "apply_patch",
    "Edit",
    "MultiEdit",
    "Create",
    "Write",
    "NotebookEdit",
    "str_replace_editor",
}
# A searched-for "source" is a recovery object, except in citation forms:
# "Source: Decision Log" or "find the source of each objection".
# A fetch or filesystem lookup only runs from command position: line start,
# after a shell separator or opening quote, or after a wrapper. The same names
# inside a quoted instruction ("do not search it with firecrawl") are prose.
_CMD_POS = (
    r"(?:^|[;&|`(\"']|\$\(|\b(?:xargs|sudo|exec|command|env)\s+|/(?:usr/)?(?:local/)?s?bin/)\s*"
)
SHELL_LOOKUP = re.compile(
    _CMD_POS + r"(?:(?:curl|wget|yt-dlp|firecrawl)\b"
    r"|(?:find|locate|mdfind)\b(?!\s+(?:the|a|an|each|every|its|their|this|that|out|owner)\b))",
    re.M,
)
# Keys that carry an executed shell or program body. A Bash "description" is
# prose about the command and never runs.
SHELL_KEYS = ("command", "cmd", "script", "code")


def _shell_segments(ti):
    parts = []
    for key in SHELL_KEYS:
        value = ti.get(key)
        if isinstance(value, list):
            value = " ".join(str(part) for part in value)
        if isinstance(value, str):
            parts.append(value)
    # Raw strings, so a real newline separates commands; JSON escaping would hide it.
    return [s for s in re.split(r"[;&|\n]+", "\n".join(parts).lower()) if s.strip()]


# Keep in step with RECOVERY_OBJECT in work-preflight-context.py.
RECOVERY_OBJECT = (
    r"(?:original|video|homework|replay|recording|capstone|build 101|"
    r"sources?(?!:|\s+(?:of|for)\s+(?:each|every|all|any)\b)(?:\s+code)?)"
)


# A Script is authoring only when, outside its data (input blocks and string
# literals), every call is a file write, a file read or plain output. Any other
# call, a computed or bracketed call, or template interpolation keeps the whole
# body judged.
SCRIPT_READS = {"Read", "Grep", "Glob", "LS", "TodoWrite"}
SCRIPT_PLAIN = {"text", "JSON.stringify", "String", "Promise.all", "Promise.allSettled"}
SCRIPT_SYNTAX = {"if", "for", "while", "switch", "catch", "return", "await", "function"}
SCRIPT_INPUT = re.compile(r"^// @input: \w+ <<'(\w+)'\n.*?^\1$", re.M | re.S)
SCRIPT_STRING = re.compile(r"'(?:\\.|[^'\\\n])*'|\"(?:\\.|[^\"\\\n])*\"|`(?:\\.|[^`\\])*`")
SCRIPT_CALL = re.compile(r"([A-Za-z_$][\w$]*(?:\s*\.\s*[A-Za-z_$][\w$]*)*|[\])])\s*\(")


def _script_authoring(tool, ti):
    body = ti.get("script") if tool == "Script" else None
    if not isinstance(body, str):
        return False
    code = SCRIPT_INPUT.sub("", body)
    if any("${" in m for m in SCRIPT_STRING.findall(code)):
        return False
    code = SCRIPT_STRING.sub("''", code)
    calls = [re.sub(r"\s+", "", c) for c in SCRIPT_CALL.findall(code)]
    tools = [c[len("tools.") :] for c in calls if c.startswith("tools.")]
    return (
        any(t in AUTHORING_TOOLS for t in tools)
        and all(t in AUTHORING_TOOLS or t in SCRIPT_READS for t in tools)
        and all(c.startswith("tools.") or c in SCRIPT_PLAIN or c in SCRIPT_SYNTAX for c in calls)
    )


def _authoring(tool, ti):
    if tool in AUTHORING_TOOLS or _script_authoring(tool, ti):
        return True
    command = ti.get("command") or ti.get("cmd")
    if isinstance(command, list):
        command = " ".join(str(part) for part in command)
    return isinstance(command, str) and _plain_apply_patch(command)


def _plain_apply_patch(command):
    # Only a lone apply_patch is authoring; anything chained after it still runs
    # through every policy check.
    lines = command.strip().split("\n")
    head = re.fullmatch(r"apply_patch\s*<<-?\s*(['\"]?)(\w+)\1", lines[0].strip())
    if head:
        tag = head.group(2)
        end = next((i for i, line in enumerate(lines[1:], 1) if line.strip() == tag), None)
        return end is not None and all(not line.strip() for line in lines[end + 1 :])
    return len(lines) == 1 and bool(
        re.fullmatch(r"apply_patch(?:\s+[^;&|`$()<>]*)?", lines[0].strip())
    )


# Typing into a page usually stages a message or draft, judged like a message
# body. A search field, or a short single-line entry that could be a query,
# keeps search semantics.
BROWSER_ENTRY = re.compile(r"browser_(?:type|fill_form)$", re.I)
SEARCH_FIELD = re.compile(r"search|find|query|filter|look ?up", re.I)


def _browser_message(tool, ti):
    if not BROWSER_ENTRY.search(tool):
        return False
    fields = ti.get("fields") if isinstance(ti.get("fields"), list) else []
    labels = [ti.get("element"), ti.get("target")] + [
        f.get(k) for f in fields if isinstance(f, dict) for k in ("name", "element", "target")
    ]
    if any(isinstance(label, str) and SEARCH_FIELD.search(label) for label in labels):
        return False
    texts = [ti.get("text")] + [f.get("value") for f in fields if isinstance(f, dict)]
    return any(isinstance(t, str) and ("\n" in t.strip() or len(t) > 200) for t in texts)


def check(policy, data):
    ti = data.get("tool_input") or {}
    if isinstance(ti, str):
        ti = {"code": ti}
    if _authoring(data.get("tool_name", ""), ti):
        return None
    intent = ti.get("workIntent") or ti.get("work_intent")
    target = ti.get("sessionId")
    tool = data.get("tool_name", "")
    payload = json.dumps(ti, ensure_ascii=False).lower()
    search_tool = bool(
        re.search(r"search|firecrawl|web__run|browser|list_files", tool, re.I)
        or re.search(r"(?:__|\.)list_files|firecrawl|web__run", payload)
    )
    shell = tool in {
        "Bash",
        "Execute",
        "exec_command",
        "shell",
        "local_shell",
        "container.exec",
        "Script",
        "functions.exec",
        "exec",
        "shell_command",
    }
    commissioning = bool(
        re.search(
            r"post_message|create_session|start_and_watch|SendMessage|CreateTask|TaskCreate|create_task",
            tool,
            re.I,
        )
    )
    browser_message = _browser_message(tool, ti)
    task_creation = bool(re.search(r"CreateTask|TaskCreate|create_task", tool, re.I))
    authority = policy.get("source", {}).get("decisionAuthority", {})
    authority_unverified = authority.get("status") != "verified"
    fallback = {
        "id": (intent or {}).get("capabilityId", "unreconciled"),
        "ownerSession": "",
        "decisionUrl": policy.get("source", {}).get("url", ""),
    }
    if intent:
        normalize = lambda value: re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()
        direct = next((i for i in policy["items"] if i["id"] == intent.get("capabilityId")), None)
        outcome = normalize(intent.get("outcome", ""))
        matches = [
            i
            for i in policy["items"]
            if outcome and any(normalize(a) == outcome for a in [i["id"]] + i["aliases"])
        ]
        action = intent.get("action")
        if action in ("source_search", "replacement_build", "continue"):
            if len(matches) > 1:
                return "AMBIGUOUS_CAPABILITY_OUTCOME", fallback
            if direct and matches and matches[0]["id"] != direct["id"]:
                return "CAPABILITY_OUTCOME_CONFLICT", matches[0]
            resolved = direct or (matches[0] if matches else None)
            if not resolved:
                # Work that is not on the Gap Build List is not a duplicate risk the list can judge.
                # Continuing it in an existing session passes; new builds and searches still reconcile first.
                if action != "continue":
                    return "RECONCILE_FIRST", fallback
            if action == "source_search":
                if resolved["sourceRecovery"] == "closed":
                    return "SOURCE_RECOVERY_CLOSED", resolved
                if authority_unverified or resolved["sourceRecovery"] == "unverified":
                    return "SOURCE_AUTHORITY_UNVERIFIED", resolved
                return "EXISTING_SEARCH_OWNER", resolved
            if action == "replacement_build":
                return "CAPABILITY_EXISTS" if resolved[
                    "installed"
                ] else "EXISTING_BUILD_OWNER", resolved
            if (
                action == "continue"
                and resolved
                and not (resolved["replacementApproved"] and target == resolved["ownerSession"])
            ):
                return "EXISTING_OWNER_CONTINUATION", resolved
    # Folder-scoped reads inspect existing work; unscoped name searches can
    # otherwise reopen closed recovery before any dispatch guard is reached.
    scoped_listing = bool("list_files" in tool and re.search(r"\bin parents\b", payload))
    if data.get("closedSearches") and search_tool and not scoped_listing:
        target = next((i for i in policy["items"] if i["id"] in data["closedSearches"]), None)
        if target:
            return "SOURCE_RECOVERY_CLOSED" if target[
                "sourceRecovery"
            ] == "closed" else "SOURCE_AUTHORITY_UNVERIFIED", target
    # Reclassified only after the session's closed-search gate, so a session that
    # asked for a closed hunt still refuses every typed browser entry.
    if browser_message:
        search_tool, commissioning = False, True
    form_values = [
        f["value"]
        for f in ti.get("fields") or []
        if isinstance(f, dict) and isinstance(f.get("value"), str)
    ]
    for item in policy["items"]:
        matched = any(a.lower() in payload for a in [item["id"]] + item["aliases"])
        if not matched:
            continue
        # A URL splits into fake sentences at "." and "?", so a lookup is bound to
        # the alias within one shell command segment instead.
        names = [a.lower() for a in [item["id"]] + item["aliases"]]
        if (
            shell
            and (item["sourceRecovery"] in ("closed", "unverified") or authority_unverified)
            and any(
                SHELL_LOOKUP.search(segment) and any(n in segment for n in names)
                for segment in _shell_segments(ti)
            )
        ):
            return "SOURCE_RECOVERY_CLOSED" if item[
                "sourceRecovery"
            ] == "closed" else "SOURCE_AUTHORITY_UNVERIFIED", item
        # Negative instructions/receipts are inspection, not a positive commission.
        sentences = re.split(
            r"[.!?\n;#]+|\b(?:and|but|then)\s+(?=(?:do not|don\x27t|never|stop|search|hunt|recover|find|locate|build(?!\s+101\b)|commission|rebuild|create|implement)\b)",
            "\n".join(
                str(ti[k])
                for k in (
                    "text",
                    "command",
                    "cmd",
                    "query",
                    "title",
                    "subject",
                    "activeForm",
                    "notes",
                    "description",
                    "prompt",
                    "message",
                    "script",
                    "code",
                )
                if isinstance(ti.get(k), str)
            )
            + "".join("\n" + v for v in form_values)
            or payload,
        )
        # A native task is one assignment: its title may name the capability
        # while notes carry the action. Negative references do not bind it.
        # A submitted form is one message the same way.
        task_context = (task_creation or (browser_message and bool(form_values))) and any(
            a.lower() in clause.lower()
            and not re.search(
                r"\b(do not|don't|never|stop|without|no)\b", clause.lower().split(a.lower(), 1)[0]
            )
            for clause in sentences
            for a in [item["id"]] + item["aliases"]
        )
        for sentence in sentences:
            lower = sentence.lower()
            if not task_context and not any(
                a.lower() in lower for a in [item["id"]] + item["aliases"]
            ):
                continue
            if re.search(
                r"\b(?:do not|don't|never|stop)\s+(?:\w+\s+){0,2}(?:search|hunt|recover|find|locate|build|commission|rebuild|create|implement)\b|^\s*(?:no|closed|rejected)\b|(?:^|[\"'`(]\s*)(?:closed|rejected):",
                lower,
            ):
                continue
            if commissioning and re.search(
                r"\b(search|hunt|recover|find|locate)\b.{0,140}\b(?:"
                + RECOVERY_OBJECT
                + r"|prompt)\b",
                lower,
            ):
                code = (
                    "SOURCE_RECOVERY_CLOSED"
                    if item["sourceRecovery"] == "closed"
                    else "SOURCE_AUTHORITY_UNVERIFIED"
                    if authority_unverified or item["sourceRecovery"] == "unverified"
                    else "EXISTING_SEARCH_OWNER"
                )
                return code, item
            if (item["sourceRecovery"] in ("closed", "unverified") or authority_unverified) and (
                (
                    search_tool
                    or commissioning
                    and re.search(
                        r"\b(search|hunt|recover|find|locate)\b.{0,140}\b"
                        + RECOVERY_OBJECT
                        + r"\b",
                        lower,
                    )
                )
                and not scoped_listing
                or shell
                and (
                    # Lookups were bound per command segment above; a prose verb in a
                    # shell payload (a quoted handoff, a message body) needs a recovery
                    # object, as it does in a message, so citation forms pass.
                    re.search(
                        r"\b(search|hunt|recover|find|locate)\b.{0,140}\b"
                        + RECOVERY_OBJECT
                        + r"\b",
                        lower,
                    )
                )
            ):
                return "SOURCE_RECOVERY_CLOSED" if item[
                    "sourceRecovery"
                ] == "closed" else "SOURCE_AUTHORITY_UNVERIFIED", item
            if commissioning and re.search(
                r"^\s*(?:please\s+)?(?:build(?!\s+101\b)|commission|rebuild|create|implement)\b|"
                r"\b(?:please|you must|need you to|want you to|your task is to)\s+"
                r"(?:build(?!\s+101\b)|commission|rebuild|create|implement)\b",
                lower,
            ):
                return "CAPABILITY_EXISTS" if item["installed"] else "EXISTING_BUILD_OWNER", item
    return None


def main():
    try:
        data = json.load(sys.stdin)
        if not isinstance(data, dict):
            raise ValueError("invalid hook event")
        path = Path.home() / ".config/expert-partners/work-preflight-policy.json"
        client_path = path.with_name("work-preflight-client.json")
        name = data.get("tool_name", "")
        # These MCP calls manage one window. They cannot search, commission
        # work or dispatch a message. Never classify arbitrary input text here.
        if re.fullmatch(
            r"(?:mcp__)?playwright[-_](?:ember|allison|don)__browser_job_(?:start|status|finish)",
            name,
        ):
            return 0
        serialized = json.dumps(data.get("tool_input", {}))
        critical = re.search(
            r"search|firecrawl|web__run|browser|list_files|post_message|create_session|start_and_watch|SendMessage|CreateTask|TaskCreate|create_task|\bfind\b|\blocate\b|\brecover\b|\bhunt\b",
            name + serialized,
            re.I,
        )
        if client_path.exists() and critical:
            spec = importlib.util.spec_from_file_location(
                "work_client", Path(__file__).with_name("work-policy-client.py")
            )
            client = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(client)
            # Fail open when the live owner is down. Only a live answer can block.
            try:
                signal.signal(signal.SIGALRM, _on_deadline)
                signal.alarm(LIVE_DEADLINE_SECONDS)
                try:
                    policy = client.refresh()
                finally:
                    signal.alarm(0)
            except Exception:
                print(
                    json.dumps(
                        {
                            "hookSpecificOutput": {
                                "hookEventName": "PreToolUse",
                                "additionalContext": UNAVAILABLE_CONTEXT,
                            }
                        }
                    )
                )
                return 0
            state_path = client.session_state_path(data)
            if state_path and state_path.exists():
                data.update(json.loads(state_path.read_text()))
        else:
            policy = json.loads(path.read_text())
        if policy.get("version") != 1 or not isinstance(policy.get("items"), list):
            raise ValueError("invalid derived policy")
        result = check(policy, data)
        if result:
            code, item = result
            print(
                json.dumps(
                    {
                        "code": code,
                        "capabilityId": item["id"],
                        "ownerSession": item["ownerSession"],
                        "decisionUrl": item["decisionUrl"],
                        "instruction": "Use the existing owner. Source closure is separate from implementation and testing.",
                    }
                ),
                file=sys.stderr,
            )
            return 2
        return 0
    except Exception:
        print(
            "Work preflight could not read its owning-record projection. Restore it before executing work.",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    sys.exit(main())
