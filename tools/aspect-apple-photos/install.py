"""Install an immutable tooling release and a private five-minute LaunchAgent."""

import argparse
import hashlib
import os
from pathlib import Path
import plistlib
import subprocess
import sys

from apple_photos_state import private_directory
from run import DEFAULT_RUNTIME


LABEL = "com.expertpartners.aspect-apple-photos"
FILES = ("apple_photos_adapter.py", "apple_photos_native.py", "apple_photos_state.py", "run.py")


def launch_agent(python, release, runtime):
    return {
        "Label": LABEL,
        "ProgramArguments": [str(python), str(release / "run.py"), "--runtime", str(runtime)],
        "RunAtLoad": True,
        "StartInterval": 300,
        "Umask": 0o077,
        "ProcessType": "Background",
        "LowPriorityIO": True,
        "Nice": 10,
        "StandardOutPath": str(runtime / "last-run.log"),
        "StandardErrorPath": str(runtime / "last-error.log"),
    }


def install(source, runtime, python, agents, activate=False):
    private_directory(runtime)
    releases = runtime / "releases"
    private_directory(releases)
    digest = hashlib.sha256()
    for name in FILES:
        digest.update(name.encode())
        digest.update((source / name).read_bytes())
    release = releases / digest.hexdigest()
    private_directory(release)
    for name in FILES:
        target = release / name
        data = (source / name).read_bytes()
        if target.is_symlink():
            raise ValueError("Unsafe immutable release file")
        if target.exists():
            if target.read_bytes() != data:
                raise RuntimeError("Immutable release drift")
        else:
            target.write_bytes(data)
            target.chmod(0o600)
    for name in ("last-run.log", "last-error.log"):
        path = runtime / name
        if path.is_symlink():
            raise ValueError("Unsafe runtime log")
        path.touch(mode=0o600, exist_ok=True)
        path.chmod(0o600)
    agents.mkdir(parents=True, exist_ok=True)
    plist = agents / (LABEL + ".plist")
    if plist.exists() or plist.is_symlink():
        raise FileExistsError("Existing LaunchAgent must be reconciled, not replaced")
    with plist.open("xb") as handle:
        plistlib.dump(launch_agent(python, release, runtime), handle)
    plist.chmod(0o600)
    if activate:
        subprocess.run(["launchctl", "bootstrap", f"gui/{os.getuid()}", str(plist)], check=True)
    return plist


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, default=DEFAULT_RUNTIME)
    parser.add_argument("--python", type=Path, default=Path(sys.executable))
    parser.add_argument("--activate", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    install(
        Path(__file__).parent,
        args.runtime,
        args.python,
        Path.home() / "Library/LaunchAgents",
        args.activate,
    )


if __name__ == "__main__":
    main()
