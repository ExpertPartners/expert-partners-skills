import ast
import hashlib
import json
import os
import pathlib
import tempfile
import unittest
from unittest.mock import Mock


class RecoveryTest(unittest.TestCase):
    def test_recover_mapping_before_ledger_commit(self):
        # Only load these definitions: module initialization requires private installation data.
        path = pathlib.Path(__file__).resolve().parents[1] / 'runner.py'
        tree = ast.parse(path.read_text())
        tree.body = [
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef)
            and node.name in {'cohort_dir', 'sha', 'save', 'import_'}
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            mapping = root / 'test-batch-unique' / 'exact-mapping.json'
            mapping.parent.mkdir()
            original = b'[{"source_id":"source","aspect_id":"destination"}]\n'
            mapping.write_bytes(original)
            cohort = {'cohort': 'batch', 'state': 'importing'}
            ledger = {'cohorts': [cohort]}
            saved = root / 'ledger.json'
            saved.write_text(json.dumps(ledger))
            external = Mock(side_effect=AssertionError('unexpected external call'))
            env = dict(
                T=root,
                R=root,
                LEDGER=ledger,
                MAPPING_PREFIX='test-',
                pathlib=pathlib,
                os=os,
                hashlib=hashlib,
                json=json,
                write_status=Mock(),
                subprocess=Mock(Popen=external, run=external, check_output=external),
                listing=external,
                read_events=external,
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


if __name__ == '__main__':
    unittest.main()
