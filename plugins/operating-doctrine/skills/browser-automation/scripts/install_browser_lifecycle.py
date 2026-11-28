#!/usr/bin/env python3
"""Install stable user hooks on either Mac, and the M2-only 15 minute sweep."""

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shlex
import subprocess
import sys

from browser_lifecycle import atomic_json
from install_job_route import atomic, verified_runtime

SWEEP_INTERVAL = 60


def merge_hooks(path, command, surface):
    document = json.loads(path.read_text()) if path.exists() else {}
    if surface == "factory":
        hooks = document
        # Factory stops reading settings.json hooks once hooks.json exists.
        settings = path.with_name("settings.json")
        if not path.exists() and settings.exists():
            hooks.update(json.loads(settings.read_text()).get("hooks", {}))
    else:
        hooks = document.setdefault("hooks", {})
    for event in ("PreToolUse", "PostToolUse", "Stop", "SessionEnd"):
        groups = hooks.setdefault(event, [])
        for group in groups:
            group["hooks"] = [
                hook
                for hook in group.get("hooks", [])
                if "ep-browser-window-cleanup" not in hook.get("command", "")
            ]
        groups[:] = [group for group in groups if group.get("hooks")]
        group = {
            "hooks": [
                {
                    "type": "command",
                    "command": command,
                    "timeout": 3 if surface == "codex" and event == "SessionEnd" else 160,
                }
            ]
        }
        if event == "PreToolUse":
            group["matcher"] = ".*"
        elif event == "PostToolUse":
            group["matcher"] = ".*"
        groups.append(group)
    atomic_json(path, document)


def install(
    runtime,
    interpreter,
    home,
    ssh_target=None,
    remote_runtime=None,
    remote_python=None,
    route_config=None,
    load=False,
):
    runtime = verified_runtime(runtime)
    home = Path(home)
    interpreter = str(Path(interpreter).resolve())
    if not Path(interpreter).is_file() or not os.access(interpreter, os.X_OK):
        raise ValueError("python_required")
    config_dir = home / ".config/expert-partners/browser-jobs"
    config_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    route_config = Path(route_config or config_dir / "route.json")
    host_runtime = Path(remote_runtime or runtime)
    command = [
        str(remote_python or interpreter),
        str(host_runtime / "scripts/browser_lifecycle.py"),
        "--config",
        str(route_config),
        "--request",
    ]
    settings = {"command": command}
    if ssh_target:
        settings["ssh_target"] = ssh_target
    atomic_json(config_dir / "lifecycle.json", settings)
    executable = home / ".local/bin/ep-browser-window-cleanup"
    executable.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # This stable path survives old pinned marketplace plugin versions.
    atomic(
        executable,
        (
            "#!/bin/sh\nexport EP_NATIVE_TAB_TRACKING=1\nexec "
            + shlex.join([interpreter, str(runtime / "scripts/browser_window_cleanup.py")])
            + ' "$@"\n'
        ).encode(),
        0o700,
    )
    for surface, path in (
        ("factory", home / ".factory/hooks.json"),
        ("claude", home / ".claude/settings.json"),
        ("codex", home / ".codex/hooks.json"),
    ):
        merge_hooks(path, shlex.quote(str(executable)), surface)
    report = {
        "user_hooks": ["factory", "claude", "codex"],
        "entry": str(executable),
        "browser_host": not bool(ssh_target),
    }
    if not ssh_target:
        config = json.loads(route_config.read_text())
        packaged = {}
        for line in (runtime / "checksums.sha256").read_text().splitlines():
            digest, name = line.split(None, 1)
            packaged[name.removeprefix("./")] = digest
        assets = [
            "scripts/native_tab_ownership.py",
            "scripts/native_tab_host.py",
            "scripts/chrome_profile_state.py",
            "observer/manifest.json",
            "observer/background.js",
            "observer/proof.html",
            "observer/proof.js",
            "observer/refresh.html",
            "observer/refresh.js",
        ]
        for name in assets:
            path = runtime / name
            if path.is_symlink() or hashlib.sha256(path.read_bytes()).hexdigest() != packaged.get(
                name
            ):
                raise ValueError("native_browser_asset_mismatch")
        observer_home = home / ".local/share/expert-partners/browser-tab-observer"
        observer_home.mkdir(parents=True, exist_ok=True, mode=0o700)
        for name in assets:
            if name.startswith("observer/"):
                atomic(observer_home / Path(name).name, (runtime / name).read_bytes(), 0o600)
        atomic_json(
            observer_home / ".installed-source.json",
            {
                "runtime": str(runtime),
                "checksums": {
                    name: packaged[name] for name in assets if name.startswith("observer/")
                },
            },
        )
        observer = json.loads((runtime / "observer/manifest.json").read_text())
        public = base64.b64decode(observer["key"])
        observer_id = "".join(chr(97 + int(c, 16)) for c in hashlib.sha256(public).hexdigest()[:32])
        native_entry = home / ".local/bin/ep-browser-tab-host"
        atomic(
            native_entry,
            (
                "#!/bin/sh\nexec "
                + shlex.join([interpreter, str(runtime / "scripts/native_tab_host.py")])
                + ' "$@"\n'
            ).encode(),
            0o700,
        )
        native_manifest = (
            home
            / "Library/Application Support/Google/Chrome/NativeMessagingHosts/com.expertpartners.browser_tab_observer.json"
        )
        native_manifest.parent.mkdir(parents=True, exist_ok=True)
        atomic(
            native_manifest,
            json.dumps(
                {
                    "name": "com.expertpartners.browser_tab_observer",
                    "description": "AI tab ownership metadata",
                    "path": str(native_entry),
                    "type": "stdio",
                    "allowed_origins": ["chrome-extension://" + observer_id + "/"],
                }
            ).encode(),
            0o600,
        )
        profile_config = home / ".config/expert-partners/chrome-profile-state/config.json"
        if profile_config.exists():
            profile = json.loads(profile_config.read_text())
            profile.update(tab_route_config=str(route_config), observer_extension_id=observer_id)
            atomic_json(profile_config, profile)
        report.update(observer_id=observer_id, observer_path=str(observer_home))
        log = Path(config["state_dir"]) / "sweep-cleanup.log"
        plist = home / "Library/LaunchAgents/com.expertpartners.browser-window-sweep.plist"
        plist.parent.mkdir(parents=True, exist_ok=True)
        atomic(
            plist,
            plistlib.dumps(
                {
                    "Label": "com.expertpartners.browser-window-sweep",
                    "ProgramArguments": [
                        interpreter,
                        str(runtime / "scripts/browser_lifecycle.py"),
                        "--config",
                        str(route_config),
                        "--sweep-unowned",
                    ],
                    "StartInterval": SWEEP_INTERVAL,
                    "StandardOutPath": str(log),
                    "StandardErrorPath": str(log),
                    "ProcessType": "Background",
                }
            ),
            0o600,
        )
        report["launch_agent"] = str(plist)
        if load:
            domain = "gui/" + str(os.getuid())
            subprocess.run(
                ["/bin/launchctl", "bootout", domain, str(plist)], capture_output=True, check=False
            )
            subprocess.run(
                ["/bin/launchctl", "bootstrap", domain, str(plist)], capture_output=True, check=True
            )
            report["loaded"] = True
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", required=True, type=Path)
    parser.add_argument("--python", required=True, type=Path)
    parser.add_argument("--home", type=Path, default=Path.home())
    parser.add_argument("--ssh-target")
    parser.add_argument("--remote-runtime", type=Path)
    parser.add_argument("--remote-python", type=Path)
    parser.add_argument("--route-config", type=Path)
    parser.add_argument("--load", action="store_true")
    args = parser.parse_args()
    try:
        print(
            json.dumps(
                install(
                    args.runtime,
                    args.python,
                    args.home,
                    args.ssh_target,
                    args.remote_runtime,
                    args.remote_python,
                    args.route_config,
                    args.load,
                )
            )
        )
        return 0
    except Exception:
        print(
            "Browser lifecycle installation incomplete. Check produced runtime, route configuration and user hook files.",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
