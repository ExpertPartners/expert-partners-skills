#!/usr/bin/env python3
"""Bounded native save validation, not an arbitrary-code or API security boundary."""

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shlex
import sqlite3
import stat
import sys
from contextlib import closing

SKILLS = {"document-formatting-standard", "deliverable-link"}
LOCAL_ROOT = Path(__file__).resolve().parents[1]
FORMATTER_PATH = Path("skills/document-formatting-standard/scripts/format_native_doc.py")
MARKER = "NATIVE_DOC_VERIFIED "
NATIVE_MARKER = "NATIVE_DOC_CANDIDATE "
FACTORY_HOST = object()
SKILL_FILE_LIMIT = 256 * 1024


def text_content(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(text_content(x) for x in content)
    if isinstance(content, dict):
        return text_content(content.get("text", content.get("content", "")))
    return ""


def visible_progress(item):
    """A host-rendered progress note is visible prose even though it is stored as thinking."""
    return (
        isinstance(item, dict)
        and item.get("type") == "thinking"
        and item.get("progressUpdate") is True
        and isinstance(item.get("thinking"), str)
        and bool(item["thinking"].strip())
    )


def displayed_progress(row, content):
    """Claude Code marks the row, not the block, when it shows thinking as progress updates."""
    if row.get("thinkingDisplay") != "updates":
        return content
    return [
        {**item, "progressUpdate": True}
        if isinstance(item, dict)
        and item.get("type") == "thinking"
        and isinstance(item.get("thinking"), str)
        else item
        for item in content
    ]


def native_operation(name, value):
    """Normalize direct Codex shell tools, never an orchestrator's JavaScript."""
    if isinstance(value, dict):
        if name in ("exec_command", "functions.exec_command") and isinstance(value.get("cmd"), str):
            return "Bash", {"command": value["cmd"]}
        if name in ("shell_command", "functions.shell_command") and isinstance(
            value.get("command"), str
        ):
            return "Bash", value
    return name, value


def codex_message(payload):
    """Read native journal facts without executing or interpreting tool code."""
    if not isinstance(payload, dict):
        raise ValueError("Invalid Codex response item")
    kind = payload.get("type")
    if kind in ("reasoning", "additional_tools", "configuration_update"):
        # Host notices: hidden reasoning, the tool list, and a harness-authored
        # configuration change carry no evidence of a request, a tool or an announcement.
        return None
    if kind == "message":
        role = payload.get("role")
        if role in ("system", "developer"):
            return None
        if payload.get("channel") in ("analysis", "commentary_hidden"):
            return None
        if role not in ("user", "assistant") or not isinstance(payload.get("content"), list):
            raise ValueError("Invalid Codex message")
        content = []
        for block in payload["content"]:
            if not isinstance(block, dict):
                raise ValueError("Invalid Codex content block")
            if block.get("type") in ("input_text", "output_text", "text") and isinstance(
                block.get("text"), str
            ):
                content.append({"type": "text", "text": block["text"]})
            elif block.get("type") in ("input_image", "output_image"):
                content.append({"type": "image"})
            else:
                raise ValueError("Unsupported Codex content block")
        if not content:
            return None
        # These are host notifications, not a new user request that clears writes.
        if role == "user" and all(
            block["type"] == "text"
            and re.fullmatch(
                r"\s*<(hook_prompt|environment_context)\b[^>]*>[\s\S]*</\1>\s*",
                block["text"],
            )
            for block in content
        ):
            return None
        return {"role": role, "content": content}
    if kind in ("function_call", "custom_tool_call"):
        name, call_id = payload.get("name"), payload.get("call_id")
        if not all(isinstance(value, str) and value for value in (name, call_id)):
            raise ValueError("Invalid Codex tool call")
        if kind == "function_call":
            arguments = payload.get("arguments")
            value = json.loads(arguments) if isinstance(arguments, str) else arguments
            if not isinstance(value, dict):
                raise ValueError("Invalid Codex function arguments")
            name, value = native_operation(name, value)
        else:
            raw = payload.get("input")
            if not isinstance(raw, str):
                raise ValueError("Invalid Codex custom tool input")
            # In particular, exec is an opaque JS orchestrator, not Bash or Skill.
            value = {"script": raw}
        return {
            "role": "assistant",
            "content": [{"type": "tool_use", "id": call_id, "name": name, "input": value}],
        }
    if kind in ("function_call_output", "custom_tool_call_output"):
        call_id, output = payload.get("call_id"), payload.get("output")
        # Cross-chat notifications can have a name/namespace but no paired call.
        # They cannot establish an executed tool or a native save receipt.
        if not isinstance(call_id, str) or not call_id:
            return None
        if not isinstance(output, (str, list, dict)):
            raise ValueError("Invalid Codex tool output")
        return {
            "role": "user",
            "content": [{"type": "tool_result", "tool_use_id": call_id, "content": output}],
        }
    raise ValueError("Unsupported Codex response item")


CODEX_HOST = object()


def codex_event_messages(payload):
    """A Codex host records its own executed facts as completed items: every shell
    command and composed MCP call with its output. Those events are journal evidence
    the way a Skill-tool host's tool calls are; the orchestrator's JavaScript stays
    opaque, and these events never execute or interpret any code."""
    if not isinstance(payload, dict) or payload.get("type") != "item_completed":
        return []
    item = payload.get("item")
    if not isinstance(item, dict):
        return []
    call_id, status = item.get("id"), item.get("status")
    if not isinstance(call_id, str) or not call_id or not isinstance(status, str):
        return []
    failed = status != "completed"
    if item.get("type") == "CommandExecution":
        command, output = item.get("command"), item.get("aggregated_output")
        if (
            not isinstance(command, list)
            or len(command) != 3
            or command[0] not in ("/bin/zsh", "/bin/bash", "/bin/sh")
            or command[1] not in ("-c", "-lc")
            or not all(isinstance(part, str) and part for part in command)
            or not isinstance(output, str)
        ):
            return []
        failed = failed or type(item.get("exit_code")) is not int or item["exit_code"] != 0
        # An in-memory token cannot be supplied in serialized tool arguments.
        name, value = "Bash", {"command": command[2], "codex_host": CODEX_HOST}
    elif item.get("type") == "McpToolCall":
        server, tool = item.get("server"), item.get("tool")
        arguments, result = item.get("arguments"), item.get("result")
        if (
            not isinstance(server, str)
            or not server
            or not isinstance(tool, str)
            or not tool
            or not isinstance(arguments, dict)
            or not isinstance(result, dict)
        ):
            return []
        name = "mcp__" + re.sub(r"\W", "_", server) + "__" + re.sub(r"\W", "_", tool)
        value, output = arguments, result
        failed = failed or bool(result.get("isError") or result.get("is_error"))
    else:
        return []
    return [
        {
            "role": "assistant",
            "content": [{"type": "tool_use", "id": call_id, "name": name, "input": value}],
        },
        {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": call_id,
                    "content": output,
                    "is_error": failed,
                }
            ],
        },
    ]


def records(path):
    result = []
    codex = False
    factory = False
    codex_calls = set()
    codex_completed = set()
    with Path(path).open() as source:
        for index, line in enumerate(source):
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError("Invalid transcript record")
            if index == 0 and row.get("type") == "session_start":
                factory = row.get("version") == 2 and all(
                    isinstance(row.get(key), str) and row[key] for key in ("id", "hostId", "cwd")
                )
            if row.get("type") == "session_meta":
                meta = row.get("payload")
                if (
                    not isinstance(meta, dict)
                    or not all(
                        isinstance(meta.get(key), str) and meta[key]
                        for key in ("id", "originator", "cli_version")
                    )
                    or not meta["originator"].lower().startswith("codex")
                ):
                    raise ValueError("Invalid Codex session metadata")
                codex = True
                continue
            if row.get("type") == "response_item":
                if not codex:
                    raise ValueError("Codex response item has no session metadata")
                message = codex_message(row.get("payload"))
                if message is None:
                    continue
                block = message["content"][0]
                if block["type"] == "tool_use":
                    if block["id"] in codex_calls:
                        raise ValueError("Duplicate Codex tool call")
                    codex_calls.add(block["id"])
                elif block["type"] == "tool_result":
                    call_id = block["tool_use_id"]
                    if call_id not in codex_calls or call_id in codex_completed:
                        continue
                    codex_completed.add(call_id)
            elif row.get("type") == "event_msg":
                # Completed host items are Codex journal facts, read only after session
                # metadata establishes the journal; other event kinds stay unread.
                if codex:
                    result.extend(codex_event_messages(row.get("payload")))
                continue
            elif row.get("type") == "api-request-blob":
                # Claude desktop logs a copy of each API request; the events it repeats
                # are already rows of their own, and its hook text is not a user request.
                continue
            elif row.get("rowSource") == "hook" or row.get("hookText") is True:
                # Claude Code stores Stop hook feedback as a user row. It is host output,
                # not a new request that clears the turn's announcement and writes.
                continue
            elif "message" in row:
                message = row["message"]
            else:
                if row.get("type") == "message":
                    raise ValueError("Missing transcript message")
                continue
            if not isinstance(message, dict):
                raise ValueError("Invalid transcript message")
            # Hook context is not a user request or assistant announcement.
            if message.get("hookEventName") or str(row.get("id", "")).startswith("hook-context-"):
                continue
            if message.get("role") in ("system", "developer"):
                continue
            if message.get("role") not in ("user", "assistant"):
                raise ValueError("Unsupported transcript role")
            content = message.get("content")
            if isinstance(content, str):
                content = [{"type": "text", "text": content}]
            if not isinstance(content, list) or not content:
                raise ValueError("Invalid transcript content")
            content = displayed_progress(row, content)
            meaningful = False
            for item in content:
                if not isinstance(item, dict):
                    raise ValueError("Invalid transcript block")
                kind = item.get("type")
                if kind == "text":
                    if not isinstance(item.get("text"), str):
                        raise ValueError("Invalid transcript text")
                    meaningful |= bool(item["text"].strip())
                elif kind == "tool_use":
                    if not all(
                        isinstance(item.get(k), str) and item[k] for k in ("id", "name")
                    ) or not isinstance(item.get("input"), dict):
                        raise ValueError("Invalid transcript tool call")
                    meaningful = True
                elif kind == "tool_result":
                    if not isinstance(item.get("tool_use_id"), str) or not isinstance(
                        item.get("content"), (str, list, dict)
                    ):
                        raise ValueError("Invalid transcript tool result")
                    meaningful = True
                elif kind in ("image", "document"):
                    meaningful = True
                elif visible_progress(item):
                    meaningful = True
                elif kind not in ("thinking", "redacted_thinking"):
                    raise ValueError("Unsupported transcript block")
            if meaningful:
                message = {**message, "content": content}
                if factory and not codex and row.get("type") == "message":
                    message[FACTORY_HOST] = True
                if (
                    row.get("isMeta") is True
                    and message["role"] == "user"
                    and not any(x.get("type") == "tool_result" for x in content)
                ):
                    # Host-injected context (skill bodies, command caveats), not a user request.
                    message["visibility"] = "meta"
                result.append(message)
    return result


def through_pending_call(messages, event):
    """Evidence as of the pending call. A message that arrives while the call waits on this hook
    (for example orchestrator steering) cannot retract an announcement made before the call."""
    name, value = event.get("tool_name"), operation(event.get("tool_input") or {})
    wanted = event.get("tool_use_id")
    answered = {
        item.get("tool_use_id")
        for message in messages
        for item in message.get("content", [])
        if isinstance(item, dict) and item.get("type") == "tool_result"
    }
    by_id = by_input = None
    for index, message in enumerate(messages):
        if message.get("role") != "assistant":
            continue
        for item in message.get("content", []):
            # An answered call is an earlier run, never the call waiting on this hook.
            if (
                not isinstance(item, dict)
                or item.get("type") != "tool_use"
                or item.get("id") in answered
            ):
                continue
            if wanted and item.get("id") == wanted:
                by_id = index
            called, arguments = native_operation(item.get("name"), item.get("input"))
            if called == name and operation(arguments) == value:
                by_input = index
    found = by_id if by_id is not None else by_input
    return messages if found is None else messages[: found + 1]


def operation(value):
    return value.get("input") if isinstance(value.get("input"), dict) else value


def read_only_source_command(parts):
    if not parts:
        return False
    command = parts[0]
    executable = Path(command).name
    if "/" in command and command not in ("/bin/" + executable, "/usr/bin/" + executable):
        return False
    if executable in ("cat", "ls", "head", "tail", "wc", "stat"):
        return len(parts) > 1
    if executable == "rg":
        # A ripgrep preprocessor executes arbitrary code, unlike a search.
        return len(parts) > 1 and not any(x.startswith("--pre") for x in parts[1:])
    if executable == "sed":
        arguments = parts[1:]
        if arguments[:1] == ["-n"]:
            arguments = arguments[1:]
        return len(arguments) == 2 and bool(re.fullmatch(r"\d+(?:,\d+)?p", arguments[0]))
    if executable == "test":
        return len(parts) == 3 and parts[1] == "-f"
    return False


FORMATTER_NAME = FORMATTER_PATH.name
# Programs that only read or print their arguments: naming the formatter there runs nothing.
INERT_PROGRAMS = {
    "ls",
    "cat",
    "head",
    "tail",
    "wc",
    "stat",
    "test",
    "file",
    "du",
    "echo",
    "printf",
    "shasum",
    "sha1sum",
    "sha256sum",
    "md5",
    "md5sum",
    "cksum",
    "grep",
    "egrep",
    "fgrep",
    "rg",
    "diff",
    "cmp",
    "realpath",
    "readlink",
    "basename",
    "dirname",
    "gh",
    "git",
}
INTERPRETERS = re.compile(r"python(?:3(?:\.\d+)?)?|node|deno|bun|ruby|perl")
EXECUTORS = {"xargs", "eval", "exec", "source", ".", "parallel", "watch", "find", "fd"}
LOADER = re.compile(
    r"spec_from_file_location|SourceFileLoader|SourcelessFileLoader|runpy|import_module"
    r"|__import__|\bexec(?:file)?\s*\(|\beval\s*\(|\bcompile\s*\(|subprocess|os\.system"
    r"|os\.exec|os\.spawn|popen|sys\.path|child_process|require\s*\(|\bimport\s*\("
)
HEREDOC = re.compile(r"<<(-?)[ \t]*(['\"]?)([\w.-]+)\2")


def heredocs(command):
    """Separate shell text from here-document bodies, kept in operator order."""
    lines, shell, bodies, index = command.split("\n"), [], [], 0
    while index < len(lines):
        line = lines[index]
        shell.append(line)
        index += 1
        for dash, quote, tag in HEREDOC.findall(line.replace("<<<", "   ")):
            body = []
            while (
                index < len(lines) and (lines[index].lstrip("\t") if dash else lines[index]) != tag
            ):
                body.append(lines[index])
                index += 1
            index += 1
            bodies.append(("\n".join(body), bool(quote)))
    return "\n".join(shell), bodies


def unquoted_parentheses(text):
    quote, escaped = None, False
    for character in text:
        if escaped:
            escaped = False
        elif character == "\\" and quote != "'":
            escaped = True
        elif quote:
            if character == quote:
                quote = None
        elif character in ("'", '"'):
            quote = character
        elif character in "()":
            return True
    return False


def loads_formatter(code, shell, depth):
    if shell:
        return formatter_invocation(code, depth + 1)
    return bool(LOADER.search(code)) and runs_formatter("code", code)


def formatter_invocation(command, depth=0):
    """Whether a shell command runs or loads the formatter, not merely names it."""
    if FORMATTER_NAME not in command:
        return False
    if depth > 3:
        return True
    text, bodies = heredocs(command)
    if any(
        not quoted and FORMATTER_NAME in body and re.search(r"[$`]", body)
        for body, quoted in bodies
    ):
        return True
    if FORMATTER_NAME in text and (re.search(r"[$`]|[=<>]\(", text) or unquoted_parentheses(text)):
        return True
    try:
        lexer = shlex.shlex(text, posix=True, punctuation_chars=";&|<>\n")
        lexer.whitespace = " \t\r"
        lexer.whitespace_split = True
        parts = list(lexer)
    except ValueError:
        return True
    segments, segment = [], []
    for part in parts + [";"]:
        if re.fullmatch(r"[;&|\n]+", part):
            if segment:
                segments.append(segment)
            segment = []
        else:
            segment.append(part)
    pending = list(bodies)
    for words in segments:
        stdin, arguments, redirect = None, [], None
        for word in words:
            if redirect is not None:
                if redirect == "<<<":
                    stdin = word
                elif redirect.startswith("<<"):
                    stdin = pending.pop(0)[0] if pending else ""
                elif redirect.startswith("<") and FORMATTER_NAME in word:
                    stdin = FORMATTER
                redirect = None
            elif re.fullmatch(r"[<>&]+", word):
                redirect = word
            else:
                arguments.append(word)
        while arguments and (
            re.fullmatch(r"\w+=.*", arguments[0]) or Path(arguments[0]).name in PREFIXES
        ):
            arguments.pop(0)
        named = FORMATTER_NAME in " ".join(words)
        if not arguments:
            if named:
                return True
            continue
        program, rest = arguments[0], arguments[1:]
        executable = Path(program).name
        if executable == FORMATTER_NAME:
            return True
        if executable in EXECUTORS:
            return True
        shell = executable in SHELLS
        if shell or INTERPRETERS.fullmatch(executable):
            inline = None
            for index, argument in enumerate(rest):
                if argument in ("-c", "-e", "-E") and index + 1 < len(rest):
                    if loads_formatter(rest[index + 1], shell, depth):
                        return True
                    if FORMATTER_NAME in " ".join(rest[index + 2 :]):
                        return True
                    inline = True
                    break
                if argument == "-m":
                    if FORMATTER_NAME in " ".join(rest[index + 1 :]):
                        return True
                    inline = True
                    break
                if argument == "-":
                    break
                if argument.startswith("-"):
                    continue
                # A script receiving the formatter path may run it.
                if Path(argument).name == FORMATTER_NAME or FORMATTER_NAME in " ".join(rest):
                    return True
                inline = True
                break
            if inline:
                continue
            if stdin is None:
                # Code piped in from another program cannot be inspected here.
                return True
            if stdin == FORMATTER or loads_formatter(stdin, shell, depth):
                return True
            continue
        if not named:
            continue
        if "/" in program and program not in ("/bin/" + executable, "/usr/bin/" + executable):
            return True
        if executable == "sed":
            if not read_only_source_command(arguments):
                return True
            continue
        if executable == "rg" and any(x.startswith("--pre") for x in rest):
            return True
        if executable not in INERT_PROGRAMS:
            return True
    return False


def formatter_inspection(command):
    # Recognize literal read utilities, not code merely mentioning the helper.
    # Keep substitutions/redirections and every executable formatter guarded.
    if re.search(r"[$`\n]", command):
        return False
    # zsh's =(...) and executable glob qualifiers need no dollar sign or
    # redirection. Parentheses outside quotes are shell syntax, not filenames.
    quote, escaped = None, False
    for character in command:
        if escaped:
            escaped = False
        elif character == "\\" and quote != "'":
            escaped = True
        elif quote:
            if character == quote:
                quote = None
        elif character in ("'", '"'):
            quote = character
        elif character in "()":
            return False
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|<>")
        lexer.whitespace_split = True
        parts = list(lexer)
    except ValueError:
        return False
    if (
        len(parts) == 3
        and re.fullmatch(r"(?:.*/)?python3(?:\.\d+)?", parts[0])
        and Path(parts[1]).resolve() == Path(FORMATTER).resolve()
        and parts[2] == "--help"
    ):
        return True
    segments, segment = [], []
    for part in parts:
        if re.fullmatch(r"[;&|<>]+", part):
            if part not in (";", "|", "&&", "||") or not segment:
                return False
            segments.append(segment)
            segment = []
        else:
            segment.append(part)
    if not segment:
        return False
    segments.append(segment)
    return all(read_only_source_command(part) for part in segments)


def is_write(name, value):
    name, value = native_operation(name, value)
    value = operation(value)
    if name in ("Execute", "Bash"):
        command = value.get("command", "")
        if formatter_inspection(command) or verify_only_args(command):
            return False
        invocation = formatter_invocation(command)
        if (
            not invocation
            and not re.search(
                r"['\"]Content-Type['\"]\s*:\s*['\"](?:text/html|application/vnd\.google-apps\.document)",
                command,
                re.I,
            )
            and not re.search(r"https://docs\.googleapis\.com/v1/documents", command)
            and re.search(r"drive/v3/files.*uploadType=media", command)
            and re.search(
                r"['\"]Content-Type['\"]\s*:\s*['\"]application/json(?:[;\"'])", command, re.I
            )
        ):
            return False
        return bool(
            invocation
            or (
                (
                    re.search(r"https://docs\.googleapis\.com/v1/documents(?:/|\?|['\"])", command)
                    or (
                        re.search(r"drive/v3/files", command)
                        and re.search(
                            r"application/vnd\.google-apps\.document|text/html", command, re.I
                        )
                    )
                )
                and re.search(r"batchUpdate|['\"](?:POST|PATCH|PUT)['\"]", command)
            )
        )
    if re.search(r"google_api$", name, re.I):
        return value.get("method", "GET").upper() in ("POST", "PATCH", "PUT") and bool(
            re.match(r"https://docs\.googleapis\.com/v1/documents(?:/|\?|$)", value.get("url", ""))
        )
    if re.search(
        r"google.*(?:batch_update_document|create_document|update_document|update_doc)$|docs.*(?:batch_update|create_document)$",
        name,
        re.I,
    ):
        return True
    if re.search(r"google.*create_file$", name, re.I):
        mime = value.get("contentMimeType")
        return isinstance(mime, str) and mime.split(";", 1)[0].strip().lower() == (
            "application/vnd.google-apps.document"
        )
    if re.search(r"google.*(?:upload_file|update_file_content)$", name, re.I):
        mime = value.get("content_mime_type") or value.get("mime_type") or value.get("mimeType")
        meta = value.get("metadata", {})
        native = "application/vnd.google-apps.document"
        if isinstance(meta, dict) and meta.get("mimeType") == native:
            return True
        if isinstance(mime, str):
            return mime.split(";", 1)[0].strip().lower() in (native, "text/html")
        return isinstance(value.get("documentId"), str)
    return False


def response_ids(name, body):
    ids = set()
    drive = bool(re.search(r"google.*(?:upload_file|update_file_content|create_file)$", name, re.I))

    def walk(value, depth=0):
        if depth > 12:
            return
        if isinstance(value, str):
            try:
                walk(json.loads(value), depth + 1)
            except (ValueError, TypeError):
                if depth < 2:
                    for line in value.splitlines():
                        try:
                            walk(json.loads(line), depth + 1)
                        except (ValueError, TypeError):
                            pass
        elif isinstance(value, dict):
            if isinstance(value.get("status"), int) and not 200 <= value["status"] < 300:
                return
            for key in ("documentId", "id") if drive else ("documentId",):
                if isinstance(value.get(key), str) and re.fullmatch(r"[\w-]+", value[key]):
                    ids.add(value[key])
            for key in ("response", "result", "data", "file", "document", "content", "text"):
                if key in value:
                    walk(value[key], depth + 1)
        elif isinstance(value, list):
            for part in value:
                walk(part, depth + 1)

    walk(body)
    return ids


def definitive_failure(name, body):
    if not re.search(r"google_api$", name, re.I):
        return False
    try:
        result = json.loads(body)
    except (ValueError, TypeError):
        return False
    return isinstance(result, dict) and result.get("status") in (
        400,
        401,
        403,
        404,
        405,
        409,
        412,
        415,
        422,
        429,
    )


def request_ids(name, value):
    value = operation(value)
    if re.search(r"google.*(?:upload_file|update_file_content)$", name, re.I):
        target = value.get("file_id") or value.get("fileId")
    elif re.search(r"google_api$", name, re.I):
        match = re.fullmatch(
            r"https://docs\.googleapis\.com/v1/documents/([\w-]+)(?::batchUpdate)?(?:\?.*)?",
            value.get("url", ""),
        )
        target = match[1] if match else None
    elif re.search(
        r"google.*(?:batch_update_document|update_document|update_doc)$|docs.*batch_update$",
        name,
        re.I,
    ):
        target = value.get("document_id") or value.get("documentId")
    else:
        target = None
    return {target} if isinstance(target, str) and re.fullmatch(r"[\w-]+", target) else set()


# A Script's nested Execute result carries no "exit N" header; the host appends
# its real status as the final "[Process exited with code N]" line instead.
NESTED_EXIT = re.compile(r"\[Process exited with code ([^\]\n]*)\]\s*\Z")


def shell_success(name, body):
    if name != "Execute":
        return not bool(re.search(r"^exit [1-9]\d*\b", body))
    if re.search(r"^exit 0\b", body):
        return True
    trailer = NESTED_EXIT.search(body)
    return bool(trailer and trailer[1] == "0" and not re.match(r"exit \S", body))


NEGATION = r"(?:not|never|won['’]t|don['’]t|didn['’]t|doesn['’]t|isn['’]t|cannot|can['’]t)"


def write_targets(name, value):
    """Exact identifiers of what this write changes: formatter target, literal IDs or request IDs."""
    value = operation(value)
    if name in ("Execute", "Bash"):
        command = value.get("command", "")
        args = formatter_args(command)
        if args:
            return [args["--document-id"], args["--name"]]
        return sorted(
            token
            for token in set(re.findall(r"(?<![\w-])[A-Za-z0-9_-]{25,}(?![\w-])", command))
            if re.search(r"\d", token) and re.search(r"[A-Za-z]", token)
        )
    return sorted(request_ids(name, value))


def target_names(targets):
    """Each exact target, plus (title, exact name) for a tagged name's title without its tags."""
    names, titles = [], []
    for t in targets:
        if not isinstance(t, str):
            continue
        names.append(t)
        title = re.sub(r"^(?:\[[^\[\]\n]+\])+[ \t]*", "", t).strip()
        if title != t and len(title) >= 8:
            titles.append((title.casefold(), t.casefold()))
    return names, titles


def names_title(sentence, title, exact):
    """The untagged title binds only when every tagged mention of it is the exact target, so
    "[HQ][V1.0] Decision Log" never announces a write to "[HQ][V2.0] Decision Log"."""
    folded = sentence.casefold()
    if title not in folded:
        return False
    for tagged in re.finditer(r"((?:\[[^\[\]\n]+\])+)[ \t]*" + re.escape(title), folded):
        if tagged[0] != exact:
            return False
    return True


def outside_targets(sentence, names, titles):
    """The sentence with each exact target name and title removed, so a negation word that is
    part of the Doc's own name ("The Company That Never Stops Learning") is not read as prose
    declining the write."""
    for target in sorted(names + [title for title, _ in titles], key=len, reverse=True):
        if len(target) >= 8:
            sentence = re.sub(re.escape(target), " ", sentence, flags=re.I)
    return sentence


def names_target(text, targets):
    """Visible prose that names the exact write target announces that destination."""
    names, titles = target_names(targets)
    return any(
        (
            any(len(t) >= 8 and (t in sentence or t in sentence.casefold()) for t in names)
            or any(names_title(sentence, title, exact) for title, exact in titles)
        )
        and not re.search(rf"\b{NEGATION}\b", outside_targets(sentence, names, titles), re.I)
        for sentence in re.split(r"(?<=[.!?])\s+|\n+", text)
    )


# An exact versioned company document name, e.g. "[HQ][V1.0] Decision Log". Unversioned
# titles such as a Project name quoted inside the content do not resolve a destination.
DOCUMENT_NAME = re.compile(r"\[[^\[\]\n]+\](?:\[[^\[\]\n]+\])*\[V\d+(?:\.\d+)+\][ \t]+\S")
WRITE_VERB = re.compile(
    r"\b(?:save|saving|update|updating|file|filing|write|writing|add|adding|insert|inserting"
    r"|append|appending|record|recording)\b",
    re.I,
)


def names_document(text):
    """Prose that names the exact versioned destination Doc and the write going into it."""
    sentences = [
        s
        for s in re.split(r"(?<=[.!?])\s+|\n+", text)
        if not re.search(rf"\b{NEGATION}\b", s, re.I)
    ]
    return any(DOCUMENT_NAME.search(s) for s in sentences) and any(
        WRITE_VERB.search(s) for s in sentences
    )


# "Add", "insert", "append" and "record" also describe work that is not a document save
# ("I'll add a test to the suite"), so they announce a save only when the same sentence
# names a document destination after "to", "into" or "in".
CONTENT_VERB = re.compile(r"(?:add|insert|append|record)(?:ing)?", re.I)
DOCUMENT_DESTINATION = re.compile(
    r"^[^.!?\n]*?\b(?:to|into|in)\s+(?:the\s+)?(?:existing\s+|current\s+|live\s+)?"
    # Words stay inside the verb's own sentence and line; a dot only joins version digits.
    r"(?:(?:[\[\]\w'’&()-]|\.(?=\d))+[ \t]+){0,8}?(?:Log|Plan|Rulebook|Blueprint|Record|Receipt|Doc|Document"
    r"|Brief|Guide|Ledger|Tracker|Notes|Standard|Packet)\b"
)


def announcement(text):
    for match in re.finditer(
        r"\b(save|saving|update|updating|file|filing|write|writing|add|adding|insert|inserting"
        r"|append|appending|record|recording)\b",
        text,
        re.I,
    ):
        before = text[: match.start()]
        if re.search(rf"\b{NEGATION}\s+(?:\w+\s+){{0,2}}$", before, re.I):
            continue
        # "I'll restate it and save ..." is as affirmative as "I'll save ...".
        affirmative = match[1].lower().endswith("ing") or re.search(
            r"(?:\bwill|['’]ll|\bgoing to|\babout to)(?:\s[^.!?\n]*?\band)?\s*$", before, re.I
        )
        after = text[match.end() :]
        if CONTENT_VERB.fullmatch(match[1]):
            destination = DOCUMENT_DESTINATION.search(after)
        else:
            destination = re.search(r"\b(in|into|to)\b", after, re.I)
        if affirmative and destination:
            return True
    return False


def formatter_args(command):
    try:
        parts = shlex.split(command)
        flags = parts[2::2]
        if (
            len(parts) < 14
            or len(parts) % 2
            or not re.fullmatch(r"(?:.*/)?python3(?:\.\d+)?", parts[0])
            or Path(parts[1]).resolve() != Path(FORMATTER)
            or flags.count("--exact-paragraph") > 1
            or ("--exact-paragraph" in flags and "--section-prefix" in flags)
            or sorted(f for f in flags if f not in ("--section-prefix", "--exact-paragraph"))
            != sorted(
                [
                    "--adapter",
                    "--subject",
                    "--document-id",
                    "--rulebook-id",
                    "--name",
                    "--parent-id",
                ]
            )
        ):
            return None
        pairs = list(zip(flags, parts[3::2]))
        args = {k: v for k, v in pairs if k != "--section-prefix"}
        if "--exact-paragraph" in args:
            selector = json.loads(args["--exact-paragraph"])
            if not isinstance(selector, dict):
                return None
            args["--exact-paragraph"] = selector
        sections = [v for k, v in pairs if k == "--section-prefix"]
        return {**args, "--section-prefix": sections} if sections else args
    except ValueError:
        return None


# Characters that expand, split, chain, redirect or comment when left unquoted,
# so a token list from shlex no longer matches what the shell would run.
# zsh also expands an unquoted ^ (extendedglob) and =cmd at a word start.
UNQUOTED_SHELL_SYNTAX = set(";&|<>(){}[]*?!#~^=")
VERIFY_ONLY_PYTHON = re.compile(
    r"(?:/usr/bin/|/usr/local/bin/|/opt/homebrew/bin/)?python3(?:\.\d+)?"
)


def unquoted_characters(command):
    """Characters outside single or double quotes, or None for an unterminated quote."""
    found, quote, escaped = set(), None, False
    for character in command:
        if escaped:
            escaped = False
        elif character == "\\" and quote != "'":
            escaped = True
        elif quote:
            if character == quote:
                quote = None
        elif character in ("'", '"'):
            quote = character
        else:
            found.add(character)
    return None if quote or escaped else found


def verify_only_args(command):
    """A canonical scoped --verify-only run: it reads and exports the Doc but never writes."""
    # The exemption is only sound when the shell runs exactly the formatter with
    # these literal arguments: any substitution, chaining, redirection, comment,
    # glob or brace expansion could run something else or drop --verify-only.
    if re.search(r"[$`\\\n\r]", command):
        return None
    unquoted = unquoted_characters(command)
    if unquoted is None or unquoted & UNQUOTED_SHELL_SYNTAX:
        return None
    try:
        parts = shlex.split(command)
    except ValueError:
        return None
    if not parts or not VERIFY_ONLY_PYTHON.fullmatch(parts[0]):
        return None
    if parts.count("--verify-only") != 1:
        return None
    at = parts.index("--verify-only")
    # Only a flag position keeps every other flag paired with its own value.
    if at < 2 or at % 2:
        return None
    args = formatter_args(shlex.join(parts[:at] + parts[at + 1 :]))
    if not args or not (args.get("--section-prefix") or "--exact-paragraph" in args):
        return None
    return args


def superseded_formatter(command):
    """A formatter path from another installed release, which each release replaces."""
    try:
        parts = shlex.split(command)
    except ValueError:
        return None
    if (
        len(parts) < 2
        or not re.fullmatch(r"(?:.*/)?python3(?:\.\d+)?", parts[0])
        or not parts[1].endswith("/skills/document-formatting-standard/scripts/" + FORMATTER_NAME)
        or Path(parts[1]).expanduser().resolve() == Path(FORMATTER)
    ):
        return None
    return parts[1]


SHELLS = ("bash", "sh", "zsh", "dash", "ksh")
PREFIXES = ("env", "exec", "command", "nohup", "time", "nice")
SCRIPT_PATH = re.compile(r"""['"]((?:/|~/|\./|\.\./)[^'"\s]+)['"]""")


def executed_programs(command, depth=0):
    """Local program files a shell command runs: interpreter scripts and direct paths."""
    if depth > 3:
        return []
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|<>")
        lexer.whitespace_split = True
        parts = list(lexer)
    except ValueError:
        return []
    found, segment, redirected = [], [], False
    for part in parts + [";"]:
        if redirected:
            # A redirection or process-substitution target is not the program being run.
            redirected = False
            continue
        if re.fullmatch(r"[;&|<>]+", part) and re.search(r"[<>]", part):
            redirected = True
            continue
        if not re.fullmatch(r"[;&|]+", part):
            segment.append(part)
            continue
        words = [w.lstrip("(").rstrip(")") for w in segment]
        words = [w for w in words if w]
        segment = []
        while words and (re.fullmatch(r"\w+=.*", words[0]) or Path(words[0]).name in PREFIXES):
            words.pop(0)
        if not words:
            continue
        program, arguments = words[0], words[1:]
        executable = Path(program).name
        python = re.fullmatch(r"python(?:3(?:\.\d+)?)?", executable)
        if python or executable in SHELLS or executable in ("node", "deno", "bun"):
            for index, argument in enumerate(arguments):
                if argument == "-c":
                    if executable in SHELLS and index + 1 < len(arguments):
                        found += executed_programs(arguments[index + 1], depth + 1)
                    break
                if argument == "-m" or argument == "-":
                    break
                if argument.startswith("-"):
                    continue
                found.append(argument)
                break
        elif "/" in program:
            found.append(program)
    return found


SHELL_SUFFIXES = {".sh", ".bash", ".zsh", ".ksh", ".dash"}
PROGRAM_SUFFIXES = SHELL_SUFFIXES | {
    ".py",
    ".pyw",
    ".js",
    ".mjs",
    ".cjs",
    ".ts",
    ".mts",
    ".rb",
    ".pl",
    ".command",
}
FORMATTER_STEM = Path(FORMATTER_NAME).stem
# A quoted string that is only a path or module name for the formatter. Prose that merely
# mentions the name (evidence, notes) has other words in the same string.
FORMATTER_REFERENCE = re.compile(
    r"""(['"`])[^'"`\s]*\b""" + re.escape(FORMATTER_STEM) + r"""(?:\.py)?\1"""
)
FORMATTER_IMPORT = re.compile(
    r"^\s*(?:from|import)\s[^\n#]*\b" + re.escape(FORMATTER_STEM) + r"\b",
    re.M,
)
# Files a helper reads as data or notes. Any other suffix may be a program, so it is scanned.
DATA_SUFFIXES = {
    ".md",
    ".markdown",
    ".txt",
    ".rst",
    ".json",
    ".jsonl",
    ".yaml",
    ".yml",
    ".toml",
    ".ini",
    ".cfg",
    ".csv",
    ".tsv",
    ".log",
    ".html",
    ".htm",
    ".xml",
}


def program_kind(path, body):
    """'shell', 'code', or None for a data or note file that nothing executes."""
    first = body.split("\n", 1)[0]
    if first.startswith("#!"):
        return "shell" if re.search(r"\b(?:ba|z|k|da)?sh\b", first) else "code"
    if path.suffix in SHELL_SUFFIXES:
        return "shell"
    if path.suffix in PROGRAM_SUFFIXES:
        return "code"
    return None if path.suffix.lower() in DATA_SUFFIXES else "unknown"


STRING_LITERAL = re.compile(r"""(['"`])((?:\\.|(?!\1)[^\\\n])*)\1""")
# A shell command string that starts the formatter, by interpreter or by path. Prose that
# names the formatter does not start a command segment with either.
COMMAND_STRING = re.compile(
    r"(?:^|[;&|(]\s*)(?:\S*/)?(?:(?:env\s+)?(?:\S*/)?(?:"
    + INTERPRETERS.pattern
    + r")\s+(?:-\S+\s+)*\S*|\S*/)"
    + re.escape(FORMATTER_NAME)
    + r"(?=[\s;&|)]|$)"
)


def runs_formatter(kind, body):
    if kind in ("shell", "unknown") and formatter_invocation(body):
        return True
    if kind not in ("code", "unknown"):
        return False
    if FORMATTER_IMPORT.search(body):
        return True
    if not LOADER.search(body):
        return False
    # A command string handed to subprocess(shell=True) or os.system runs the formatter.
    return bool(FORMATTER_REFERENCE.search(body)) or any(
        COMMAND_STRING.search(literal.strip()) for _, literal in STRING_LITERAL.findall(body)
    )


def formatter_wrapper(command, cwd=None):
    """A local script that runs or loads the canonical formatter is not its standalone call."""
    base = Path(cwd) if isinstance(cwd, str) and cwd else Path.cwd()
    pending = [(path, 0, True) for path in executed_programs(command)]
    seen = set()
    while pending and len(seen) < 32:
        raw, depth, executed = pending.pop()
        try:
            path = (base / Path(raw).expanduser()).resolve()
            if path in seen or path == Path(FORMATTER).resolve() or not path.is_file():
                continue
            seen.add(path)
            if path.stat().st_size > 2_000_000:
                continue
            body = path.read_text(errors="ignore")
        except (OSError, ValueError):
            continue
        kind = program_kind(path, body)
        if kind is None and executed:
            kind = "unknown"
        if kind is None:
            continue  # A referenced data or note file is read, not run.
        if runs_formatter(kind, body):
            return True
        if depth < 3:
            pending += [(x, depth + 1, False) for x in SCRIPT_PATH.findall(body)]
            if kind in ("shell", "unknown"):
                # shlex reads a comment to the next newline, so comments go before joining.
                lines = [x for x in body.split("\n") if not x.lstrip().startswith("#")]
                pending += [(x, depth + 1, True) for x in executed_programs(";".join(lines))]
    return False


def formatter_module():
    # Journal paths agree across duplicates, but only import code from this hook's own bundle.
    spec = importlib.util.spec_from_file_location(
        "canonical_doc_formatter", LOCAL_ROOT / FORMATTER_PATH
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.JOURNAL_FORMATTER = Path(FORMATTER)
    return module


def native_formatter_args(command, transcript):
    if not isinstance(transcript, str) or not transcript.strip():
        return None
    return formatter_module().native_command(command, transcript)


def fresh(receipt, args):
    module = formatter_module()
    if "--native-transcript" in args:
        actual = module.native_verify(
            args["--native-transcript"],
            args["--document-id"],
            args["--rulebook-id"],
            args["--name"],
            args["--parent-id"],
            expected_transcript=args["--native-transcript"],
        )
        # The CLI emits a candidate. Only this actual-host-bound recheck attests it.
        if not actual.get("host_bound") or {**actual, "host_bound": False} != {
            **receipt,
            "host_bound": False,
        }:
            raise ValueError("Native candidate differs from the current host journal")
        return
    module.recheck_receipt(module.Google(args["--adapter"], args["--subject"]), receipt)


def skill_source(skill):
    return Path(__file__).resolve().parents[1] / "skills" / skill / "SKILL.md"


def stable_skill_bytes(path):
    # Descriptor-relative traversal keeps ancestry checks tied to the directories opened.
    if not path.is_absolute() or ".." in path.parts:
        raise ValueError("Noncanonical skill path")
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent = os.open(path.anchor, directory_flags)
    try:
        for part in path.parts[1:-1]:
            child = os.open(part, directory_flags, dir_fd=parent)
            os.close(parent)
            parent = child
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        with os.fdopen(fd, "rb") as source:
            before = os.fstat(fd)
            if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= SKILL_FILE_LIMIT:
                raise ValueError("Invalid skill file")
            data = source.read(SKILL_FILE_LIMIT + 1)
            after = os.fstat(fd)
            current = os.stat(path.name, dir_fd=parent, follow_symlinks=False)

            def identity(info):
                return (
                    info.st_dev,
                    info.st_ino,
                    info.st_mode,
                    info.st_size,
                    info.st_mtime_ns,
                    info.st_ctime_ns,
                )

            if (
                len(data) != before.st_size
                or identity(before) != identity(after)
                or identity(before) != identity(current)
            ):
                raise ValueError("Skill file changed while reading")
            return data
    finally:
        os.close(parent)


def canonical_formatter(root):
    # Desktop can load both marketplaces. Both guards must bind the same command and
    # terminal receipt, without accepting arbitrary aliases or picking a cached "latest".
    cache = Path.home() / ".codex/plugins/cache"
    if root.parent == cache / "workspace-directory/operating-doctrine" and re.fullmatch(
        r"\d+\.\d+\.\d+", root.name
    ):
        primary = cache / "expert-partners/operating-doctrine" / root.name
        required = (
            FORMATTER_PATH,
            "hooks/native_save.py",
            "hooks/hooks.json",
            *(f"skills/{skill}/SKILL.md" for skill in SKILLS),
        )
        try:
            if all(
                stable_skill_bytes(root / f) == stable_skill_bytes(primary / f) for f in required
            ):
                return primary / FORMATTER_PATH
        except (OSError, ValueError):
            pass
    return root / FORMATTER_PATH


FORMATTER = str(canonical_formatter(LOCAL_ROOT))


def factory_checkout_skill_load(skill, body):
    source = (
        Path.home()
        / ".agents/skills/expert-partners-skills/plugins/operating-doctrine/skills"
        / skill
        / "SKILL.md"
    )
    opening = f'Skill "{skill}" is now active.\n\n<skill name="{skill}" filePath="{source}">'
    body = body.strip()
    if not body.startswith(opening) or not body.endswith("</skill>"):
        return False
    try:
        canonical = stable_skill_bytes(skill_source(skill))
        if stable_skill_bytes(source) != canonical:
            return False
        text = canonical.decode()
        procedure = re.sub(r"\A---\r?\n.*?\r?\n---\r?\n", "", text, count=1, flags=re.S)
        return bool(procedure.strip()) and body[len(opening) : -len("</skill>")].strip() in (
            procedure.strip(),
            text.strip(),
        )
    except (OSError, ValueError):
        return False


def loaded_skill(name, value, body, *, factory=False):
    """Recognize successful native Skill results, not prose claiming a load."""
    if name != "Skill":
        return None
    requested = value.get("skill")
    if not isinstance(requested, str):
        return None
    skill = requested.split(":")[-1]
    if skill not in SKILLS:
        return None
    canonical = "operating-doctrine:" + skill
    if requested not in (skill, canonical):
        return None
    path = str(skill_source(skill))
    if "is now active" in body and path in body:
        return skill
    if factory and factory_checkout_skill_load(skill, body):
        return skill
    # Cloud hosts return a launch receipt instead of a Mac-local source path.
    # The successful paired Skill call must identify the canonical plugin.
    if requested in (skill, canonical) and body.strip() == "Launching skill: " + canonical:
        return skill
    if requested == canonical and body.strip() == "Launching skill: " + skill:
        return skill
    return None


def skill_injection(content):
    """A cloud host records a loaded skill as a user text block. It is not a new user request."""
    texts = [x.get("text") for x in content if isinstance(x, dict) and x.get("type") == "text"]
    return bool(texts) and all(
        isinstance(t, str) and t.startswith("Base directory for this skill: ") for t in texts
    )


def shell_read_skills(name, value, body):
    """A Codex host has no Skill tool. Its equivalent skill evidence is a host-attested
    read-only read of the installed SKILL.md whose recorded output returns that file's
    full content. Prose, a foreign file or a failed command never loads a skill."""
    if name not in ("Bash", "Execute") or value.get("codex_host") is not CODEX_HOST:
        return set()
    try:
        parts = shlex.split(value.get("command", ""))
    except ValueError:
        return set()
    if not parts:
        return set()
    command, rest = parts[0], parts[1:]
    executable = Path(command).name
    if "/" in command and command not in ("/bin/" + executable, "/usr/bin/" + executable):
        return set()
    if executable == "cat":
        operands = rest
    elif executable == "head" and (rest[:1] == ["-n"] and len(rest) > 2 and rest[1].isdigit()):
        operands = rest[2:]
    elif executable == "head" and len(rest) > 1 and re.fullmatch(r"-\d+", rest[0]):
        operands = rest[1:]
    elif executable == "sed":
        if rest[:1] == ["-n"]:
            rest = rest[1:]
        operands = rest[1:] if len(rest) > 1 and re.fullmatch(r"\d+(?:,\d+)?p", rest[0]) else []
    else:
        operands = []
    own = Path(__file__).resolve().parents[1]
    roots = [str(own)]
    if own.parents[2].name == "cache":
        # Codex can run this hook from one marketplace's install of the plugin while
        # the model reads another marketplace's install of the same release.
        roots += sorted(
            str(x) for x in own.parents[2].glob("*/" + own.parent.name + "/*") if x != own
        )
    read = set()
    for operand in operands:
        for root in roots:
            single = re.fullmatch(re.escape(root) + r"/skills/([\w-]+)/SKILL\.md", operand)
            braced = re.fullmatch(
                re.escape(root) + r"/skills/\{([\w-]+(?:,[\w-]+)+)\}/SKILL\.md", operand
            )
            if single or braced:
                names = [single[1]] if single else braced[1].split(",")
                read.update((name, Path(root) / "skills" / name / "SKILL.md") for name in names)
                break
        else:
            return set()
    proven = set()
    for skill, path in read:
        if skill not in SKILLS:
            continue
        try:
            source = skill_source(skill).read_text()
            # A sibling install counts only while its file is this install's exact text.
            if path.read_text() != source:
                continue
        except OSError:
            continue
        if source and source in body:
            proven.add(skill)
    return proven


def evidence(messages, transcript=None):
    calls, skills, writes, receipts, prose = {}, set(), [], [], []
    completed = set()
    for index, message in enumerate(messages):
        content = message.get("content", [])
        if (
            message.get("role") == "user"
            and not message.get("visibility")
            and any(x.get("type") == "text" for x in content if isinstance(x, dict))
            and not any(x.get("type") == "tool_result" for x in content if isinstance(x, dict))
            and not skill_injection(content)
        ):
            writes, receipts, prose = [], [], []
        if message.get("role") == "assistant":
            spoken = "\n".join(
                [text_content([x for x in content if x.get("type") == "text"])]
                + [x["thinking"] for x in content if visible_progress(x)]
            )
            if spoken.strip() and not message.get("visibility"):
                prose.append((index, spoken))
        for item in content if isinstance(content, list) else []:
            if item.get("type") == "tool_use":
                calls[item["id"]] = (
                    index,
                    item.get("name", ""),
                    item.get("input", {}),
                    message.get(FACTORY_HOST) is True and message.get("role") == "assistant",
                )
            if item.get("type") != "tool_result":
                continue
            call_id = item.get("tool_use_id")
            call = calls.get(call_id)
            if not call:
                continue
            if call_id in completed:
                continue
            completed.add(call_id)
            if item.get("is_error"):
                continue
            at, name, value, factory_call = call
            if (
                name in USER_MESSAGE_TOOLS
                and isinstance(value, dict)
                and isinstance(value.get("message"), str)
                and value["message"].strip()
            ):
                prose.append((at, value["message"]))
            body = text_content(item.get("content"))
            skill = loaded_skill(
                name,
                value,
                body,
                factory=factory_call
                and message.get(FACTORY_HOST) is True
                and message.get("role") == "user",
            )
            if skill:
                skills.add(skill)
            skills.update(shell_read_skills(name, value, body))
            native_args = (
                native_formatter_args(value.get("command", ""), transcript)
                if name in ("Execute", "Bash")
                else None
            )
            args = native_args or (
                formatter_args(value.get("command", "")) if name in ("Execute", "Bash") else None
            )
            if is_write(name, value) and not native_args:
                if definitive_failure(name, body):
                    continue
                # Execute failures are results too. Do not attest a failed command.
                if name in ("Execute", "Bash") and not shell_success(name, body):
                    continue
                ids = response_ids(name, body) or request_ids(name, value)
                if args:
                    ids = {args["--document-id"]}
                writes.append((at, ids))
            if args:
                if not shell_success(name, body):
                    continue
                if native_args and native_args["--phase"] != "verify":
                    continue
                marker = NATIVE_MARKER if native_args else MARKER
                for line in body.splitlines():
                    if line.startswith(marker):
                        try:
                            receipt = json.loads(line[len(marker) :])
                        except (ValueError, TypeError):
                            continue
                        if (
                            isinstance(receipt, dict)
                            and receipt.get("verified") is True
                            and receipt.get("document_id") == args["--document-id"]
                            and receipt.get("name") == args["--name"]
                            and receipt.get("url")
                            == f"https://docs.google.com/document/d/{args['--document-id']}/edit"
                            and isinstance(receipt.get("parents"), list)
                            and args["--parent-id"] in receipt["parents"]
                            and (receipt.get("scope") or {}).get("section_prefixes")
                            == args.get("--section-prefix")
                            and (receipt.get("scope") or {}).get("exact_paragraph")
                            == args.get("--exact-paragraph")
                            and all(
                                isinstance(receipt.get(k), str) and receipt[k]
                                for k in ("revision", "native_sha256", "content_sha256")
                            )
                            and (
                                not native_args
                                or (
                                    receipt.get("transport") == "native_journal"
                                    and receipt.get("native_transcript")
                                    == str(Path(transcript).resolve())
                                    and isinstance(receipt.get("pdf_sha256"), str)
                                    and bool(receipt["pdf_sha256"])
                                )
                            )
                        ):
                            receipts.append((index, receipt, args))
    return skills, writes, receipts, prose


# Hosts whose user-facing reply is a tool call rather than assistant text: Claude Code brief
# mode and cloud sessions (SendUserMessage) and Cowork. Their sent message is the visible prose.
USER_MESSAGE_TOOLS = frozenset({"SendUserMessage", "mcp__cowork__send_user_message"})


WARNING = "Native save unverified. A Drive, Docs or brain gateway readback must show the saved file ID, parent and nonempty content."
READ_TOOL = re.compile(
    r"(?:google.*(?:get_file_metadata|get_file|get_document_text|get_document|get_doc|export_file)|brain[_ ]gateway.*[_ ]read)$",
    re.I,
)


def tool_payload(raw):
    """Unwrap native MCP envelopes without interpreting a document's text as an envelope."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return {}
    if isinstance(raw, list) and len(raw) == 1 and isinstance(raw[0], dict):
        return tool_payload(raw[0].get("text"))
    if not isinstance(raw, dict) or raw.get("isError") or raw.get("is_error") or raw.get("error"):
        return {}
    if isinstance(raw.get("status"), int):
        if not 200 <= raw["status"] < 300 or raw.get("truncated"):
            return {}
        if "response" in raw:
            return tool_payload(raw["response"])
    for key in ("structuredContent", "result"):
        if key in raw:
            return tool_payload(raw[key])
    if isinstance(raw.get("content"), list) and "id" not in raw and "documentId" not in raw:
        return tool_payload(raw["content"])
    if set(raw) == {"content"} and isinstance(raw["content"], dict):
        return tool_payload(raw["content"])
    return raw


def read_facts(name, args, data):
    file = data.get("file", data)
    if not isinstance(file, dict):
        return None, None, False
    target = file.get("id") or data.get("documentId") or data.get("document_id")
    requested = next(
        (args[k] for k in ("id", "fileId", "file_id", "documentId", "document_id") if args.get(k)),
        None,
    )
    if target and requested and target != requested:
        return None, None, False
    parents = file.get("parents") or file.get("parent_ids")
    parent = parents[0] if isinstance(parents, list) and parents else None
    if "gateway" in name.lower():
        folder = data.get("folder")
        parent = parent or (folder.get("id") if isinstance(folder, dict) else folder)
        return (
            target,
            parent,
            (isinstance(data.get("text"), str) and bool(data["text"].strip()))
            and bool(data.get("contentSha256")),
        )
    content = data.get("text")
    if not content and isinstance(data.get("paragraphs"), list):
        content = "".join(p.get("text", "") for p in data["paragraphs"])
    if not content and isinstance(data.get("body"), dict):
        content = "".join(
            element.get("textRun", {}).get("content", "")
            for item in data["body"].get("content", [])
            for element in item.get("paragraph", {}).get("elements", [])
        )
    return target or requested, parent, isinstance(content, str) and bool(content.strip())


def cloud_check(event):
    """Observe actual write/read results across hook processes; persist no document text."""
    kind = event["hook_event_name"]
    name = event.get("tool_name", "")
    args = operation(event.get("tool_input", {}))
    session = event.get("session_id")
    if kind == "PostToolUse" and not (is_write(name, args) or READ_TOOL.search(name)):
        return {}
    # Without a host session identifier, never associate evidence from different chats.
    key = hashlib.sha256(str(session or "").encode()).hexdigest()
    cache = (
        Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
        / "expert-partners/native-save"
    )
    try:
        if kind == "SessionEnd" and (not session or not (cache / "sessions.sqlite").is_file()):
            return {}
        cache.mkdir(mode=0o700, parents=True, exist_ok=True)
        with closing(sqlite3.connect(cache / "sessions.sqlite", timeout=1)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS warnings (session TEXT PRIMARY KEY, seen INTEGER)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS saves (session TEXT, target TEXT, parent TEXT, content INTEGER, PRIMARY KEY(session,target))"
            )
            if kind == "SessionEnd":
                db.execute("DELETE FROM saves WHERE session=?", (key,))
                db.execute("DELETE FROM warnings WHERE session=?", (key,))
                return {}
            if kind == "Stop":
                saves = db.execute(
                    "SELECT parent,content FROM saves WHERE session=?", (key,)
                ).fetchall()
                if session and saves and all(parent and content for parent, content in saves):
                    return {}
                if db.execute("INSERT OR IGNORE INTO warnings VALUES (?,1)", (key,)).rowcount:
                    return {"continue": False, "stopReason": WARNING}
                return {"continue": False}
            if not session:
                return {}
            write = is_write(name, args)
            data = tool_payload(event.get("tool_response"))
            # Mark the pending call before it runs, so a missing PostToolUse cannot reuse earlier proof.
            pending = "pending:" + str(event.get("tool_use_id") or "")
            if write:
                targets = request_ids(name, args)
                if kind == "PostToolUse":
                    if not data:
                        return {}
                    actual = data.get("documentId") or data.get("document_id") or data.get("id")
                    if (
                        isinstance(actual, str)
                        and re.fullmatch(r"[\w-]+", actual)
                        and (not targets or actual in targets)
                    ):
                        targets = {actual}
                    if targets and (not actual or actual in targets):
                        db.execute("DELETE FROM saves WHERE session=? AND target=?", (key, pending))
                if kind == "PreToolUse" or not targets:
                    targets.add(pending)
                for target in targets:
                    db.execute("INSERT OR REPLACE INTO saves VALUES (?,?,NULL,0)", (key, target))
            elif kind == "PostToolUse" and READ_TOOL.search(name):
                target, parent, content = read_facts(name, args, data)
                if target and data:
                    db.execute(
                        "UPDATE saves SET parent=COALESCE(?,parent), content=MAX(content,?) WHERE session=? AND target=?",
                        (parent, int(content), key, target),
                    )
    except (OSError, sqlite3.Error, ValueError, TypeError, AttributeError):
        # A host without durable state cannot deduplicate a warning. Stay quiet and nonblocking.
        pass
    if kind == "PreToolUse":
        return {
            "hookSpecificOutput": {
                "hookEventName": kind,
                "additionalContext": "After saving, read the same file back through Drive, Docs or the brain gateway. Include its file ID, owning parent and nonempty content.",
            }
        }
    return {"continue": False} if kind == "Stop" else {}


def pending_mac_transcript(event, transcript):
    """A new Mac session advertises its real journal before the first disk flush."""
    if sys.platform != "darwin" or not isinstance(transcript, str):
        return False
    path = Path(transcript)
    if not event.get("session_id") or path.name != f"{event['session_id']}.jsonl":
        return False
    home = Path.home()
    roots = (
        Path(os.environ.get("CLAUDE_CONFIG_DIR") or home / ".claude") / "projects",
        home / ".factory/sessions",
    )
    return path.parent.parent in roots


def check(event, recheck=None):
    kind = event["hook_event_name"]
    if kind == "PreToolUse":
        name, value = native_operation(event["tool_name"], event["tool_input"])
        event = {**event, "tool_name": name, "tool_input": value}
    transcript = event.get("transcript_path")
    has_transcript = (
        isinstance(transcript, str)
        and bool(transcript.strip())
        and os.path.isfile(transcript)
        and os.access(transcript, os.R_OK)
    )
    if kind == "UserPromptSubmit":
        if re.search(
            r"\b(save|update and save|file this|capture this)\b", event.get("prompt", ""), re.I
        ):
            if not has_transcript:
                return {
                    "hookSpecificOutput": {
                        "hookEventName": kind,
                        "additionalContext": "For a company save, use document-formatting-standard and deliverable-link. Announce the destination, use the supported native writer, and read back the saved file ID, parent and nonempty content through Drive, Docs or the brain gateway. Deliver the exact-name link.",
                    }
                }
            return {
                "hookSpecificOutput": {
                    "hookEventName": kind,
                    "additionalContext": (
                        "For a company document save, invoke Skill operating-doctrine:document-formatting-standard "
                        "and Skill operating-doctrine:deliverable-link. Read live authority, resolve the existing subject "
                        "and home, and announce the destination before writing. Keep the existing save "
                        "route. After its last content write, run the canonical native formatter at "
                        + FORMATTER
                        + " as described in the formatting skill. Deliver its verified exact-name link. "
                        "Legacy intake instructions do not replace these current procedures. "
                        + (
                            "The host supplied the current native transcript path "
                            + event["transcript_path"]
                            + ". Use actual host evidence, never a fabricated Stop event or guessed transcript."
                            if isinstance(event.get("transcript_path"), str)
                            and event["transcript_path"].strip()
                            else "This host supplied no native transcript path; do not invent one or claim hook acceptance."
                        )
                    ),
                }
            }
        return {}
    if kind == "SessionEnd":
        return cloud_check(event)
    if (
        kind == "PreToolUse"
        and has_transcript
        and event["tool_name"] in ("Bash", "Execute")
        and native_formatter_args(event["tool_input"].get("command", ""), transcript)
    ):
        return {}  # Exact host-bound native planning/verification performs no external writes.
    command = (
        event.get("tool_input", {}).get("command", "")
        if event.get("tool_name") in ("Bash", "Execute")
        and isinstance(event.get("tool_input"), dict)
        else ""
    )
    wrapped = (
        kind == "PreToolUse"
        and isinstance(command, str)
        and bool(command)
        and not formatter_inspection(command)
        and not formatter_invocation(command)
        and formatter_wrapper(command, event.get("cwd"))
    )
    if (
        kind == "PreToolUse"
        and not wrapped
        and not is_write(event["tool_name"], event["tool_input"])
    ):
        return {}
    if not has_transcript:
        if kind == "PreToolUse" and pending_mac_transcript(event, transcript):
            return {
                "hookSpecificOutput": {
                    "hookEventName": kind,
                    "permissionDecision": "deny",
                    "permissionDecisionReason": "The local Mac transcript is not readable yet. Run the existing save procedures before the native document write.",
                }
            }
        return cloud_check(event)
    if kind == "PostToolUse":
        return {}
    try:
        messages = records(transcript)
        if not messages:
            raise ValueError("Empty transcript")
    except OSError:
        return cloud_check(event)
    except (ValueError, TypeError):
        reason = (
            "Native save remains unverified on this runtime: readable nonempty transcript "
            "evidence is missing or invalid. The document-formatting-standard and "
            "deliverable-link procedures cannot be verified. Use the existing supported "
            "save route with native evidence; a repeated Stop does not establish a pass."
        )
        if kind == "PreToolUse":
            return {
                "hookSpecificOutput": {
                    "hookEventName": kind,
                    "permissionDecision": "deny",
                    "permissionDecisionReason": reason,
                }
            }
        return (
            {"continue": False}
            if event.get("stop_hook_active")
            else {"continue": False, "stopReason": reason}
        )
    if kind == "PreToolUse":
        messages = through_pending_call(messages, event)
    skills, writes, receipts, prose = evidence(messages, transcript)
    if kind == "PreToolUse" and (wrapped or is_write(event["tool_name"], event["tool_input"])):
        missing = SKILLS - skills
        reason = ""
        if wrapped or (
            not formatter_inspection(command)
            and formatter_invocation(command)
            and not formatter_args(command)
        ):
            stale = not wrapped and superseded_formatter(command)
            reason = (
                f"The formatter path {stale} is superseded for this session: it differs from "
                "the canonical path this session's save guard verifies. "
                f"Run this session's canonical formatter {FORMATTER} as one standalone "
                "python3 command with its six required arguments."
                if stale
                else "Run the canonical formatter as one standalone python3 command with its six required arguments."
            )
        elif missing:
            reason = (
                "Before this document write, invoke the existing Skill procedures: "
                + ", ".join(sorted(missing))
            )
        elif not any(
            announcement(p)
            # A formatter call carries its exact --name, so only that name binds it.
            or (not formatter_args(command) and names_document(p))
            or names_target(p, write_targets(event["tool_name"], event["tool_input"]))
            for _, p in prose
        ):
            reason = (
                "Announce the actual resolved save destination in assistant prose before the "
                "document write. The required skills are already invoked; only the announcement "
                "is missing. Name the exact document (its versioned name, its title, or its ID) "
                "with the action, for example \"I'll add the entry to [HQ][V1.0] Decision Log.\""
                + (
                    ""
                    if prose
                    else " No assistant prose since the request is recorded in this host's "
                    "transcript. Announce in a visible assistant text block; hidden thinking "
                    "does not count. Where replies reach the user through SendUserMessage, "
                    "send the announcement with that tool before the write; its sent "
                    "message counts."
                )
            )
        if reason:
            return {
                "hookSpecificOutput": {
                    "hookEventName": kind,
                    "permissionDecision": "deny",
                    "permissionDecisionReason": reason,
                }
            }
    if kind == "Stop" and writes:
        result = check_local_writes(writes, receipts, prose, recheck)
        return {} if event.get("stop_hook_active") else result
    return {}


def check_local_writes(writes, receipts, prose, recheck):
    latest = {}
    for at, ids in writes:
        if not ids:
            return {
                "decision": "block",
                "reason": "Native write result did not identify its documentId. Save remains unverified; retain the actual mutation response and validate that same Doc.",
            }
        for doc_id in ids:
            latest[doc_id] = max(latest.get(doc_id, -1), at)
    current = []
    for doc_id, write_at in latest.items():
        candidates = [
            (at, r, args)
            for at, r, args in receipts
            if at > write_at and r["document_id"] == doc_id
        ]
        if candidates:
            current.append(max(candidates, key=lambda x: x[0])[1:])
    if len(current) != len(latest):
        return {
            "decision": "block",
            "reason": "The native document save has no successful formatting/readback after its last write. Run "
            + FORMATTER
            + " using the existing Google adapter, live Rulebook, exact document name and parent. Do not claim a pass from text or requested styles.",
        }
    final = prose[-1][1] if prose else ""
    for receipt, args in current:
        try:
            (recheck or fresh)(receipt, args)
        except Exception:
            return {
                "decision": "block",
                "reason": "Final native revision/content changed or could not be read. Re-read and validate the same saved Doc before claiming completion.",
            }
        link = f"[{receipt['name']}]({receipt['url']})"
        if link not in final:
            return {
                "decision": "block",
                "reason": "Deliver the exact verified document-name Markdown link, not a generic caption: "
                + link,
            }
    return {}


def main():
    try:
        print(json.dumps(check(json.load(sys.stdin))))
    except (OSError, ValueError, KeyError, TypeError):
        # A broken transcript must not silently permit a known native write.
        print(
            "Native save validation could not read its evidence; no save pass is established.",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
