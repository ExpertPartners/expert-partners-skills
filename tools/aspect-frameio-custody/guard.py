"""Offline decisions for the existing custody wrapper; no filesystem or network writes."""

import re
from collections import Counter
from dataclasses import dataclass
from enum import Enum
from pathlib import PurePosixPath
from unicodedata import normalize
from uuid import UUID


class Stage(Enum):
    NEW = "stage in source UUID directory"
    RESUME = "resume exact source partial"
    REUSE = "reuse exact verified source final"
    HOLD = "hold staging"


class Acceptance(Enum):
    NOT_ATTEMPTED = "not attempted"
    VERIFIED = "verified native readback"
    UNCERTAIN = "uncertain"


class Native(Enum):
    KEEP_BOTH = "eligible for --keep-both"
    REPEAT = "identical verified content; no new native copy"
    ALREADY_VERIFIED = "source already verified; no replay"
    HOLD = "hold native ingest"

    @property
    def import_args(self) -> tuple[str, ...]:
        return ("--keep-both",) if self is Native.KEEP_BOTH else ()


def _canonical_uuid(value: str) -> bool:
    try:
        return str(UUID(value)) == value
    except ValueError:
        return False


@dataclass(frozen=True)
class Source:
    source_id: str
    parent_id: str
    etag: str
    basename: str
    size: int

    def __post_init__(self) -> None:
        if not all(_canonical_uuid(value) for value in (self.source_id, self.parent_id)):
            raise ValueError("expected canonical source and parent UUIDs")
        if not re.fullmatch(r'"[\x21\x23-\x7e\x80-\xff]*"', self.etag):
            raise ValueError("expected a strong ETag")
        if (
            not self.basename
            or self.basename in (".", "..")
            or self.basename.casefold().endswith(".partial")
            or any(c in "/\\:" or ord(c) < 32 or ord(c) == 127 for c in self.basename)
        ):
            raise ValueError("expected one exact provider basename")
        if type(self.size) is not int or self.size <= 0:
            raise ValueError("expected a positive source byte count")

    @property
    def final(self) -> PurePosixPath:
        return PurePosixPath(self.source_id, self.basename)

    @property
    def partial(self) -> PurePosixPath:
        return self.final.with_name(self.basename + ".partial")


@dataclass(frozen=True)
class Content:
    size: int
    sha256: str

    def __post_init__(self) -> None:
        if type(self.size) is not int or self.size <= 0:
            raise ValueError("expected a positive verified byte count")
        if not re.fullmatch(r"[0-9a-f]{64}", self.sha256):
            raise ValueError("expected a lowercase SHA-256 digest")


@dataclass(frozen=True)
class Custody:
    source: Source
    path: PurePosixPath
    size: int
    content: Content | None = None

    def verified_final(self) -> bool:
        return (
            self.path == self.source.final
            and self.content is not None
            and self.size == self.content.size == self.source.size
        )


def stage_decision(
    source: Source,
    *,
    occupied: set[PurePosixPath],
    receipts: tuple[Custody, ...],
) -> Stage:
    """Use checked, root-relative occupancy and verified current receipts."""
    if any(path.is_absolute() or ".." in path.parts or not path.parts for path in occupied):
        return Stage.HOLD
    # A name collision is only exempt for a verified final owned by a distinct UUID.
    # Unattributed paths and another UUID's partials retain the original refusal.
    counts = Counter(r.path for r in receipts)
    finals = {
        r.path
        for r in receipts
        if counts[r.path] == 1 and r.verified_final() and r.source.source_id != source.source_id
    }
    name = normalize("NFC", source.basename).casefold()
    own = {
        path for path in occupied if source.source_id in (part.casefold() for part in path.parts)
    }
    for path in occupied - own:
        if (
            normalize("NFC", path.name).casefold() in {name, name + ".partial"}
            and path not in finals
        ):
            return Stage.HOLD
    if not own:
        return Stage.NEW
    if not own <= {source.final.parent, source.final, source.partial}:
        return Stage.HOLD
    files = own - {source.final.parent}
    match = [r for r in receipts if r.path in files]
    if len(files) != 1 or len(match) != 1 or match[0].source != source:
        return Stage.HOLD
    receipt = match[0]
    if receipt.verified_final():
        return Stage.REUSE
    if (
        receipt.path == source.partial
        and receipt.content is None
        and type(receipt.size) is int
        and 0 <= receipt.size < source.size
    ):
        return Stage.RESUME
    return Stage.HOLD


def range_matches(
    source: Source,
    observed: Source,
    *,
    status: int,
    start: int,
    end: int,
    content_range: str,
) -> bool:
    """Authorize only the exact requested response range, before appending."""
    return (
        source == observed
        and status == 206
        and 0 <= start <= end < source.size
        and content_range == f"bytes {start}-{end}/{source.size}"
    )


def native_decision(
    source: Source,
    candidate: Custody,
    *,
    acceptance: Acceptance,
    verified_native: tuple[Content, ...],
    uncertain_native: tuple[Content, ...],
) -> Native:
    """Decide within one authorized destination; never infer failed ingest from absence."""
    if acceptance is Acceptance.VERIFIED:
        return Native.ALREADY_VERIFIED
    if (
        acceptance is not Acceptance.NOT_ATTEMPTED
        or candidate.source != source
        or not candidate.verified_final()
        or candidate.content in uncertain_native
    ):
        return Native.HOLD
    if candidate.content in verified_native:
        return Native.REPEAT
    return Native.KEEP_BOTH
