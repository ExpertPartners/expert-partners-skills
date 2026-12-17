"""Private runtime persistence for the Apple Photos adapter, not a company tracker."""

from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import stat
import tempfile


def private_directory(path: Path) -> None:
    if path.is_symlink():
        raise ValueError("Runtime directory cannot be a symbolic link")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    value = path.stat()
    if value.st_uid != os.getuid() or stat.S_IMODE(value.st_mode) != 0o700:
        raise ValueError("Runtime directory must be owned by this user with mode 0700")


def atomic_json(path: Path, value: dict) -> None:
    if path.is_symlink() or (
        path.exists() and (not path.is_file() or path.stat().st_uid != os.getuid())
    ):
        raise ValueError("Unsafe runtime state file")
    fd, name = tempfile.mkstemp(prefix=".checkpoint-", dir=path.parent)
    scratch = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(
                value,
                out,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            )
            out.write("\n")
            out.flush()
            os.fsync(out.fileno())
        os.replace(scratch, path)
        directory_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        scratch.unlink(missing_ok=True)


class RuntimeState:
    def __init__(self, directory: Path):
        private_directory(directory)
        self.directory = directory
        self.path = directory / "state.json"
        self.marker = directory / "initialized.json"

    @contextmanager
    def locked(self):
        flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(self.directory / "run.lock", flags, 0o600)
        try:
            value = os.fstat(fd)
            if (
                not stat.S_ISREG(value.st_mode)
                or value.st_uid != os.getuid()
                or stat.S_IMODE(value.st_mode) != 0o600
            ):
                raise ValueError("Unsafe runtime lock file")
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield self
        finally:
            os.close(fd)

    def initialize(self, config: dict) -> dict:
        if any(p.exists() or p.is_symlink() for p in (self.marker, self.path)):
            raise FileExistsError("Runtime state already exists; initialization is not a reset")
        state = {"runtime_schema": 1, "config": config, "catalog": {}, "native": {}}
        atomic_json(self.path, state)
        atomic_json(self.marker, {"runtime_schema": 1})
        return state

    def load(self) -> dict:
        if not self.marker.is_file():
            raise RuntimeError("Runtime state is not initialized; no implicit baseline")
        if not self.path.is_file():
            raise RuntimeError("Initialized runtime state is missing; recovery is required")
        for path in (self.path, self.marker):
            value = path.lstat()
            if (
                not stat.S_ISREG(value.st_mode)
                or value.st_uid != os.getuid()
                or stat.S_IMODE(value.st_mode) != 0o600
            ):
                raise ValueError("Runtime state must be an owned regular mode-0600 file")
        if json.loads(self.marker.read_text()).get("runtime_schema") != 1:
            raise ValueError("Unsupported initialization marker schema")
        value = json.loads(self.path.read_text())
        if value.get("runtime_schema") != 1:
            raise ValueError("Unsupported runtime state schema")
        return value

    def save(self, value: dict) -> None:
        if not self.marker.is_file() or not self.path.is_file():
            raise RuntimeError("Missing initialized state cannot be silently recreated")
        self.load()
        if value.get("runtime_schema") != 1:
            raise ValueError("Unsupported runtime state schema")
        atomic_json(self.path, value)
