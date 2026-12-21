import ast
import hashlib
import sys
import json
import pathlib
import re
import tempfile
import unicodedata
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import queue_policy  # noqa: E402


def row(source, parent='p', project='none', folder='other', size=1, name=None):
    return dict(
        id=source,
        parent=parent,
        project=project,
        folder=folder,
        bytes=size,
        name=name or source + '.mov',
        cls='remaining',
        media='video',
    )


class TeamBoundaryTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.screen = pathlib.Path(temp.name) / 'screen.json'
        self.priority = ['course/z', 'course/y', 'course/x', 'course/w']
        self.external = Mock(side_effect=AssertionError('unexpected external call'))
        self.env = dict(
            SCREEN=self.screen,
            json=json,
            re=re,
            unicodedata=unicodedata,
            hashlib=hashlib,
            PRIMARY='first',
            SECONDARY='second',
            TEAM_NAME={'first': 'First', 'second': 'Second'},
            TEAM_ORDER=['first', 'second'],
            ROUTES=[],
            policy=queue_policy,
            PRIORITY=self.priority,
            COURSE_PREFIX='course/',
            COURSE_BASIS='explicit course rule',
            EVENT_PREFIX='event/',
            HELD={'hold' + str(i): 'held' for i in range(4)},
            HELD_FOLDER='restricted',
            HELD_REASON='held folder',
            MAX_FILES=2,
            MAX_BYTES=10,
            receipt_rows=lambda: [],
            scratch_rows=lambda: [],
            utc=lambda: 'now',
            precedents=lambda: (
                {'p': {'first'}, 'q': {'second'}, 'amb': {'first', 'second'}},
                {'proj': {'second'}},
            ),
            listing=self.external,
            subprocess=Mock(Popen=self.external),
            cohort_dir=self.external,
            read_events=self.external,
        )
        path = pathlib.Path(__file__).resolve().parents[1] / 'runner.py'
        tree = ast.parse(path.read_text())
        tree.body = [
            n
            for n in tree.body
            if isinstance(n, ast.FunctionDef) and n.name in {'build_plan', 'import_', 'slug', 'sha'}
        ]
        exec(compile(tree, str(path), 'exec'), self.env)

    def plan(self, *rows):
        self.screen.write_text(json.dumps({'rows': rows}))
        return self.env['build_plan']()

    def test_interleaved_sizes_and_unique_sequence(self):
        cohorts, parked = self.plan(
            row('a', 'q'),
            row('b', size=2),
            row('c', 'q', size=3),
            row('d', size=4),
            row('e', size=7),
        )
        self.assertEqual(parked, [])
        self.assertEqual(
            [(c['cohort'], c['team'], [f['id'] for f in c['files']]) for c in cohorts],
            [
                ('other01', 'first', ['b', 'd']),
                ('other02', 'first', ['e']),
                ('other03', 'second', ['a', 'c']),
            ],
        )
        for c in cohorts:
            self.assertEqual({f['team'] for f in c['files']}, {c['team']})

    def test_last_duplicate_and_cross_team_names(self):
        cohorts, parked = self.plan(
            row('a', name='same'), row('b', 'q', name='same'), row('c', 'q', name='same')
        )
        self.assertEqual(
            [(c['team'], c['files'][0]['id']) for c in cohorts], [('first', 'a'), ('second', 'b')]
        )
        self.assertEqual([p['source_id'] for p in parked], ['c'])

    def test_ambiguous_parent_requires_explicit_folder(self):
        cohorts, parked = self.plan(row('a', 'amb', 'proj'), row('b', 'amb', folder='course/z'))
        self.assertEqual([p['source_id'] for p in parked], ['a'])
        self.assertEqual(len(cohorts), 1)
        f = cohorts[0]['files'][0]
        self.assertEqual(
            (f['id'], f['team'], f['team_basis'], f['team_rule']),
            ('b', 'first', 'explicit course rule', 'folder'),
        )

    def test_conflict_parks_even_in_course_folder(self):
        cohorts, parked = self.plan(row('a', 'p', 'proj'), row('b', 'p', 'proj', 'course/z'))
        self.assertEqual(cohorts, [])
        self.assertEqual([p['source_id'] for p in parked], ['a', 'b'])

    def test_same_team_retains_individual_precedents(self):
        cohorts, parked = self.plan(row('a', 'q'), row('b', 'missing', 'proj'))
        self.assertEqual(parked, [])
        self.assertEqual(len(cohorts), 1)
        self.assertEqual(
            [(f['team_rule'], f['team_basis']) for f in cohorts[0]['files']],
            [('parent', 'parent receipt precedent'), ('project', 'project receipt precedent')],
        )

    def test_repeated_source_keeps_first_before_sort(self):
        cohorts, parked = self.plan(row('a', 'q', size=3), row('a', folder='course/z'))
        self.assertEqual([c['team'] for c in cohorts], ['second'])
        self.assertEqual([p['source_id'] for p in parked], ['a'])

    def test_holds_and_priority(self):
        cohorts, parked = self.plan(
            row('x', folder='restricted'),
            row('normal'),
            *(row('hold' + str(i)) for i in range(4)),
            *(row(str(i), folder=f) for i, f in enumerate(reversed(self.priority))),
        )
        self.assertEqual([c['folder'] for c in cohorts], self.priority + ['other'])
        self.assertEqual(
            {p['source_id'] for p in parked}, {'x', 'hold0', 'hold1', 'hold2', 'hold3'}
        )

    def test_import_refuses_mixed_or_partial_teams_before_any_call(self):
        for other in ({'team': 'second'}, {}):
            with self.subTest(other=other):
                c = {'team': 'first', 'files': [{'team': 'first'}, other], 'state': 'staged'}
                with self.assertRaisesRegex(ValueError, 'team'):
                    self.env['import_'](c)
                self.external.assert_not_called()
                self.assertNotIn('import', c)

    def test_new_cohort_cannot_lose_all_file_teams(self):
        cohorts, _ = self.plan(row('a'))
        c = cohorts[0]
        for f in c['files']:
            f.pop('team', None)
        with self.assertRaisesRegex(ValueError, 'team'):
            self.env['import_'](c)
        self.external.assert_not_called()

    def test_legacy_mapping_resume_does_not_rebuild_routing(self):
        self.env.update(cohort_dir=Mock(), save=Mock())
        files = [{'id': 'a'}]
        c = {'team': 'first', 'files': files, 'import': {'mapping': {'path': 'existing'}}}
        self.env['import_'](c)
        self.env['save'].assert_called_once_with('imported', c)
        self.assertEqual(c['files'], [{'id': 'a'}])
        self.external.assert_not_called()


if __name__ == '__main__':
    unittest.main()
