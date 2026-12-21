#!/usr/bin/env python3
"""Measure M4 resources and admit one heavy AI operation at a time."""

import argparse
import fcntl
import json
import math
import os
import re
import shlex
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

BASE = Path.home() / "Library/Application Support/ExpertPartners/m4-storage-watch"
CONFIG = BASE / "config.json"
STATE = BASE / "state.json"
GIB = 1024**3
COLIMA = "/opt/homebrew/bin/colima"
DOCKER = "/opt/homebrew/bin/docker"
SHELL_TOOLS = {"Bash", "Execute", "shell", "exec_command", "local_shell", "container.exec"}


def probe(args, timeout=8, failure=None):
    # launchd omits Homebrew. Colima needs limactl and its SSH helpers.
    env = None
    if args[0] in (COLIMA, DOCKER):
        env = {**os.environ, "PATH": "/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"}
    try:
        return subprocess.run(
            args, capture_output=True, text=True, timeout=timeout, check=True, env=env
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError) as exc:
        if failure is not None:
            # Commands and their output may contain credentials; retain only typed metadata.
            if isinstance(exc, subprocess.TimeoutExpired):
                failure.update(kind="timeout", timeout_seconds=timeout)
            elif isinstance(exc, subprocess.CalledProcessError):
                failure.update(kind="exit", returncode=exc.returncode)
            elif isinstance(exc, OSError):
                failure.update(kind="os_error", errno=exc.errno)
            else:
                failure.update(kind="subprocess_error")
        return None


def host_reading():
    pressure = probe(["/usr/sbin/sysctl", "-n", "kern.memorystatus_vm_pressure_level"])
    free_bytes = shutil.disk_usage("/private/tmp").free
    return {
        "free_gib": round(free_bytes / GIB, 2),
        "free_bytes": free_bytes,
        "memory_pressure": int(pressure) if pressure and pressure.isdecimal() else None,
        "swap": probe(["/usr/sbin/sysctl", "-n", "vm.swapusage"]),
        "load_per_cpu": round(os.getloadavg()[0] / (os.cpu_count() or 1), 2),
    }


def allocation_snapshot(roots=None, max_entries=30000, max_seconds=2):
    """Bounded local metadata, not content reads or exclusive APFS extent accounting."""
    home = Path.home()
    if roots is None:
        roots = [
            ("colima", "Colima sparse files", home / ".colima/_lima"),
            ("factory_logs", "Factory", home / ".factory/logs"),
            ("factory_sessions", "Factory", home / ".factory/sessions"),
            (
                "broll",
                "existing B-roll gallery",
                home / "HQ-AI-Workspace-M4/Workbench/AG Founder B-Roll",
            ),
            ("codex_sessions", "Codex native sessions", home / ".codex/sessions"),
            ("codex_databases", "Codex native databases", home / ".codex", "sqlite_files"),
            ("claude", "Claude Code", home / ".claude/projects"),
            (
                "managed_scratch",
                "new managed jobs",
                home / "HQ-AI-Workspace-M4/Scratch",
                "managed_jobs",
            ),
        ]
    started = time.time()
    deadline = time.monotonic() + max_seconds
    seen = set()
    entries = 0
    categories = {}
    for specification in roots:
        key, producer, root = specification[:3]
        selection = specification[3] if len(specification) == 4 else "all_regular_files"
        row = dict(producer=producer, selection=selection, allocated_bytes=0, entries=0, flags={})
        categories[key] = row

        def flag(kind):
            row["flags"][kind] = row["flags"].get(kind, 0) + 1

        try:
            if root.resolve() != root:
                flag("aliased_root")
                row["complete"] = False
                continue
            device = root.lstat().st_dev
        except FileNotFoundError:
            row.update(complete=True, absent=True)
            continue
        except (OSError, RuntimeError):
            flag("denied_root")
            row["complete"] = False
            continue
        row["device"] = device
        pending = [root]
        while pending:
            if entries >= max_entries or time.monotonic() >= deadline:
                flag("bounded_incomplete")
                break
            path = pending.pop()
            entries += 1
            row["entries"] += 1
            try:
                info = path.lstat()
                if getattr(info, "st_flags", 0) & 0x40000000:
                    flag("dataless_skipped")
                    continue
                if info.st_dev != device:
                    flag("other_mount_skipped")
                    continue
                if stat.S_ISLNK(info.st_mode):
                    continue
                identity = info.st_dev, info.st_ino
                if stat.S_ISREG(info.st_mode):
                    if identity in seen:
                        continue
                    seen.add(identity)
                    row["allocated_bytes"] += info.st_blocks * 512
                elif stat.S_ISDIR(info.st_mode):
                    if path != root and selection == "sqlite_files":
                        flag("unexpected_selected_directory")
                        continue
                    with os.scandir(path) as children:
                        for child in children:
                            if (
                                len(pending) + entries >= max_entries
                                or time.monotonic() >= deadline
                            ):
                                flag("bounded_incomplete")
                                break
                            if path == root and (
                                (
                                    selection == "sqlite_files"
                                    and not re.search(r"\.sqlite(?:-wal|-shm)?$", child.name)
                                )
                                or (
                                    selection == "managed_jobs"
                                    and not child.name.startswith("managed-job-")
                                )
                            ):
                                entries += 1
                                row["entries"] += 1
                                continue
                            pending.append(Path(child.path))
            except OSError:
                flag("denied_or_changed")
        row["complete"] = not row["flags"]
    return {
        "version": 1,
        "started_at": started,
        "finished_at": time.time(),
        "metric": "deduplicated_regular_file_st_blocks_times_512",
        "exclusive_apfs_extents": False,
        "atomic_snapshot": False,
        "categories": categories,
    }


def record_allocation(state, current):
    previous = state.get("allocation_current")
    deltas = {}
    for key, row in current["categories"].items():
        old = (previous or {}).get("categories", {}).get(key, {})
        comparable = bool(
            previous
            and previous.get("version") == current["version"]
            and old.get("producer") == row["producer"]
            and old.get("selection") == row["selection"]
            and old.get("complete")
            and row["complete"]
            and old.get("device") == row.get("device")
        )
        deltas[key] = {
            "producer": row["producer"],
            "comparable": comparable,
            "net_allocated_bytes": row["allocated_bytes"] - old["allocated_bytes"]
            if comparable
            else None,
            "baseline_flags": old.get("flags", {}),
            "current_flags": row["flags"],
        }
    state["allocation_baseline"] = previous
    state["allocation_current"] = current
    state["allocation_net_growth"] = deltas


def valid_write_budget(projected_gib):
    return (
        projected_gib is not None
        and math.isfinite(projected_gib)
        and projected_gib >= 0
        and math.isfinite(projected_gib * GIB)
    )


def projected_write_reasons(reading, limits, projected_gib, reserve_gib):
    if not valid_write_budget(projected_gib):
        return ["A finite nonnegative projected host write budget is required"]
    reserve = max(limits["host_gib"], reserve_gib)
    if not math.isfinite(reserve * GIB):
        return ["A finite host reserve is required"]
    available = reading.get("free_bytes")
    if available is None:
        # Older callers supplied rounded GiB only; never round headroom upwards.
        available = max(0, math.floor((reading["free_gib"] - 0.005) * GIB))
    if available - math.ceil(projected_gib * GIB) < math.ceil(reserve * GIB):
        return [f"Projected writes would cross the {reserve:g} GiB host reserve"]
    return []


def guest_free_gib():
    table = probe([COLIMA, "ssh", "--", "df", "-Pk", "/var/lib/docker"])
    if not table:
        return None
    parts = table.splitlines()[-1].split()
    if len(parts) < 6 or not parts[3].isdecimal():
        return None
    return round(int(parts[3]) / (1024**2), 2)


def legacy_build_running():
    commands = probe(["/bin/ps", "-Aww", "-o", "comm="])
    if commands is None:
        return True
    # Include unwrapped Docker clients while in-flight jobs drain. The lock
    # owns concurrency for jobs started through this script.
    return any(
        Path(line.strip()).name in {"docker", "docker-buildx", "buildctl"}
        for line in commands.splitlines()
    )


def hook_command():
    """Keep AI shell build entry points on the shared host lock."""
    try:
        data = json.load(sys.stdin)
        if data.get("tool_name") not in SHELL_TOOLS:
            return 0
        tool_input = data.get("tool_input", {})
        command = tool_input.get("command") or tool_input.get("cmd") or ""
        if isinstance(command, list):
            command = shlex.join(command)
        if not isinstance(command, str):
            return 0
        scanner = shlex.shlex(command, posix=True, punctuation_chars=";&|()\n")
        scanner.whitespace = " \t\r"
        scanner.whitespace_split = True
        words = list(scanner)
    except (AttributeError, ValueError):
        return 0
    segment = []
    for word in [*words, "\n"]:
        if not re.fullmatch(r"[;&|()\n]+", word):
            segment.append(word)
            continue
        while segment and (
            Path(segment[0]).name in {"env", "command", "exec"}
            or re.match(r"^[A-Za-z_]\w*=", segment[0])
        ):
            segment.pop(0)
        if segment and "--help" not in segment:
            base = Path(segment[0]).name
            args = segment[1:]
            docker_build = base == "docker" and (
                args[:1] == ["build"]
                or args[:2] in (["buildx", "build"], ["buildx", "bake"], ["compose", "build"])
                or (args[:1] == ["--context"] and "build" in args[2:])
            )
            package_build = base in {"npm", "pnpm", "bun", "yarn"} and (
                args[:2] == ["run", "build"] or args[:1] == ["build"]
            )
            native_build = (
                base in {"xcodebuild", "ninja", "buildctl", "docker-buildx"}
                or (base == "cmake" and args[:1] == ["--build"])
                or (base == "make" and any(arg.startswith(("-j", "--jobs")) for arg in args))
            )
            if docker_build or package_build or native_build:
                print(
                    f"Start heavy AI work through /usr/bin/python3 {shlex.quote(__file__)} "
                    "--projected-write-gib GIB --run-heavy COMMAND to reserve M4 capacity.",
                    file=sys.stderr,
                )
                return 2
        segment = []
    return 0


def capacity_reasons(reading, colima_free, uses_colima, limits):
    reasons = []
    if reading["free_gib"] < limits["host_gib"]:
        reasons.append(
            f'M4 free space {reading["free_gib"]:.1f} GiB, need {limits["host_gib"]:.1f} GiB'
        )
    if reading["memory_pressure"] != 1:
        reasons.append("M4 memory pressure is elevated or unavailable")
    if reading["load_per_cpu"] >= limits["load_per_cpu"]:
        reasons.append("M4 CPU load is already high")
    if uses_colima and (colima_free is None or colima_free < limits["guest_gib"]):
        available = "unavailable" if colima_free is None else f"{colima_free:.1f} GiB"
        reasons.append(f'Colima Docker free space {available}, need {limits["guest_gib"]:.1f} GiB')
    return reasons


def group_alive(pgid):
    # Darwin can return EPERM from killpg(..., 0) as the last member exits.
    # Verify only group IDs and states. Never treat a live, inaccessible group as gone.
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        table = probe(["/bin/ps", "-A", "-o", "pgid=,stat="])
        if not table:
            raise
        for line in table.splitlines():
            group, state = line.split()
            if int(group) == pgid and not state.startswith("Z"):
                return True
        return False
    return True


def terminate_group(child):
    try:
        os.killpg(child.pid, signal.SIGTERM)
    except ProcessLookupError:
        child.poll()
        return
    except PermissionError:
        if group_alive(child.pid):
            raise
        child.poll()
        return
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        child.poll()
        if not group_alive(child.pid):
            child.poll()
            return
        time.sleep(0.1)
    try:
        os.killpg(child.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except PermissionError:
        if group_alive(child.pid):
            raise
    child.wait()


def maintain_colima(remaining, limits):
    if remaining is not None and remaining < limits["guest_gib"]:
        # BuildKit only expires its own unused old cache. Docker images,
        # containers, volumes and rollback tags are untouched.
        probe(
            [
                DOCKER,
                "--context",
                "colima",
                "buildx",
                "prune",
                "--builder",
                "colima",
                "--filter",
                "until=24h",
                "--reserved-space",
                "2GB",
                "--min-free-space",
                f'{limits["guest_gib"]:g}GB',
                "--force",
            ],
            timeout=90,
        )
    if host_reading()["free_gib"] < limits["host_gib"]:
        probe([COLIMA, "ssh", "--", "sudo", "-n", "fstrim", "/var/lib/docker"], timeout=90)


def compare_copies(first, second):
    """Compare two distinct, stable regular files. No traversal or removal."""

    def open_regular(path):
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError("not an independent regular file")
            os.set_blocking(fd, True)
            return os.fdopen(fd, "rb")
        except BaseException:
            os.close(fd)
            raise

    def identity(info):
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns

    try:
        with open_regular(first) as a, open_regular(second) as b:
            left, right = (identity(os.fstat(f.fileno())) for f in (a, b))
            if left[:2] == right[:2]:
                return 2
            equal = left[2] == right[2]
            remaining = left[2]
            while equal and remaining:
                size = min(1024 * 1024, remaining)
                one, other = a.read(size), b.read(size)
                if one is None or other is None or len(one) != size or len(other) != size:
                    return 2
                equal = one == other
                remaining -= size
            if equal and (a.read(1) != b"" or b.read(1) != b""):
                return 2
            if (left, right) != (identity(os.lstat(first)), identity(os.lstat(second))):
                return 2
            return 0 if equal else 1
    except (ValueError, OSError):
        return 2


def run_owned(command, scratch):
    """Own only this invocation's temporary folder and foreground process group."""
    scratch = scratch.resolve()
    if not command or not scratch.is_dir() or scratch.stat().st_uid != os.getuid():
        raise SystemExit("Require a command and the existing local Scratch directory")
    with tempfile.TemporaryDirectory(prefix="heavy-job-", dir=scratch) as temp:
        env = {**os.environ, "TMPDIR": temp, "TMP": temp, "TEMP": temp}
        child = subprocess.Popen(
            ["/usr/bin/nice", "-n", "10", *command], env=env, start_new_session=True
        )
        try:
            return child.wait()
        finally:
            terminate_group(child)


def durable_json(path, value):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".receipt-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as handle:
            json.dump(value, handle)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def durable_job_outputs(request, job_id, scratch):
    """Verify a fresh completion request and fsync stable, non-temporary outputs."""
    roots = [scratch.parent / name for name in ("Projects", "Workbench", "Backups")]

    def identity(info):
        return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns]

    try:
        fd = os.open(request, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "r") as handle:
            info = os.fstat(handle.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or info.st_nlink != 1
                or info.st_size > 65536
            ):
                return None
            data = json.loads(handle.read(65537))
            if identity(request.lstat()) != identity(info):
                return None
        outputs = data.get("durable_outputs")
        if (
            data.get("version") != 1
            or data.get("job_id") != job_id
            or data.get("status") != "complete"
            or not isinstance(outputs, list)
            or not 1 <= len(outputs) <= 128
        ):
            return None
        for output in outputs:
            path = Path(output["path"])
            if (
                not path.is_absolute()
                or path.resolve() != path
                or not any(root in path.parents for root in roots)
                or getattr(path.lstat(), "st_flags", 0) & 0x40000000
            ):
                return None
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as handle:
                before = os.fstat(handle.fileno())
                if (
                    not stat.S_ISREG(before.st_mode)
                    or before.st_uid != os.getuid()
                    or getattr(before, "st_flags", 0) & 0x40000000
                    or identity(before) != output["identity"]
                ):
                    return None
                os.fsync(handle.fileno())
                if identity(path.lstat()) != identity(before):
                    return None
        return outputs
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None


def disposable_inventory(root, max_entries=5000, max_seconds=2):
    deadline = time.monotonic() + max_seconds
    pending = [root]
    inventory = []
    try:
        device = root.parent.lstat().st_dev
        while pending:
            if len(inventory) + len(pending) > max_entries or time.monotonic() >= deadline:
                return None
            path = pending.pop()
            info = path.lstat()
            if (
                info.st_uid != os.getuid()
                or info.st_dev != device
                or getattr(info, "st_flags", 0) & 0x40000000
                or not (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode))
                or (stat.S_ISREG(info.st_mode) and info.st_nlink != 1)
                or (stat.S_ISDIR(info.st_mode) and info.st_mode & 0o022)
            ):
                return None
            inventory.append(
                (
                    str(path),
                    info.st_dev,
                    info.st_ino,
                    info.st_size,
                    info.st_mtime_ns,
                    info.st_ctime_ns,
                    info.st_blocks * 512,
                )
            )
            if stat.S_ISDIR(info.st_mode):
                with os.scandir(path) as children:
                    for child in children:
                        if len(inventory) + len(pending) >= max_entries:
                            return None
                        pending.append(Path(child.path))
        return sorted(inventory)
    except OSError:
        return None


def cleanup_managed_disposable(root, receipt, record):
    inventory = disposable_inventory(root)
    if inventory is None or not shutil.rmtree.avoids_symlink_attacks:
        return "retained_unsafe_or_incomplete"
    try:
        opened = subprocess.run(
            ["/usr/sbin/lsof", "-nP", "-Fn", "+D", str(root)],
            capture_output=True,
            text=True,
            timeout=8,
            check=False,
        )
        if opened.returncode != 1 or opened.stdout.strip() or opened.stderr.strip():
            return "retained_open_or_unknown"
        if disposable_inventory(root) != inventory:
            return "retained_changed"
        record["disposable_entries"] = len(inventory)
        record["disposable_allocated_bytes"] = sum(entry[-1] for entry in inventory)
        durable_json(receipt, {**record, "cleanup": "verified_disposable_pending"})
        shutil.rmtree(root)
        return "removed_owned_disposable"
    except (OSError, subprocess.SubprocessError):
        return "retained_cleanup_unverified"


def run_managed(command, scratch, admission=None):
    scratch = scratch.resolve()
    if not command or not scratch.is_dir() or scratch.stat().st_uid != os.getuid():
        raise SystemExit("Require a command and the existing local Scratch directory")
    root = Path(tempfile.mkdtemp(prefix="managed-job-", dir=scratch))
    work, disposable = root / "work", root / "disposable"
    work.mkdir(mode=0o700)
    disposable.mkdir(mode=0o700)
    request = root / "completion.json"
    receipt = BASE / "managed-jobs" / (root.name + ".json")
    record = dict(
        version=1, job_id=root.name, started_at=time.time(), cleanup="retained", admission=admission
    )
    durable_json(receipt, record)
    env = {
        **os.environ,
        "TMPDIR": str(disposable),
        "TMP": str(disposable),
        "TEMP": str(disposable),
        "M4_MANAGED_JOB_ID": root.name,
        "M4_PRESERVED_WORK_DIR": str(work),
        "M4_DISPOSABLE_DIR": str(disposable),
        "M4_COMPLETION_RECEIPT": str(request),
    }
    child = None
    result = None
    try:
        child = subprocess.Popen(
            ["/usr/bin/nice", "-n", "10", *command], env=env, start_new_session=True
        )
        result = child.wait()
        return result
    finally:
        if child is not None:
            terminate_group(child)
        try:
            record.update(
                finished_at=time.time(),
                returncode=result,
                free_bytes_at_end=shutil.disk_usage(scratch).free,
            )
            outputs = durable_job_outputs(request, root.name, scratch) if result == 0 else None
            record["durable_outputs"] = outputs or []
            if outputs:
                record["cleanup"] = cleanup_managed_disposable(disposable, receipt, record)
            else:
                record["cleanup"] = "retained_no_durable_completion"
            durable_json(receipt, record)
        except OSError as error:
            print(
                f"M4 job receipt update failed (errno={error.errno}); "
                f"cleanup={record['cleanup']}. Child exit unchanged; no cleanup retry.",
                file=sys.stderr,
            )


def run_heavy(command, colima, limits, projected_write_gib=None, reserve_gib=35):
    if not command:
        raise SystemExit("Supply the command after --run-heavy")
    if not valid_write_budget(projected_write_gib):
        print(
            "M4 heavy job usage error. Supply a finite nonnegative "
            "--projected-write-gib GIB before --run-heavy.",
            file=sys.stderr,
        )
        return 2
    if not colima and Path(command[0]).name in {"docker", "docker-buildx"}:
        context = (
            command[2]
            if len(command) >= 3 and command[1] == "--context"
            else probe([DOCKER, "context", "show"])
        )
        colima = context == "colima"
    BASE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (BASE / "heavy-job.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("M4 heavy work deferred. Another heavy job owns the Mac.", file=sys.stderr)
            return 75
        reading = host_reading()
        reasons = capacity_reasons(reading, None, False, limits)
        reasons.extend(projected_write_reasons(reading, limits, projected_write_gib, reserve_gib))
        if legacy_build_running():
            reasons.append("A Docker client or builder is already running")
        if colima and not reasons:
            remaining = guest_free_gib()
            if remaining is not None and remaining < limits["guest_gib"]:
                maintain_colima(remaining, limits)
                remaining = guest_free_gib()
            reading = host_reading()
            reasons = capacity_reasons(reading, remaining, True, limits)
            reasons.extend(
                projected_write_reasons(reading, limits, projected_write_gib, reserve_gib)
            )
        if reasons:
            print("M4 heavy work deferred. " + ". ".join(reasons), file=sys.stderr)
            return 75
        scratch = Path.home() / "HQ-AI-Workspace-M4/Scratch"
        result = run_managed(
            command,
            scratch,
            {
                "at": time.time(),
                "free_bytes": reading.get("free_bytes"),
                "projected_write_gib": projected_write_gib,
                "reserve_gib": max(limits["host_gib"], reserve_gib),
            },
        )
        if colima and not legacy_build_running():
            maintain_colima(guest_free_gib(), limits)
        return result


def maintenance_due(now, state, task):
    if now - state.get(f"last_{task}_at", 0) < 6 * 3600:
        return False
    return now >= state.get(f"{task}_retry_at", 0)


def record_maintenance(now, state, task, succeeded):
    failures = f"{task}_failures"
    retry = f"{task}_retry_at"
    if succeeded:
        state[f"last_{task}_at"] = now
        state.pop(failures, None)
        state.pop(retry, None)
    else:
        state[failures] = min(state.get(failures, 0) + 1, 3)
        state[retry] = now + 900 * 2 ** (state[failures] - 1)


def idle_builder():
    return (
        not legacy_build_running() and probe([DOCKER, "--context", "colima", "ps", "--quiet"]) == ""
    )


def old_build_record(value):
    """Support the installed Buildx relative ages and timestamp-format releases."""
    if not isinstance(value, str):
        return False
    age = re.fullmatch(r"([1-9][0-9]{0,5}) (days?|weeks?|months?|years?) ago", value)
    if age:
        return not age[2].startswith("day") or int(age[1]) >= 3
    try:
        # Python 3.9 needs a numeric offset and microsecond precision.
        stamp = datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", value).replace("Z", "+00:00"))
        return (
            stamp.tzinfo is not None
            and stamp.year >= 2000
            and time.time() - stamp.timestamp() >= 72 * 3600
        )
    except (ValueError, OSError, OverflowError):
        return False


def expire_idle_build_cache(limits):
    """Expire old private build layers under the host lock, never image data."""
    base = [DOCKER, "--context", "colima", "buildx"]
    scope = ["--builder", "colima", "--filter", "type=regular"]
    output = probe(base + ["du"] + scope + ["--format", "json"], timeout=30)
    if output is None:
        return False
    try:
        records = [json.loads(line) for line in output.splitlines() if line.strip()]
    except ValueError:
        return False
    # BuildKit refreshes the parent's last use as each dependent is evicted.
    # Freeze old IDs from the idle inventory so a single prune can walk the chain.
    old, regular = [], []
    for record in records:
        if not (
            isinstance(record, dict)
            and record.get("Type") == "regular"
            and record.get("Reclaimable") is True
            and record.get("Shared") is False
            and isinstance(record.get("ID"), str)
            and re.fullmatch("[a-z0-9]{6,64}", record["ID"])
        ):
            continue
        cold = old_build_record(record.get("LastUsedAt"))
        # Only root filesystem outputs of old RUN steps can be mutable.
        # Exclude source snapshots, cache mounts and unknown mutable records.
        root_output = record.get("Mutable") is True and str(record.get("Description")).startswith(
            "mount / from exec /bin/sh -c "
        )
        if cold and (record.get("Mutable") is False or root_output):
            old.append(record["ID"])
        elif record.get("Mutable") is False:
            regular.append(record["ID"])
    for eligible, age_filter in [(old, []), (regular, ["--filter", "until=24h"])]:
        if not eligible:
            continue
        for offset in range(0, len(eligible), 128):
            current = host_reading()
            if (
                current["memory_pressure"] != 1
                or current["load_per_cpu"] >= min(0.60, limits["load_per_cpu"])
                or not idle_builder()
            ):
                return None  # Newly busy. Retry on the next scheduled check.
            ids = "id~=^(" + "|".join(eligible[offset : offset + 128]) + ")$"
            result = probe(
                base
                + ["prune"]
                + scope
                + age_filter
                + [
                    "--filter",
                    ids,
                    "--reserved-space",
                    "2GB",
                    "--max-used-space",
                    "2GB",
                    "--force",
                ],
                timeout=90,
            )
            if result is None:
                return False
    return True


def trim_idle_guest(now, state, limits):
    # APFS can run out while the guest is healthy. Reclaim private layers first,
    # then return discarded blocks even if a heavy job could not be admitted.
    due = maintenance_due(now, state, "build_cache")
    trim_due = maintenance_due(now, state, "guest_trim")
    if not (due or trim_due):
        return
    if probe([COLIMA, "status"]) is None or not idle_builder():
        return
    if due:
        before = host_reading()["free_gib"]
        success = expire_idle_build_cache(limits)
        if success is None:
            return
        record_maintenance(now, state, "build_cache", success)
        if not idle_builder():
            return
        if success and now >= state.get("guest_trim_retry_at", 0):
            trim_due = True
    if trim_due:
        trim = [COLIMA, "ssh", "--", "sudo", "-n", "fstrim", "/var/lib/docker"]
        trimmed = probe(trim, timeout=90) is not None
        record_maintenance(now, state, "guest_trim", trimmed)
        if due and success and trimmed:
            after = host_reading()["free_gib"]
            print(f"Idle build cache maintenance. M4 free space {before:.2f} to {after:.2f} GiB.")


def claude_cache_matches(cache):
    # Claude on this host uses Homebrew uv 0.11.8. An incompatible prune can
    # treat another version's buckets as obsolete. Skip unfamiliar layouts.
    if not (probe(["/opt/homebrew/bin/uv", "--version"]) or "").startswith("uv 0.11.8 "):
        return False
    known = {
        ".gitignore",
        ".lock",
        "CACHEDIR.TAG",
        "archive-v0",
        "builds-v0",
        "environments-v2",
        "interpreter-v4",
        "sdists-v9",
        "simple-v21",
        "wheels-v6",
    }
    entries = list(cache.iterdir())
    return (
        all(e.name in known and not e.is_symlink() for e in entries)
        and (cache / "wheels-v6").is_dir()
    )


def maintain_idle_space(now, state, reading, warning, limits):
    if (
        reading["free_gib"] >= warning
        or reading["memory_pressure"] != 1
        or reading["load_per_cpu"] >= min(0.60, limits["load_per_cpu"])
    ):
        return
    with (BASE / "heavy-job.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        if legacy_build_running():
            return
        trim_idle_guest(now, state, limits)
        for key, relative in (
            ("cache_maintenance", ".cache/uv"),
            ("claude_uv_cache", "Library/Application Support/Claude/uv-runtime/cache"),
        ):
            if not maintenance_due(now, state, key):
                continue
            cache = Path.home() / relative
            marker = cache / "CACHEDIR.TAG"
            try:
                if cache.resolve() != cache or marker.is_symlink() or not marker.is_file():
                    continue
                if cache.stat().st_uid != os.getuid():
                    continue
                if key == "claude_uv_cache" and not claude_cache_matches(cache):
                    continue
                with marker.open("rb") as handle:
                    if handle.read(43) != b"Signature: 8a477f597d28d172789f06886806bc55":
                        continue
            except (OSError, RuntimeError):
                continue
            current = host_reading()
            if current["free_gib"] >= warning or current["memory_pressure"] != 1:
                return
            if (
                current["load_per_cpu"] >= min(0.60, limits["load_per_cpu"])
                or legacy_build_running()
            ):
                return
            command = [
                "/usr/bin/nice",
                "-n",
                "19",
                "/opt/homebrew/bin/uv",
                "cache",
                "prune",
                "--offline",
                "--cache-dir",
                str(cache),
            ]
            if current["free_gib"] < limits["host_gib"]:
                command.append("--ci")
            # uv takes its own lock. A busy cache must not delay the other on retry.
            failure = {}
            succeeded = probe(command, timeout=120, failure=failure) is not None
            record_maintenance(now, state, key, succeeded)
            if succeeded:
                state.pop(f"{key}_last_error", None)
                print(f'{key} finished. M4 free space {host_reading()["free_gib"]:.1f} GiB.')
            else:
                state[f"{key}_last_error"] = {"at": now, **failure}
                print(f"{key} failed. {json.dumps(failure, sort_keys=True)}")


def request_shutdown(signum, _frame):
    raise SystemExit(128 + signum)


def load_json(path, default):
    try:
        return json.loads(path.read_text())
    except FileNotFoundError:
        return default


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--status", action="store_true", help="Print current reading and alert state"
    )
    parser.add_argument(
        "--simulate-free-gib", type=float, help="Dry run: do not notify or change alert state"
    )
    parser.add_argument(
        "--simulate-previous-level",
        choices=("ok", "warning", "critical"),
        help="Dry run against this previous alert level",
    )
    parser.add_argument(
        "--simulate-last-notice-hours",
        type=float,
        help="Dry run against a notice sent this many hours ago",
    )
    parser.add_argument(
        "--colima", action="store_true", help="Require room on the running Colima Docker disk"
    )
    parser.add_argument(
        "--agent-hook", action="store_true", help="Check AI shell calls for unguarded builds"
    )
    parser.add_argument(
        "--run-heavy",
        nargs=argparse.REMAINDER,
        help="Run a heavy job at reduced priority with exclusive M4 capacity",
    )
    parser.add_argument(
        "--projected-write-gib",
        type=float,
        help="Required conservative host-write upper bound; place before --run-heavy",
    )
    parser.add_argument(
        "--compare-copies",
        nargs=2,
        metavar=("FIRST", "SECOND"),
        help="Read-only exact file comparison",
    )
    parser.add_argument(
        "--run-m2-temp",
        nargs=argparse.REMAINDER,
        help="Isolate an M2 foreground temporary job in its own Scratch folder",
    )
    args = parser.parse_args()
    if args.compare_copies is not None:
        code = compare_copies(*args.compare_copies)
        print(("identical", "different", "unverified")[code])
        return code
    if args.run_m2_temp is not None:
        scratch = Path.home() / "HQ-AI-Workspace-M2/Scratch"
        if (
            (Path.home() / "HQ-AI-Workspace-M4").exists()
            or args.colima
            or args.run_heavy is not None
        ):
            raise SystemExit("Use the existing guarded M4 entry point for heavy work")
        signal.signal(signal.SIGTERM, request_shutdown)
        signal.signal(signal.SIGHUP, request_shutdown)
        command = args.run_m2_temp
        return run_owned(command[1:] if command[:1] == ["--"] else command, scratch)
    if args.agent_hook:
        return hook_command()
    cfg = load_json(CONFIG, {})
    warning = float(cfg.get("warning_gib", 35))
    critical = float(cfg.get("critical_gib", 15))
    reset = float(cfg.get("reset_gib", 40))
    repeat_hours = float(cfg.get("repeat_hours", 24))
    if not (0 < critical < warning < reset and repeat_hours > 0):
        raise SystemExit("Invalid storage thresholds in " + str(CONFIG))
    limits = {
        "host_gib": float(cfg.get("heavy_job_host_gib", 24)),
        "guest_gib": float(cfg.get("heavy_job_colima_gib", 12)),
        "load_per_cpu": float(cfg.get("heavy_job_load_per_cpu", 0.75)),
    }
    if not (
        limits["host_gib"] >= critical
        and limits["guest_gib"] > 0
        and 0 < limits["load_per_cpu"] <= 1
    ):
        raise SystemExit("Invalid heavy job capacity settings in " + str(CONFIG))
    if args.run_heavy is not None:
        command = args.run_heavy
        if command[:1] == ["--"]:
            command = command[1:]
        signal.signal(signal.SIGTERM, request_shutdown)
        return run_heavy(command, args.colima, limits, args.projected_write_gib, warning)
    reading = host_reading() if args.simulate_free_gib is None else {}
    free = args.simulate_free_gib if args.simulate_free_gib is not None else reading["free_gib"]
    level = "critical" if free < critical else "warning" if free < warning else "ok"
    state = load_json(STATE, {"last_level": "ok", "last_notice_at": 0})
    now = time.time()
    if args.simulate_previous_level is not None:
        state["last_level"] = args.simulate_previous_level
    if args.simulate_last_notice_hours is not None:
        state["last_notice_at"] = now - args.simulate_last_notice_hours * 3600
    previous = state.get("last_level", "ok")
    due = level != "ok" and (
        level != previous or now - float(state.get("last_notice_at", 0)) >= repeat_hours * 3600
    )
    message = (
        f"{free:.1f} GiB free. Heavy AI jobs require {limits['host_gib']:g} GiB and idle resources."
    )
    result = {
        **reading,
        "free_gib": round(free, 2),
        "level": level,
        "notify": due,
        "warning_gib": warning,
        "critical_gib": critical,
        "reset_gib": reset,
        "config": str(CONFIG),
        "heavy_job_limits": limits,
    }
    if args.colima and args.simulate_free_gib is None:
        result["colima_docker_free_gib"] = guest_free_gib()
        result["heavy_job_defer_reasons"] = capacity_reasons(
            reading, result["colima_docker_free_gib"], True, limits
        )
    if args.simulate_free_gib is not None or args.status:
        print(json.dumps(result, sort_keys=True))
    if args.simulate_free_gib is not None or args.status:
        return
    # Hysteresis: a warning is re-armed only after free space exceeds reset.
    if level == "ok" and free >= reset:
        state.update(last_level="ok", last_notice_at=0)
    elif due:
        subprocess.run(
            [
                "/usr/bin/osascript",
                "-e",
                'display notification ' + json.dumps(message) + ' with title "M4 storage warning"',
            ],
            check=False,
            timeout=10,
        )
        state.update(last_level=level, last_notice_at=now)
        print(f"{level}: {message}")
    elif level != "ok":
        state["last_level"] = level
    BASE.mkdir(mode=0o700, parents=True, exist_ok=True)
    maintain_idle_space(now, state, reading, warning, limits)
    before_allocation = host_reading()
    allocation = allocation_snapshot()
    allocation["host_before"] = before_allocation
    allocation["host_after"] = host_reading()
    record_allocation(state, allocation)
    tmp = STATE.with_suffix(".tmp")
    state["last_reading"] = allocation["host_after"]
    tmp.write_text(json.dumps(state) + "\n")
    os.chmod(tmp, 0o600)
    tmp.replace(STATE)


if __name__ == "__main__":
    sys.exit(main())
