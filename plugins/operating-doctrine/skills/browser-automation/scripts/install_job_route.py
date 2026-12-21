#!/usr/bin/env python3
"""Install or restore the shared entry point without restarting any live client.

The existing protected bootstrap is retained byte-for-byte in an owner-only
backup. Future invocations use the facade; existing MCP processes keep running.
The skill's normal producer must build and verify the runtime before this step.
"""

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shlex
import socket
import stat
import sys
import tempfile

from chrome_job_window import existing_signed_in_profile, chrome_is_running
from aqua_cleanup import AquaCleanup
from chrome_identity import snapshot as selected_snapshot


class InstallRefusal(Exception):
    pass


def digest(data):
    return hashlib.sha256(data).hexdigest()


def verified_runtime(root):
    root = Path(root).resolve()
    manifest = {}
    for line in (root / "checksums.sha256").read_text().splitlines():
        sha, name = line.split(None, 1)
        manifest[name.removeprefix("./")] = sha
    for name in (
        "browser_jobs.py",
        "chrome_job_window.py",
        "chrome_identity.py",
        "job_transport.py",
        "owned_pages.js",
        "identity_probe.js",
        "browser_lifecycle.py",
        "browser_window_cleanup.py",
        "install_browser_lifecycle.py",
        "aqua_cleanup.py",
        "chrome_exact_cleanup.swift",
        "owned_pages_v2.js",
        "relay_bridge.cjs",
        "relay_broker.cjs",
        "relay_claims.cjs",
        "relay_facade.py",
        "relay_ownership.py",
        "relay_rpc.py",
    ):
        relative = "scripts/" + name
        path = root / relative
        if (
            path.is_symlink()
            or not path.is_file()
            or digest(path.read_bytes()) != manifest.get(relative)
        ):
            raise InstallRefusal("runtime_artifact_mismatch")
    return root


def atomic(path, data, mode):
    fd, temp = tempfile.mkstemp(prefix=".browser-route-", dir=path.parent)
    try:
        os.fchmod(fd, mode)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def install(
    settings,
    runtime,
    destination,
    interpreter,
    identity_check=existing_signed_in_profile,
    running=chrome_is_running,
):
    runtime = verified_runtime(runtime)
    destination = Path(destination).absolute()
    interpreter = Path(interpreter)
    entry = Path(settings["launcher"])
    if settings["host"] != socket.gethostname() or not entry.is_absolute():
        raise InstallRefusal("assigned_host_required")
    identity_check(settings["profile"], settings["expected_account"])
    if not running():
        raise InstallRefusal("existing_browser_required")
    if (
        not interpreter.is_absolute()
        or not interpreter.is_file()
        or not os.access(interpreter, os.X_OK)
    ):
        raise InstallRefusal("python_interpreter_required")
    if entry.is_symlink() or destination.is_symlink() or entry.stat().st_uid != os.geteuid():
        raise InstallRefusal("owned_regular_entry_required")
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if destination.parent.is_symlink() or destination.parent.stat().st_uid != os.geteuid():
        raise InstallRefusal("private_configuration_directory_required")
    os.chmod(destination.parent, 0o700)
    lock_path = Path(settings["bootstrap_lock"])
    lock_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        expected = settings["launcher_sha256"]
        backup = destination.parent / ("protected-bootstrap-" + expected[:16] + ".sh")
        config = {**settings, "launcher": str(backup)}
        config_bytes = (json.dumps(config, sort_keys=True, indent=2) + "\n").encode()
        command = [
            str(interpreter),
            str(runtime / "scripts/browser_jobs.py"),
            "--config",
            str(destination),
        ]
        wrapper = (
            "#!/bin/sh\n[ \"$#\" -eq 0 ] || exit 2\nexec "
            + " ".join(shlex.quote(x) for x in command)
            + "\n"
        ).encode()
        old = entry.read_bytes()
        if old == wrapper:
            if (
                backup.is_symlink()
                or destination.read_bytes() != config_bytes
                or digest(backup.read_bytes()) != expected
            ):
                raise InstallRefusal("installed_route_drift")
            return {"changed": False, "entry": str(entry), "backup": str(backup)}
        if digest(old) != expected:
            raise InstallRefusal("protected_bootstrap_changed")
        if destination.exists() and destination.read_bytes() != config_bytes:
            raise InstallRefusal("configuration_conflict")
        if backup.exists():
            if backup.is_symlink() or digest(backup.read_bytes()) != expected:
                raise InstallRefusal("backup_conflict")
        else:
            atomic(backup, old, 0o700)
        original_mode = stat.S_IMODE(entry.stat().st_mode)
        rollback = {
            "entry": str(entry),
            "backup": str(backup),
            "original_sha256": expected,
            "original_mode": original_mode,
            "installed_sha256": digest(wrapper),
        }
        atomic(destination, config_bytes, 0o600)
        atomic(
            destination.with_suffix(".rollback.json"),
            (json.dumps(rollback, sort_keys=True) + "\n").encode(),
            0o600,
        )
        # This is the sole activation write, after the private bootstrap/config
        # are ready. It changes future starts, never any running transport.
        atomic(entry, wrapper, 0o700)
        return {"changed": True, "entry": str(entry), "backup": str(backup)}
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def rollback(destination):
    path = Path(destination)
    config = json.loads(path.read_text())
    fd = os.open(config["bootstrap_lock"], os.O_RDWR | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        record = json.loads(path.with_suffix(".rollback.json").read_text())
        entry, backup = Path(record["entry"]), Path(record["backup"])
        if entry.is_symlink() or backup.is_symlink() or entry.stat().st_uid != os.geteuid():
            raise InstallRefusal("owned_regular_entry_required")
        if (
            digest(entry.read_bytes()) != record["installed_sha256"]
            or digest(backup.read_bytes()) != record["original_sha256"]
        ):
            raise InstallRefusal("rollback_drift")
        atomic(entry, backup.read_bytes(), record["original_mode"])
        return {"restored": True, "entry": str(entry)}
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def owned_bytes(path):
    info = path.lstat()
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.geteuid()
        or info.st_mode & 0o022
        or info.st_nlink != 1
    ):
        raise InstallRefusal("owned_regular_entry_required")
    return path.read_bytes()


def archived_binding(data, destination):
    """Accept only the original four-argument facade and an intact produced runtime."""
    prefix = b'#!/bin/sh\n[ "$#" -eq 0 ] || exit 2\nexec '
    command = shlex.split(data.removeprefix(prefix).decode())
    if (
        len(command) != 4
        or command[2:] != ["--config", str(destination)]
        or data != prefix + shlex.join(command).encode() + b"\n"
        or not Path(command[0]).is_absolute()
        or not Path(command[0]).is_file()
        or not os.access(command[0], os.X_OK)
    ):
        raise InstallRefusal("archived_wrapper_mismatch")
    script = Path(command[1])
    if script.parts[-2:] != ("scripts", "browser_jobs.py") or str(script.resolve()) != command[1]:
        raise InstallRefusal("archived_runtime_path_invalid")
    root = script.parents[1]
    # Historical manifests predate some current modules. Check every listed
    # artifact and require the entry script, without relaxing verified_runtime.
    manifest = owned_bytes(root / "checksums.sha256")
    checked = set()
    for line in manifest.decode().splitlines():
        checksum, name = line.split(None, 1)
        path = root / name
        if (
            Path(name).is_absolute()
            or ".." in Path(name).parts
            or path.resolve() != path
            or digest(owned_bytes(path)) != checksum
        ):
            raise InstallRefusal("archived_runtime_mismatch")
        checked.add(path)
    required = {
        script,
        script.with_name("chrome_job_window.py"),
        script.with_name("job_transport.py"),
    }
    if not required <= checked or any(
        path not in checked for path in script.parent.iterdir() if path.name != "__pycache__"
    ):
        raise InstallRefusal("archived_runtime_incomplete")
    return command[0]


def restore_recorded_entry(destination, before, after):
    """Restore exact archived bytes authenticated by the existing rollback record."""
    destination = Path(destination).absolute()
    config_bytes = owned_bytes(destination)
    config = json.loads(config_bytes)
    if config["host"] != socket.gethostname():
        raise InstallRefusal("assigned_host_required")
    fd = os.open(config["bootstrap_lock"], os.O_RDWR | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        receipt = destination.with_suffix(".rollback.json")
        receipt_bytes = owned_bytes(receipt)
        record = json.loads(receipt_bytes)
        entry = Path(record["entry"])
        backup = Path(record["backup"])
        archived = owned_bytes(before)
        current = owned_bytes(entry)
        if (
            not entry.is_absolute()
            or backup != Path(config["launcher"])
            or record["original_sha256"] != config["launcher_sha256"]
            or digest(owned_bytes(backup)) != record["original_sha256"]
            or digest(archived) != record["installed_sha256"]
            or current != owned_bytes(after)
            or entry.samefile(after)
            or archived == current
            or archived_binding(archived, destination) != archived_binding(current, destination)
        ):
            raise InstallRefusal("recorded_entry_mismatch")
        saved = Path(tempfile.mkdtemp(prefix="entry-recovery-", dir=destination.parent))
        atomic(saved / "entry.sh", current, 0o700)
        atomic(saved / "config.json", config_bytes, 0o600)
        atomic(saved / "rollback.json", receipt_bytes, 0o600)
        if (
            owned_bytes(destination) != config_bytes
            or owned_bytes(receipt) != receipt_bytes
            or digest(owned_bytes(backup)) != record["original_sha256"]
            or owned_bytes(entry) != current
        ):
            raise InstallRefusal("route_changed_during_restore")
        atomic(entry, archived, 0o700)
        return {"restored": True, "entry": str(entry), "saved": str(saved)}
    finally:
        os.close(fd)


def upgrade(
    destination,
    runtime,
    interpreter,
    relay_settings=None,
    enable_relay_v2=False,
    browser_selection=None,
    idle_standby=False,
):
    if enable_relay_v2 and relay_settings is None:
        raise InstallRefusal("relay_configuration_required")
    """Update future facades only, preserving the original bootstrap/rollback."""
    runtime = verified_runtime(runtime)
    if idle_standby and '"--idle-standby"' not in (runtime / "scripts/browser_jobs.py").read_text():
        raise InstallRefusal("standby_runtime_required")
    destination = Path(destination)
    config = json.loads(destination.read_text())
    interpreter = Path(interpreter)
    if (
        not interpreter.is_absolute()
        or not interpreter.is_file()
        or not os.access(interpreter, os.X_OK)
    ):
        raise InstallRefusal("python_interpreter_required")
    if config["host"] != socket.gethostname():
        raise InstallRefusal("assigned_host_required")
    fd = os.open(config["bootstrap_lock"], os.O_RDWR | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        config = json.loads(destination.read_text())
        if browser_selection is not None:
            config["browser_selection"] = browser_selection
            identity = selected_snapshot(config)
            existing_signed_in_profile(
                config["profile"], config["expected_account"], identity["chrome_data"]
            )
        rollback_path = destination.with_suffix(".rollback.json")
        record = json.loads(rollback_path.read_text())
        entry, backup = Path(record["entry"]), Path(record["backup"])
        if (
            entry.is_symlink()
            or backup.is_symlink()
            or entry.stat().st_uid != os.geteuid()
            or digest(entry.read_bytes()) != record["installed_sha256"]
            or digest(backup.read_bytes()) != record["original_sha256"]
        ):
            raise InstallRefusal("upgrade_drift")
        wrapper = (
            "#!/bin/sh\n[ \"$#\" -eq 0 ] || exit 2\nexec "
            + shlex.join(
                [
                    str(interpreter),
                    str(runtime / "scripts/browser_jobs.py"),
                    "--config",
                    str(destination.absolute()),
                    *(["--idle-standby"] if idle_standby else []),
                ]
            )
            + "\n"
        ).encode()
        if relay_settings is not None:
            if set(relay_settings) != {
                "node",
                "bundle",
                "bundle_sha256",
                "helper",
                "helper_sha256",
            }:
                raise InstallRefusal("relay_configuration_invalid")
            node, bundle = (Path(relay_settings[key]) for key in ("node", "bundle"))
            if (
                not node.is_absolute()
                or not os.access(node, os.X_OK)
                or not bundle.is_absolute()
                or not bundle.is_file()
                or digest(bundle.read_bytes()) != relay_settings["bundle_sha256"]
            ):
                raise InstallRefusal("relay_dependencies_unverified")
            state = Path(config["state_dir"]).expanduser()
            AquaCleanup(
                relay_settings["helper"], relay_settings["helper_sha256"], state
            ).inventory()
            config["relay_v2"] = {**relay_settings, "enabled": enable_relay_v2}
        changed = entry.read_bytes() != wrapper
        if changed:
            atomic(entry, wrapper, 0o700)
            record["installed_sha256"] = digest(wrapper)
            atomic(rollback_path, (json.dumps(record, sort_keys=True) + "\n").encode(), 0o600)
        if relay_settings is not None or browser_selection is not None:
            atomic(destination, (json.dumps(config, sort_keys=True) + "\n").encode(), 0o600)
        return {"changed": changed, "entry": str(entry), "existing_transports_untouched": True}
    finally:
        os.close(fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings", type=Path)
    parser.add_argument("--runtime", type=Path)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--python", type=Path)
    parser.add_argument("--rollback", action="store_true")
    parser.add_argument("--upgrade", action="store_true")
    parser.add_argument(
        "--idle-standby",
        action="store_true",
        help=(
            "Use with --upgrade only. Keep the versioned runtime in place while clients "
            "are connected. Waking workers reload that runtime, configuration and policy "
            "from disk. Removing them or making incompatible changes disconnects the client."
        ),
    )
    parser.add_argument("--relay-v2-settings", type=Path)
    parser.add_argument("--enable-experimental-relay-v2", action="store_true")
    parser.add_argument("--browser-selection", type=Path)
    parser.add_argument(
        "--restore-recorded-entry",
        nargs=2,
        type=Path,
        metavar=("BEFORE", "AFTER"),
        help="Restore a recorded facade from independently archived before and after wrappers.",
    )
    args = parser.parse_args()
    if args.restore_recorded_entry and any(
        value
        for key, value in vars(args).items()
        if key not in ("config", "restore_recorded_entry")
    ):
        parser.error("--restore-recorded-entry accepts only --config")
    if args.idle_standby and (not args.upgrade or args.rollback):
        parser.error("--idle-standby requires --upgrade without --rollback")
    try:
        if args.restore_recorded_entry:
            report = restore_recorded_entry(args.config, *args.restore_recorded_entry)
        elif args.rollback:
            report = rollback(args.config)
        elif args.upgrade:
            relay_settings = (
                json.loads(args.relay_v2_settings.read_text()) if args.relay_v2_settings else None
            )
            report = upgrade(
                args.config,
                args.runtime,
                args.python,
                relay_settings,
                args.enable_experimental_relay_v2,
                json.loads(args.browser_selection.read_text()) if args.browser_selection else None,
                idle_standby=args.idle_standby,
            )
        else:
            if not all((args.settings, args.runtime, args.python)):
                raise InstallRefusal("installation_arguments_required")
            report = install(
                json.loads(args.settings.read_text()), args.runtime, args.config, args.python
            )
        print(json.dumps(report))
        return 0
    except Exception:
        # Never echo protected source, configuration contents or exception text.
        print(
            "Browser route installation refused; verify the assigned host, signed-in profile, pinned source, producer artifact and private backup",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
