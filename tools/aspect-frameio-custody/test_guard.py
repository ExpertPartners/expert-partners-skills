import hashlib
import unittest
from dataclasses import replace
from unittest.mock import Mock

from guard import (
    Acceptance,
    Content,
    Custody,
    Native,
    Source,
    Stage,
    native_decision,
    range_matches,
    stage_decision,
)

SOURCE = Source(
    "00000000-0000-4000-8000-000000000001",
    "00000000-0000-4000-8000-000000000002",
    '"fixture-current"',
    "clip.wav",
    4,
)
OTHER = replace(SOURCE, source_id="00000000-0000-4000-8000-000000000003")


def fingerprint(data: bytes) -> Content:
    return Content(len(data), hashlib.sha256(data).hexdigest())


def final(source: Source, data: bytes) -> Custody:
    return Custody(source, source.final, len(data), fingerprint(data))


CANDIDATE = final(SOURCE, b"AAAA")


class GuardTest(unittest.TestCase):
    def test_clean(self):
        self.assertIs(stage_decision(SOURCE, occupied=set(), receipts=()), Stage.NEW)

    def test_same_uuid_unknown_legacy_final(self):
        occupied = {SOURCE.final.parent, SOURCE.final.with_name("prior.dat")}
        self.assertIs(stage_decision(SOURCE, occupied=occupied, receipts=()), Stage.HOLD)

    def test_same_basename_different_size(self):
        self.check_other_final(b"AAAAA", Native.KEEP_BOTH)

    def test_same_basename_same_size_different_bytes(self):
        self.check_other_final(b"BBBB", Native.KEEP_BOTH)

    def test_same_basename_identical_bytes(self):
        self.check_other_final(b"AAAA", Native.REPEAT)

    def check_other_final(self, data, expected):
        held = final(replace(OTHER, size=len(data)), data)
        occupied = {held.path.parent, held.path}
        self.assertNotEqual(SOURCE.final, held.path)
        self.assertIs(stage_decision(SOURCE, occupied=occupied, receipts=(held,)), Stage.NEW)
        self.assertIs(
            native_decision(
                SOURCE,
                CANDIDATE,
                acceptance=Acceptance.NOT_ATTEMPTED,
                verified_native=(fingerprint(data),),
                uncertain_native=(),
            ),
            expected,
        )

    def test_same_basename_partial(self):
        partial = Custody(OTHER, OTHER.partial, 1)
        occupied = {partial.path.parent, partial.path}
        self.assertIs(stage_decision(SOURCE, occupied=occupied, receipts=(partial,)), Stage.HOLD)

    def test_resume_only_exact_partial_and_reuse_only_exact_final(self):
        partial = Custody(SOURCE, SOURCE.partial, 1)
        occupied = {SOURCE.final.parent, SOURCE.partial}
        self.assertIs(stage_decision(SOURCE, occupied=occupied, receipts=(partial,)), Stage.RESUME)
        bad = (
            (),
            (replace(partial, source=replace(SOURCE, etag='"stale"')),),
            (replace(partial, size=4),),
            (replace(partial, size=-1),),
            (replace(partial, content=fingerprint(b"A")),),
            (partial, partial),
        )
        for receipts in bad:
            with self.subTest(receipts=receipts):
                self.assertIs(
                    stage_decision(SOURCE, occupied=occupied, receipts=receipts),
                    Stage.HOLD,
                )
        occupied = {SOURCE.final.parent, SOURCE.final}
        self.assertIs(
            stage_decision(SOURCE, occupied=occupied, receipts=(CANDIDATE,)),
            Stage.REUSE,
        )
        self.assertIs(
            stage_decision(SOURCE, occupied=occupied | {SOURCE.partial}, receipts=(CANDIDATE,)),
            Stage.HOLD,
        )

    def test_unattributed_name_collision_and_conflicting_receipt_are_held(self):
        alias = final(OTHER, b"AAAA")
        occupied = {alias.path.parent, alias.path}
        for receipts in ((), (alias, replace(alias, size=3))):
            self.assertIs(stage_decision(SOURCE, occupied=occupied, receipts=receipts), Stage.HOLD)

    def test_provider_pins_and_exact_range(self):
        args = dict(status=206, start=1, end=2, content_range="bytes 1-2/4")
        self.assertTrue(range_matches(SOURCE, SOURCE, **args))
        for observed in (
            replace(SOURCE, source_id=OTHER.source_id),
            replace(SOURCE, parent_id=OTHER.source_id),
            replace(SOURCE, etag='"stale"'),
            replace(SOURCE, basename="display-label.wav"),
            replace(SOURCE, size=5),
        ):
            self.assertFalse(range_matches(SOURCE, observed, **args))
        for changed in (
            dict(status=200),
            dict(start=0),
            dict(end=4),
            dict(content_range="bytes 1-2/*"),
            dict(content_range="bytes 1-2/5"),
        ):
            self.assertFalse(range_matches(SOURCE, SOURCE, **(args | changed)))

    def test_invalid_pins(self):
        for changed in (
            dict(etag='W/"fixture"'),
            dict(etag="bare"),
            dict(basename="../fixture.wav"),
            dict(basename="x\\fixture.wav"),
            dict(basename="fixture.wav.partial"),
            dict(parent_id="not-a-uuid"),
        ):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                replace(SOURCE, **changed)

    def test_native_attempt_boundary(self):
        send = Mock()
        cases = (
            (Acceptance.UNCERTAIN, CANDIDATE, (), Native.HOLD),
            (Acceptance.VERIFIED, CANDIDATE, (), Native.ALREADY_VERIFIED),
            (
                Acceptance.NOT_ATTEMPTED,
                replace(CANDIDATE, content=None),
                (),
                Native.HOLD,
            ),
            (
                Acceptance.NOT_ATTEMPTED,
                CANDIDATE,
                (fingerprint(b"AAAA"),),
                Native.REPEAT,
            ),
            (
                Acceptance.NOT_ATTEMPTED,
                CANDIDATE,
                (Content(5, fingerprint(b"AAAA").sha256),),
                Native.KEEP_BOTH,
            ),
        )
        for acceptance, candidate, prior, expected in cases:
            actual = native_decision(
                SOURCE,
                candidate,
                acceptance=acceptance,
                verified_native=prior,
                uncertain_native=(),
            )
            self.assertIs(actual, expected)
            if actual.import_args:
                send(*actual.import_args)
        send.assert_called_once_with("--keep-both")

    def test_uncertain_matching_content_blocks_a_different_source_attempt(self):
        self.assertIs(
            native_decision(
                SOURCE,
                CANDIDATE,
                acceptance=Acceptance.NOT_ATTEMPTED,
                verified_native=(),
                uncertain_native=(fingerprint(b"AAAA"),),
            ),
            Native.HOLD,
        )


if __name__ == "__main__":
    unittest.main()
