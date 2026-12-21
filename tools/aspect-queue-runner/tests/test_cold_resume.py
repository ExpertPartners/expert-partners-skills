"""Synthetic tests for cold_resume.py and autostart.py. No network, no real volume."""

import hashlib
import io
import json
import pathlib
import plistlib
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import autostart  # noqa: E402
import cold_resume  # noqa: E402
from cold_resume import Refused  # noqa: E402

FULL = bytes(range(256)) * 64
KEPT = 4000
ETAG = '"strong-1"'


class Response:
    def __init__(self, status, headers, body):
        self.status, self.headers, self._body = status, headers, io.BytesIO(body)
        self.closed = False

    def read(self, n=-1):
        return self._body.read(n)

    def close(self):
        self.closed = True


class Server:
    """Serves FULL with HTTP 206 range semantics and If-Range; records every request."""

    def __init__(self, etag=ETAG, status=None, extra=b'', cut=None):
        self.etag, self.status, self.extra, self.cut = etag, status, extra, cut
        self.calls = []

    def __call__(self, start, end, if_range):
        self.calls.append((start, end, if_range))
        if self.status or if_range != self.etag:
            return Response(self.status or 200, {'ETag': self.etag}, FULL)
        body = FULL[start : end + 1] + self.extra
        if self.cut is not None:
            body = body[: self.cut]
        headers = {'ETag': self.etag, 'Content-Range': f'bytes {start}-{end}/{len(FULL)}'}
        return Response(206, headers, body)


class ColdResumeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        d = pathlib.Path(tmp.name) / 'source-1'
        d.mkdir()
        self.partial = d / 'clip.mov.partial'
        self.partial.write_bytes(FULL[:KEPT])
        self.sidecar = d / 'clip.mov.partial.validator.json'
        self.sc = dict(
            source_id='source-1',
            volume_uuid='VOL',
            etag=ETAG,
            total_bytes=len(FULL),
            retained_bytes=KEPT,
            writer_pid=424242,
            partial=str(self.partial),
            retained_sha256=hashlib.sha256(FULL[:KEPT]).hexdigest(),
            inode=self.partial.stat().st_ino,
        )
        self.write()

    def write(self, **change):
        self.sidecar.write_text(json.dumps(dict(self.sc, **change)))

    def validate(self, **kw):
        args = dict(
            source_id='source-1',
            volume_uuid='VOL',
            volume_uuid_of=lambda p: 'VOL',
            alive=lambda pid: False,
        )
        args.update(kw)
        return cold_resume.validate(self.sidecar, **args)

    def retained_intact(self):
        self.assertEqual(self.partial.read_bytes()[:KEPT], FULL[:KEPT])

    def test_validate_plan(self):
        plan = self.validate(verify_prefix=True)
        self.assertEqual((plan['offset'], plan['total'], plan['etag']), (KEPT, len(FULL), ETAG))

    def test_refusals(self):
        elsewhere = self.partial.parent.parent / 'x.partial'
        elsewhere.write_bytes(FULL[:KEPT])
        cases = [
            ('source UUID', {}, dict(source_id='source-2')),
            ('device', {}, dict(volume_uuid_of=lambda p: 'OTHER')),
            ('device', dict(volume_uuid='OTHER'), {}),
            ('strong ETag', dict(etag='W/"strong-1"'), {}),
            ('strong ETag', dict(etag='unquoted'), {}),
            ('resumable prefix', dict(retained_bytes=0), {}),
            ('resumable prefix', dict(retained_bytes=len(FULL)), {}),
            ('length differs', dict(retained_bytes=KEPT - 1), {}),
            ('inode', dict(inode=1), {}),
            ('still present', {}, dict(alive=lambda pid: True)),
            ('missing', dict(etag=None, total_bytes=None) | {'writer_pid': None}, {}),
            ('SHA-256', dict(retained_sha256='0' * 64), dict(verify_prefix=True)),
            ('beside', dict(partial=str(elsewhere)), {}),
        ]
        for text, side, kw in cases:
            with self.subTest(text):
                self.write(**side)
                with self.assertRaisesRegex(Refused, text if text != 'missing' else '.'):
                    self.validate(**kw)
                self.retained_intact()
        sc = dict(self.sc)
        del sc['etag']
        self.sidecar.write_text(json.dumps(sc))
        with self.assertRaisesRegex(Refused, 'missing etag'):
            self.validate()

    def test_probe_requires_206(self):
        plan = self.validate()
        self.assertEqual(cold_resume.probe(plan, Server())['status'], 206)
        for server in (Server(status=200), Server(etag='"changed"')):
            with self.subTest(server=server.etag), self.assertRaises(Refused):
                cold_resume.probe(plan, server)
        self.retained_intact()

    def test_resume_appends_only_after_retained_bytes(self):
        plan = self.validate()
        server = Server()
        out = cold_resume.resume(plan, server, self.validate, hashlib.sha256(FULL).hexdigest())
        self.assertEqual(
            out,
            dict(
                source_id='source-1',
                **{'from': KEPT},
                to=len(FULL),
                complete=True,
                sha256_match=True,
            ),
        )
        self.assertEqual(server.calls, [(KEPT, len(FULL) - 1, ETAG)])
        self.assertEqual(self.partial.read_bytes(), FULL)
        sc = json.loads(self.sidecar.read_text())
        self.assertEqual(sc['retained_bytes'], len(FULL))
        self.assertEqual(sc['writer_pid'], 424242)
        self.assertEqual(sc['resumes'][0]['proof']['status'], 206)

    def test_200_response_never_restarts_from_zero(self):
        plan = self.validate()
        with self.assertRaisesRegex(Refused, 'not 206'):
            cold_resume.resume(plan, Server(status=200), self.validate)
        self.assertEqual(self.partial.read_bytes(), FULL[:KEPT])
        self.assertNotIn('resumes', json.loads(self.sidecar.read_text()))

    def test_owner_lock_is_exclusive(self):
        plan = self.validate()
        with cold_resume.owner_lock(plan):
            with self.assertRaisesRegex(Refused, 'lock'):
                cold_resume.resume(plan, Server(), self.validate)
        self.assertEqual(self.partial.read_bytes(), FULL[:KEPT])

    def test_validator_change_under_lock_refuses(self):
        plan = self.validate()
        self.write(etag='"other"')
        with self.assertRaisesRegex(Refused, 'changed'):
            cold_resume.resume(plan, Server(), lambda: self.validate())
        self.retained_intact()

    def test_overlong_body_is_refused_before_writing_past_total(self):
        plan = self.validate()
        with self.assertRaisesRegex(Refused, 'more than'):
            cold_resume.resume(plan, Server(extra=b'zz'), self.validate)
        self.assertLessEqual(self.partial.stat().st_size, len(FULL))
        self.retained_intact()

    def test_short_body_records_progress_for_a_later_resume(self):
        plan = self.validate()
        out = cold_resume.resume(plan, Server(cut=1000), self.validate)
        self.assertEqual((out['complete'], out['to']), (False, KEPT + 1000))
        again = self.validate(verify_prefix=True)
        self.assertEqual(again['offset'], KEPT + 1000)
        out = cold_resume.resume(again, Server(), self.validate)
        self.assertTrue(out['complete'])
        self.assertEqual(self.partial.read_bytes(), FULL)

    def test_integrity_mismatch_keeps_file(self):
        plan = self.validate()
        with self.assertRaisesRegex(Refused, 'SHA-256'):
            cold_resume.resume(plan, Server(), self.validate, '0' * 64)
        self.assertEqual(self.partial.read_bytes(), FULL)

    def test_cli_validates_without_writing(self):
        orig_alive, orig_uuid = cold_resume.writer_alive, cold_resume.mount_uuid
        self.addCleanup(setattr, cold_resume, 'writer_alive', orig_alive)
        self.addCleanup(setattr, cold_resume, 'mount_uuid', orig_uuid)
        cold_resume.writer_alive = lambda pid: False
        cold_resume.validate.__kwdefaults__['alive'] = lambda pid: False
        cold_resume.validate.__kwdefaults__['volume_uuid_of'] = lambda p: 'VOL'
        self.addCleanup(
            cold_resume.validate.__kwdefaults__.update, alive=orig_alive, volume_uuid_of=orig_uuid
        )
        argv = ['--sidecar', str(self.sidecar), '--source-id', 'source-1', '--volume-uuid', 'VOL']
        self.assertEqual(cold_resume.main(argv), 0)
        self.assertEqual(cold_resume.main(argv + ['--resume']), 2)
        self.assertEqual(self.partial.read_bytes(), FULL[:KEPT])


class AutostartTest(unittest.TestCase):
    def test_plist_reuses_the_same_launcher(self):
        data = plistlib.loads(
            autostart.plist(
                '/venv/bin/python', str(HERE / 'launch.py'), '/private/cfg.json', '/state'
            )
        )
        self.assertEqual(data['ProgramArguments'], ['/venv/bin/python', str(HERE / 'launch.py')])
        self.assertEqual(data['EnvironmentVariables'], {'ASPECT_QUEUE_CONFIG': '/private/cfg.json'})
        self.assertIs(data['RunAtLoad'], True)
        self.assertIs(data['KeepAlive'], False)
        self.assertIs(data['AbandonProcessGroup'], True)
        self.assertEqual(data['StandardOutPath'], '/state/autostart.log')

    def test_relative_paths_refused(self):
        with self.assertRaises(ValueError):
            autostart.plist('python', 'launch.py', 'cfg.json', 'state')

    def test_launcher_still_refuses_a_second_runner(self):
        src = (HERE / 'launch.py').read_text()
        self.assertIn("print('already running', old)", src)
        self.assertIn('fcntl.LOCK_EX | fcntl.LOCK_NB', (HERE / 'runner.py').read_text())


if __name__ == '__main__':
    unittest.main()
