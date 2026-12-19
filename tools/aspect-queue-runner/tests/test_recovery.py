import ast
import hashlib
import json
import os
import pathlib
import tempfile
import unittest
from unittest.mock import Mock
from zipfile import ZIP_DEFLATED, ZipFile


class RecoveryTest(unittest.TestCase):
    def test_recover_mapping_before_ledger_commit(self):
        for case in ('valid', 'missing', 'wrong path', 'wrong digest', 'wrong bytes'):
            with self.subTest(case=case):
                self.check_recovery(case)

    def check_recovery(self, case):
        # Only load these definitions: module initialization requires private installation data.
        path = pathlib.Path(__file__).resolve().parents[1] / 'runner.py'
        tree = ast.parse(path.read_text())
        tree.body = [
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name
            in {
                'cohort_dir',
                'sha',
                'save',
                'import_',
                'publish',
                'park',
                'read_events',
                'account_external',
            }
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            mapping = root / 'test-batch-unique' / 'exact-mapping.json'
            mapping.parent.mkdir()
            original = b'[{"source_id":"source","aspect_id":"destination","bytes":17}]\n'
            mapping.write_bytes(original)
            cohort = dict(
                cohort='batch',
                state='importing',
                team='test',
                folder='folder',
                files=[{'id': 'source'}],
                bytes=17,
                stage={'log': str(root / 'stage.out')},
            )
            totals = dict(count=0, bytes=0, union_count=0, union_bytes=0)
            ledger = {'cohorts': [cohort], 'totals': totals.copy()}
            native = root / 'cohorts' / 'batch' / 'native.out'
            native.parent.mkdir(parents=True)
            pin = dict(
                event='pinned',
                path=str(mapping),
                bytes=len(original),
                sha256=hashlib.sha256(original).hexdigest(),
            )
            events = [pin]
            if case == 'wrong path':
                events.append(dict(pin, path=str(root / 'other')))
            if case == 'wrong digest':
                events.append(dict(pin, sha256='0' * 64))
            if case == 'wrong bytes':
                events.append(dict(pin, bytes=len(original) + 1))
            if case != 'missing':
                native.write_text(''.join(json.dumps(event) + '\n' for event in events))
            saved = root / 'ledger.json'
            saved.write_text(json.dumps(ledger))
            external = Mock(side_effect=AssertionError('unexpected external call'))
            transport = Mock(return_value=Mock(returncode=0, stdout='{}'))
            env = dict(
                T=root,
                R=root,
                LEDGER=ledger,
                MAPPING_PREFIX='test-',
                EXTERNAL=[],
                pathlib=pathlib,
                os=os,
                hashlib=hashlib,
                json=json,
                write_status=Mock(),
                subprocess=Mock(Popen=external, run=external, check_output=external),
                listing=external,
                receipt_rows=lambda: [],
                log=Mock(),
                utc=lambda: 'now',
                DOCS=root,
                RECEIPT_PREFIX='test-',
                TEAM_NAME={'test': 'Test'},
                DROID='stub',
                SPACE='stub',
                TASK_PATH='stub',
                RECORD='stub',
                SENTINEL='stub',
                tempfile=Mock(mkdtemp=Mock(return_value=tmp)),
                ZipFile=ZipFile,
                ZIP_DEFLATED=ZIP_DEFLATED,
            )
            exec(compile(tree, str(path), 'exec'), env)
            try:
                env['import_'](cohort)
            finally:
                external.assert_not_called()
                self.assertEqual(mapping.read_bytes(), original)
            recovered = json.loads(saved.read_bytes())['cohorts'][0]
            self.assertEqual(recovered['state'], 'imported')
            self.assertEqual(
                recovered['import']['mapping'],
                {
                    'path': str(mapping),
                    'sha256': hashlib.sha256(original).hexdigest(),
                    'bytes': len(original),
                },
            )
            env['LEDGER'] = json.loads(saved.read_bytes())
            env['subprocess'].run = transport
            env['publish'](env['LEDGER']['cohorts'][0])
            final = json.loads(saved.read_bytes())
            result = final['cohorts'][0]
            self.assertEqual(result['import']['mapping'], recovered['import']['mapping'])
            self.assertEqual(mapping.read_bytes(), original)
            external.assert_not_called()
            if case != 'valid':
                self.assertEqual(result['state'], 'parked')
                self.assertIn('native evidence', result['park']['reason'])
                self.assertNotIn('log', result['import'])
                self.assertEqual(final['totals'], totals)
                transport.assert_not_called()
                env['tempfile'].mkdtemp.assert_not_called()
                self.assertEqual(native.exists(), case != 'missing')
                return
            self.assertEqual(result['state'], 'published')
            self.assertEqual(result['import']['log'], str(native))
            self.assertEqual(
                final['totals'], dict(count=1, bytes=17, union_count=1, union_bytes=17)
            )
            self.assertEqual(
                [call.args[0][3] for call in transport.call_args_list], ['write', 'edit']
            )
            with ZipFile(transport.call_args_list[0].args[0][-1]) as receipt:
                self.assertEqual(receipt.read('exact-mapping.json'), original)
                self.assertEqual(json.loads(receipt.read('native-readback.json')), events)


if __name__ == '__main__':
    unittest.main()
