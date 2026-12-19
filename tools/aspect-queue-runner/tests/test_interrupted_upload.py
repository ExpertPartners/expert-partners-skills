import ast
import hashlib
import sys
import json
import os
import pathlib
import re
import tempfile
import time
import unicodedata
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import queue_policy  # noqa: E402


class InterruptedUploadTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = pathlib.Path(tmp.name)
        self.root = root
        self.upload = Mock(return_value=Mock(returncode=0))
        self.upload.return_value.poll.return_value = 0
        self.native = {'old': dict(id='old', name='a.mov', size=1)}
        files, rows = [], []
        for name in ('a', 'b'):
            f = dict(id=name, name=name + '.mov', bytes=1, project='project', parent='parent')
            files.append(f)
            (root / name).mkdir()
            (root / name / f['name']).write_bytes(b'x')
            rows.append(
                dict(
                    event='verified',
                    asset_id=name,
                    bytes=1,
                    source_range_and_etag=True,
                    full_audio_video_decode=True,
                    local_sha256=hashlib.sha256(b'x').hexdigest(),
                )
            )
            self.native[name] = dict(id=name, name=f['name'], size=1)
        self.c = {
            'cohort': 'batch',
            'team': 'team',
            'state': 'importing',
            'files': files,
            'bytes': 2,
            'stage': {'log': 'synthetic'},
            'import': {'started': 'earlier'},
        }
        self.env = dict(
            T=root,
            R=root,
            ROOT=root,
            LEDGER={'cohorts': [self.c], 'parked': []},
            policy=queue_policy,
            receipt_rows=lambda: [],
            scratch_rows=lambda: [],
            external_rows=lambda: [],
            MAPPING_PREFIX='test-',
            pathlib=pathlib,
            os=os,
            json=json,
            hashlib=hashlib,
            re=re,
            unicodedata=unicodedata,
            tempfile=tempfile,
            time=time,
            ASPECT='fake',
            CHILD=[],
            write_status=Mock(),
            log=Mock(),
            utc=lambda: 'now',
            listing=Mock(return_value=self.native),
            subprocess=Mock(spec=['Popen', 'DEVNULL'], Popen=self.upload),
            read_events=Mock(return_value=rows),
        )
        path = pathlib.Path(__file__).resolve().parents[1] / 'runner.py'
        tree = ast.parse(path.read_text())
        tree.body = [
            n
            for n in tree.body
            if isinstance(n, ast.FunctionDef)
            and n.name
            in {
                'cohort_dir',
                'save',
                'import_',
                'sha',
                'norm',
                'pattern',
                'park',
                'park_source',
                'take_file',
                'skip_exact_copies',
            }
        ]
        exec(compile(tree, str(path), 'exec'), self.env)
        self.d = self.env['cohort_dir'](self.c)
        self.result = self.d / 'upload-result.json'
        self.original = {
            'pre-import.json': b'{"known":["old"]}',
            'upload.stdout': b'partial stdout',
            'upload.stderr': b'partial stderr',
        }
        for k, b in self.original.items():
            (self.d / k).write_bytes(b)

    def simulate(self, uploads=0):
        self.env['save']()
        self.env['import_'](self.c)
        self.assertEqual(self.upload.call_count, uploads)
        self.env['listing'].assert_called_once()
        for k, b in self.original.items():
            if not uploads or k == 'pre-import.json':
                self.assertEqual((self.d / k).read_bytes(), b)
        return json.loads((self.root / 'ledger.json').read_bytes())['cohorts'][0]

    def interrupted(self):
        c = self.simulate()
        self.assertFalse(self.result.exists())
        self.assertEqual(c['import']['started'], 'earlier')
        self.env['log'].assert_any_call(
            'native_interrupted_reconcile_only',
            cohort='batch',
            interrupted_at='now',
            started='earlier',
        )
        events = [json.loads(s) for s in pathlib.Path(c['import']['log']).read_text().splitlines()]
        self.assertEqual(events[1]['event'], 'upload_result_absent')
        self.assertIsNone(events[1]['result'])
        self.assertEqual(events[1]['reconciled_by_readback'], c['state'] == 'imported')
        return c

    def test_all_resolve(self):
        c = self.interrupted()
        self.assertEqual(c['state'], 'imported')
        pin = c['import']['mapping']
        data = pathlib.Path(pin['path']).read_bytes()
        self.assertEqual(hashlib.sha256(data).hexdigest(), pin['sha256'])
        self.assertEqual([row['aspect_id'] for row in json.loads(data)], ['a', 'b'])

    def test_missing(self):
        del self.native['a']
        c = self.interrupted()
        self.assertEqual(c['state'], 'parked')
        self.assertNotIn('mapping', c['import'])
        self.assertEqual(
            c['park']['reason'],
            'interrupted upload with no recorded result; exact native readback unresolved for 1 of 2 staged sources; nothing re-uploaded; manual reconcile required',
        )

    def test_ambiguous(self):
        self.native['extra'] = dict(id='extra', name='a (1).mov', size=1)
        self.assertEqual(self.interrupted()['state'], 'parked')

    def test_first_upload(self):
        self.c['state'] = 'staged'
        self.c.pop('import')
        self.assertEqual(self.simulate(1)['state'], 'imported')
        self.assertTrue(self.result.exists())

    def test_recorded_result(self):
        self.result.write_bytes(b'{"exit":0,"result":{}}')
        self.assertEqual(self.simulate()['state'], 'imported')
        self.assertEqual(self.result.read_bytes(), b'{"exit":0,"result":{}}')


if __name__ == '__main__':
    unittest.main()
