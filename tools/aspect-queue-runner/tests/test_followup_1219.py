"""Synthetic tests for the ASPECT-1219 follow-up: items e, f, c, a, b and g in runner.py.

Every external effect (provider upload, listing, worker, volume, publishing) is a
mock. Nothing here reads private configuration or contacts a provider.
"""

import ast
import datetime
import glob
import hashlib
import json
import os
import pathlib
import re
import sys
import tempfile
import unicodedata
import unittest
from unittest.mock import Mock

HERE = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import cold_resume  # noqa: E402
import queue_policy  # noqa: E402

TEAM = 'team-a'


def digest(b):
    return hashlib.sha256(b).hexdigest()


class Harness(unittest.TestCase):
    """Loads every runner function definition into a synthetic module namespace."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        self.pres = self.root / 'pres'
        self.pres.mkdir()
        self.uploads = []
        self.native = {}
        self.ledger = {
            'cohorts': [],
            'parked': [],
            'totals': dict.fromkeys(('count', 'bytes', 'union_count', 'union_bytes'), 0),
        }
        self.receipts, self.scratch = [], []
        self.provider = Mock(side_effect=AssertionError('unexpected provider call'))
        worker = self.root / 'worker.py'
        worker.write_bytes(b'synthetic worker')
        self.env = dict(
            T=self.root,
            R=self.root,
            ROOT=self.pres,
            LEDGER=self.ledger,
            MAPPING_PREFIX='map-',
            SCOPE_PREFIX='scope-',
            WORKER=worker,
            WORKER_SHA=digest(b'synthetic worker'),
            VOL_UUID='VOL',
            SIDECAR_SUFFIX='.validator.json',
            EXTERNAL=[],
            RESERVATIONS=None,
            REPIN=[],
            ROUTES=[],
            TEAM_NAME={TEAM: 'A', 'team-b': 'B'},
            TEAM_ORDER=[TEAM, 'team-b'],
            ASPECT='aspect',
            CHILD=[],
            pathlib=pathlib,
            os=os,
            json=json,
            hashlib=hashlib,
            re=re,
            glob=glob,
            unicodedata=unicodedata,
            tempfile=tempfile,
            datetime=datetime,
            time=Mock(monotonic=lambda: 0.0, sleep=Mock()),
            policy=queue_policy,
            cold_resume=cold_resume,
            utc=lambda: 'now',
            log=Mock(),
            write_status=Mock(),
            wait_for_volume=Mock(),
            volume_ok=lambda: True,
            receipt_rows=lambda: list(self.receipts),
            scratch_rows=lambda: list(self.scratch),
            listing=self.listing,
            subprocess=Mock(Popen=self.popen, DEVNULL=None, run=self.provider),
        )
        tree = ast.parse((HERE / 'runner.py').read_text())
        tree.body = [n for n in tree.body if isinstance(n, ast.FunctionDef)]
        tree.body = [n for n in tree.body if n.name not in {'utc', 'log', 'write_status'}]
        exec(compile(tree, str(HERE / 'runner.py'), 'exec'), self.env)
        self.env['wait_for_volume'] = Mock()
        self.env['volume_ok'] = lambda: True
        self.env['receipt_rows'] = lambda: list(self.receipts)
        self.env['scratch_rows'] = lambda: list(self.scratch)
        self.env['listing'] = self.listing

    # Provider fakes.
    def listing(self, spec, team):
        return dict(self.native)

    def popen(self, args, **kw):
        if args[1] == 'upload':
            self.uploads.append(args)
            for path in args[2:-3]:
                p = pathlib.Path(path)
                aid = 'n-' + p.parent.name
                self.native[aid] = dict(id=aid, name=p.name, size=p.stat().st_size)
            if 'stdout' in kw:
                kw['stdout'].write('{}')
                kw['stdout'].flush()
        p = Mock(returncode=0, pid=4242)
        p.poll.return_value = 0
        return p

    # Builders.
    def file(self, sid, size=4, content=None, team=TEAM, stage=True):
        content = content if content is not None else sid.encode() * size
        content = content[:size].ljust(size, b'.')
        if stage:
            (self.pres / sid).mkdir(exist_ok=True)
            (self.pres / sid / (sid + '.mov')).write_bytes(content)
        f = dict(id=sid, name=sid + '.mov', bytes=size, project='proj', parent='par', team=team)
        row = dict(
            event='verified',
            asset_id=sid,
            bytes=size,
            source_range_and_etag=True,
            full_audio_video_decode=True,
            local_sha256=digest(content),
        )
        return f, row

    def cohort(self, name, files, rows, state='staged', team=TEAM, terminal=True):
        log = self.root / (name + '.stage.out')
        ev = list(rows)
        if terminal:
            ev.append(
                dict(event='batch_complete', files=len(rows), bytes=sum(r['bytes'] for r in rows))
            )
        log.write_text(''.join(json.dumps(e) + '\n' for e in ev))
        c = dict(
            cohort=name,
            folder='folder',
            team=team,
            routing_version=1,
            files=[dict(f) for f in files],
            bytes=sum(f['bytes'] for f in files),
            state=state,
            runner=True,
            stage={'log': str(log)},
        )
        self.ledger['cohorts'].append(c)
        return c

    def mapping_file(self, rows, name='ext'):
        p = self.root / name / 'exact-mapping.json'
        p.parent.mkdir(exist_ok=True)
        p.write_text(json.dumps(rows))
        return p

    def ext_row(self, f, row, **kw):
        r = dict(
            source_id=f['id'],
            original_basename=f['name'],
            bytes=f['bytes'],
            local_sha256=row['local_sha256'],
            team_id=f['team'],
            aspect_id='x-' + f['id'],
        )
        r.update(kw)
        return r

    def parked_ids(self):
        return [p['source_id'] for p in self.ledger['parked']]


class QueueTailReservationTest(Harness):
    """(e) The runner skips sources the owner's disjoint lane reserved, and only reads its files."""

    def gate_to_pin(self, c, f):
        self.env['census'] = lambda: {
            f['id']: dict(
                parent_id='par',
                project_id='proj',
                file_size=f['bytes'],
                name=f['name'],
                folder_path='folder',
                media_type='video/mp4',
            )
        }
        self.env['preservation_state'] = lambda: (set(), set())
        ready = self.env['reconcile']()
        if ready and c['state'] == 'pending':
            self.env['pin'](c)
        return ready

    def test_missing_configured_reservation_blocks_real_pin(self):
        a, _ = self.file('a', stage=False)
        c = self.cohort('c1', [a], [], state='pending')
        self.env['RESERVATIONS'] = self.root / 'missing-reservations.json'
        self.assertIs(self.gate_to_pin(c, a), False)
        self.assertEqual(c['state'], 'pending')
        self.assertNotIn('external', self.ledger)
        self.assertEqual(self.uploads, [])
        self.env['write_status'].assert_called_with('waiting_for_external_lane_files')

    def test_missing_configured_literal_mapping_blocks_real_pin(self):
        a, _ = self.file('a', stage=False)
        c = self.cohort('c1', [a], [], state='pending')
        self.env['EXTERNAL'] = [str(self.root / 'missing-mapping.json')]
        self.assertIs(self.gate_to_pin(c, a), False)
        self.assertEqual(c['state'], 'pending')
        self.assertNotIn('external', self.ledger)
        self.assertEqual(self.uploads, [])

    def test_unmatched_glob_and_explicit_empty_lane_allow_real_pin(self):
        a, _ = self.file('a', stage=False)
        c = self.cohort('c1', [a], [], state='pending')
        res = self.root / 'reserved.json'
        res.write_text('[]')
        mapping = self.mapping_file([])
        self.env['RESERVATIONS'] = res
        self.env['EXTERNAL'] = [str(mapping), str(self.root / 'unmatched-*' / '*.json')]
        self.assertIs(self.gate_to_pin(c, a), True)
        self.assertEqual(c['state'], 'staging')
        self.assertEqual(self.uploads, [])

    def test_reserved_sources_leave_pending_cohort_and_file_is_untouched(self):
        a, ra = self.file('a', stage=False)
        b, rb = self.file('b', stage=False)
        c = self.cohort('c1', [a, b], [ra, rb], state='pending')
        res = self.root / 'reserved.json'
        res.write_text(json.dumps({'reserved': ['b', 'elsewhere']}))
        before = (res.read_bytes(), res.stat().st_mtime_ns)
        self.env['RESERVATIONS'] = res
        self.env['reconcile']()
        self.assertEqual([f['id'] for f in c['files']], ['a'])
        self.assertEqual(c['bytes'], a['bytes'])
        self.assertEqual(c['state'], 'pending')
        self.assertEqual(self.ledger['external']['b']['state'], 'reserved')
        self.assertNotIn('elsewhere', self.ledger['external'])
        self.assertEqual(self.parked_ids(), [])
        self.assertEqual((res.read_bytes(), res.stat().st_mtime_ns), before)
        self.assertTrue((self.root / 'ledger.json').exists())

    def test_fully_reserved_cohort_is_terminal_and_staging_cohort_is_not_touched(self):
        a, ra = self.file('a', stage=False)
        b, rb = self.file('b', stage=False)
        pending = self.cohort('c1', [a], [ra], state='pending')
        staging = self.cohort('c2', [b], [rb], state='staging')
        res = self.root / 'reserved.json'
        res.write_text(json.dumps(['a', 'b']))
        self.env['RESERVATIONS'] = res
        self.env['reconcile']()
        self.assertEqual(pending['state'], 'reconciled_external')
        self.assertIn('reconciled_external', ('reconciled_external',))
        self.assertEqual([f['id'] for f in staging['files']], ['b'])
        self.assertNotIn('b', self.ledger['external'])

    def test_no_configuration_changes_nothing(self):
        a, ra = self.file('a', stage=False)
        c = self.cohort('c1', [a], [ra], state='pending')
        self.env['reconcile']()
        self.assertEqual(c['files'][0]['id'], 'a')
        self.assertNotIn('external', self.ledger)


class ExactExternalReconcileTest(Harness):
    """(f) Exact external mappings merge into the ledger with no upload."""

    def test_valid_but_different_sha_parks_only_affected_source(self):
        a, ra = self.file('a', content=b'aaaa')
        b, rb = self.file('b')
        c = self.cohort('c1', [a, b], [ra, rb], state='pending')
        self.mapping_file([self.ext_row(a, ra, local_sha256='0' * 64)])
        self.env['EXTERNAL'] = [str(self.root / '*' / 'exact-mapping.json')]
        self.assertIs(self.env['reconcile'](), True)
        self.assertEqual(self.parked_ids(), ['a'])
        self.assertIn('SHA-256 differs', self.ledger['parked'][0]['reason'])
        self.assertIn('not replayed', self.ledger['parked'][0]['reason'])
        self.assertEqual([f['id'] for f in c['files']], ['b'])
        self.assertNotIn('a', self.ledger['external'])
        self.assertEqual(self.uploads, [])
        self.env['reconcile']()
        self.assertEqual(self.parked_ids(), ['a'])

    def test_unavailable_or_invalid_stage_evidence_cannot_claim_exact_mapping(self):
        a, ra = self.file('a')
        b, rb = self.file('b')
        c = self.cohort('c1', [a, b], [], state='pending')
        mapping = self.mapping_file([self.ext_row(a, ra)])
        self.env['EXTERNAL'] = [str(mapping)]
        for rows in ([], [dict(ra, local_sha256='0' * 63)], [dict(ra, bytes=99)]):
            with self.subTest(rows=rows):
                c['files'] = [dict(a), dict(b)]
                c['bytes'] = a['bytes'] + b['bytes']
                pathlib.Path(c['stage']['log']).write_text(
                    ''.join(json.dumps(r) + '\n' for r in rows)
                )
                self.ledger['parked'] = []
                self.env['reconcile']()
                self.assertEqual(self.parked_ids(), ['a'])
                self.assertNotIn('a', self.ledger['external'])
                self.assertEqual([f['id'] for f in c['files']], ['b'])
                self.assertEqual(self.uploads, [])

    def test_reserved_sha_conflict_is_parked_without_replay(self):
        a, ra = self.file('a')
        c = self.cohort('c1', [a], [ra], state='pending')
        res = self.root / 'reserved.json'
        res.write_text('["a"]')
        self.env['RESERVATIONS'] = res
        self.env['reconcile']()
        self.mapping_file([self.ext_row(a, ra, local_sha256='0' * 64)])
        self.env['EXTERNAL'] = [str(self.root / '*' / 'exact-mapping.json')]
        self.env['reconcile']()
        self.assertEqual(self.parked_ids(), ['a'])
        self.assertEqual(self.ledger['external']['a']['state'], 'parked')
        self.assertEqual(c['bytes'], 0)
        self.assertEqual(c['files'], [])
        self.assertEqual(self.uploads, [])

    def test_exact_mapping_merges_without_upload(self):
        a, ra = self.file('a')
        b, rb = self.file('b')
        c = self.cohort('c1', [a, b], [ra, rb], state='pending')
        m = self.mapping_file([self.ext_row(a, ra), self.ext_row(a, ra)])
        self.env['EXTERNAL'] = [str(self.root / '*' / 'exact-mapping.json')]
        self.env['reconcile']()
        e = self.ledger['external']['a']
        self.assertEqual(
            (e['state'], e['aspect_id'], e['bytes'], e['local_sha256'], e['mapping_file']),
            ('imported_external', 'x-a', a['bytes'], ra['local_sha256'], str(m)),
        )
        self.assertEqual(e['path'], str(self.pres / 'a' / 'a.mov'))
        self.assertEqual([f['id'] for f in c['files']], ['b'])
        self.assertEqual(self.uploads, [])
        self.assertEqual(self.ledger['totals']['union_count'], 0)

    def test_inexact_or_conflicting_mappings_park_the_source_alone(self):
        cases = {
            'bytes': dict(bytes=99),
            'sha': dict(local_sha256='0' * 63),
            'path': dict(path='/elsewhere/a.mov'),
            'team': dict(team_id='team-b'),
            'aspect': dict(aspect_id=''),
        }
        for label, change in cases.items():
            with self.subTest(label):
                self.setUp()
                a, ra = self.file('a')
                b, rb = self.file('b')
                c = self.cohort('c1', [a, b], [ra, rb], state='pending')
                self.mapping_file([self.ext_row(a, ra, **change)])
                self.env['EXTERNAL'] = [str(self.root / '*' / 'exact-mapping.json')]
                self.env['reconcile']()
                self.assertEqual(self.parked_ids(), ['a'])
                self.assertIn('not replayed', self.ledger['parked'][0]['reason'])
                self.assertEqual([f['id'] for f in c['files']], ['b'])
                self.assertNotIn('a', self.ledger.get('external', {}))

    def test_two_different_mappings_for_one_source_conflict(self):
        a, ra = self.file('a')
        self.cohort('c1', [a], [ra], state='pending')
        self.mapping_file([self.ext_row(a, ra), self.ext_row(a, ra, aspect_id='x-other')])
        self.env['EXTERNAL'] = [str(self.root / '*' / 'exact-mapping.json')]
        self.env['reconcile']()
        self.assertEqual(self.parked_ids(), ['a'])
        self.assertEqual(
            self.ledger['parked'][0]['reason'],
            'conflicting external mappings for one source; not replayed',
        )

    def test_reserved_then_imported_externally(self):
        a, ra = self.file('a')
        self.cohort('c1', [a], [ra], state='pending')
        res = self.root / 'reserved.json'
        res.write_text('["a"]')
        self.env['RESERVATIONS'] = res
        self.env['reconcile']()
        self.assertEqual(self.ledger['external']['a']['state'], 'reserved')
        self.mapping_file([self.ext_row(a, ra)])
        self.env['EXTERNAL'] = [str(self.root / '*' / 'exact-mapping.json')]
        self.env['reconcile']()
        self.assertEqual(self.ledger['external']['a']['state'], 'imported_external')

    def external(self, *rows):
        self.mapping_file(list(rows), name='lane')
        self.env['EXTERNAL'] = [str(self.root / 'lane' / 'exact-mapping.json')]

    def test_published_external_receipt_closes_union_once(self):
        t = self.ledger['totals']
        t.update(union_count=1, union_bytes=10)
        # Source 'a' was never planned here; the lane's own mapping is the evidence.
        self.external(dict(source_id='a', aspect_id='x-a', bytes=4))
        prior = [
            dict(source_id='old', aspect_id='o', bytes=10),
            dict(source_id='a', aspect_id='x-a', bytes=4),
        ]
        self.env['account_external'](prior)
        self.assertEqual((t['union_count'], t['union_bytes']), (2, 14))
        self.env['account_external'](prior)
        self.assertEqual((t['union_count'], t['union_bytes']), (2, 14))
        self.assertEqual(self.ledger['external_union'], ['a'])

    def test_union_not_adjusted_when_it_would_not_close_exactly(self):
        t = self.ledger['totals']
        t.update(union_count=5, union_bytes=10)
        self.external(dict(source_id='a', aspect_id='x-a', bytes=4))
        self.env['account_external']([dict(source_id='a', aspect_id='x-a', bytes=4)])
        self.assertEqual((t['union_count'], t['union_bytes']), (5, 10))

    def test_receipt_without_matching_lane_mapping_is_not_counted(self):
        t = self.ledger['totals']
        self.external(dict(source_id='a', aspect_id='other', bytes=4))
        self.env['account_external']([dict(source_id='a', aspect_id='x-a', bytes=4)])
        self.assertEqual(t['union_count'], 0)

    def test_legacy_file_without_team_still_checks_cohort_team(self):
        a, ra = self.file('a')
        c = self.cohort('c1', [a], [ra], state='pending')
        del c['files'][0]['team']
        self.mapping_file([self.ext_row(a, ra, team_id='team-b')])
        self.env['EXTERNAL'] = [str(self.root / '*' / 'exact-mapping.json')]
        self.env['reconcile']()
        self.assertEqual(self.parked_ids(), ['a'])
        self.assertNotIn('a', self.ledger['external'])

    def test_malformed_lane_file_blocks_pinning_without_changes(self):
        a, ra = self.file('a')
        c = self.cohort('c1', [a], [ra], state='pending')
        res = self.root / 'reserved.json'
        res.write_text('["a"')
        self.env['RESERVATIONS'] = res
        self.assertIs(self.env['reconcile'](), False)
        self.assertEqual([f['id'] for f in c['files']], ['a'])
        self.assertNotIn('external', self.ledger)
        res.write_text('["a"]')
        self.assertIs(self.env['reconcile'](), True)
        self.assertEqual(c['state'], 'reconciled_external')


class FiveTeamRoutingTest(Harness):
    """(c) AGRE and DH folder routes, team IDs from configuration, keep-both uploads."""

    CFG = dict(
        primary_team='id-primary',
        primary_name='Primary',
        secondary_team='id-secondary',
        secondary_name='Secondary',
        teams=[
            dict(key='agre', id='id-agre', name='AG Luxury'),
            dict(key='dh', id='id-dh', name='Don'),
            dict(key='fifth', id='id-fifth', name='Fifth'),
        ],
        routes=[
            dict(prefix='Luxury/', team='agre'),
            dict(prefix='Luxury/Don/', team='dh'),
            dict(prefix='Don/', team='dh'),
        ],
    )

    def test_team_config(self):
        names, routes = queue_policy.team_config(self.CFG)
        self.assertEqual(
            list(names), ['id-primary', 'id-secondary', 'id-agre', 'id-dh', 'id-fifth']
        )
        self.assertEqual(queue_policy.route('Luxury/Don/a', routes), 'id-dh')
        self.assertEqual(queue_policy.route('Luxury/a', routes), 'id-agre')
        self.assertIsNone(queue_policy.route('Other/a', routes))
        self.assertIsNone(queue_policy.route('LuxuryHomes/a', routes))
        self.assertEqual(queue_policy.route('Don', routes), 'id-dh')
        legacy = {k: v for k, v in self.CFG.items() if k not in ('teams', 'routes')}
        self.assertEqual(
            queue_policy.team_config(legacy),
            ({'id-primary': 'Primary', 'id-secondary': 'Secondary'}, []),
        )

    def test_invalid_team_config(self):
        bad = [
            dict(routes=[dict(prefix='X/', team='missing')]),
            dict(teams=self.CFG['teams'] + [dict(key='agre', id='id-z', name='Z')]),
            dict(teams=[dict(key='p', id='id-primary', name='Renamed')]),
            dict(routes=self.CFG['routes'] + [dict(prefix='Don/', team='agre')]),
        ]
        for change in bad:
            with self.subTest(change=change), self.assertRaises(ValueError):
                queue_policy.team_config(dict(self.CFG, **change))

    def plan(self, rows, parents=None, projects=None):
        names, routes = queue_policy.team_config(self.CFG)
        screen = self.root / 'screen.json'
        screen.write_text(json.dumps({'rows': rows}))
        self.env.update(
            SCREEN=screen,
            TEAM_NAME=names,
            TEAM_ORDER=list(names),
            ROUTES=routes,
            PRIMARY='id-primary',
            SECONDARY='id-secondary',
            PRIORITY=['first'],
            COURSE_PREFIX='course/',
            COURSE_BASIS='course rule',
            EVENT_PREFIX='event/',
            HELD={},
            HELD_FOLDER='restricted',
            HELD_REASON='held',
            MAX_FILES=12,
            MAX_BYTES=100,
        )
        self.env['precedents'] = lambda: (parents or {}, projects or {})
        return self.env['build_plan']()

    def row(self, sid, folder, parent='p'):
        return dict(
            id=sid,
            parent=parent,
            project='proj',
            folder=folder,
            bytes=1,
            name=sid + '.mov',
            cls='remaining',
            media='video',
        )

    def test_routes_and_conflicts(self):
        cohorts, parked = self.plan(
            [
                self.row('a', 'Luxury/Homes'),
                self.row('b', 'Luxury/Don/Clips'),
                self.row('c', 'Don/Talks', parent='known'),
                self.row('d', 'Don/Talks', parent='other'),
            ],
            parents={'known': {'id-primary'}, 'other': {'id-dh'}},
        )
        got = {f['id']: (c['team'], f['team_rule']) for c in cohorts for f in c['files']}
        self.assertEqual(
            got,
            {'a': ('id-agre', 'route'), 'b': ('id-dh', 'route'), 'd': ('id-dh', 'route')},
        )
        self.assertEqual(
            [(p['source_id'], p['reason']) for p in parked],
            [('c', 'folder route conflicts with a receipt precedent')],
        )
        for c in cohorts:
            self.assertEqual({f['team'] for f in c['files']}, {c['team']})

    def test_routed_upload_is_keep_both_into_routed_team(self):
        a, ra = self.file('a', team='id-agre')
        c = self.cohort('c1', [a], [ra], team='id-agre')
        self.env['external_rows'] = lambda: []
        self.env['import_'](c)
        self.assertEqual(c['state'], 'imported')
        (args,) = self.uploads
        self.assertEqual(args[-3:], ['aspect://~/id-agre', '--keep-both', '--json'])

    def test_no_team_ids_or_uuids_in_source(self):
        uuid = re.compile(
            r'[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}'
        )
        for path in HERE.glob('*.py'):
            self.assertIsNone(uuid.search(path.read_text()), path.name)


class PerFileIsolationTest(Harness):
    """(a) A failed file parks alone and its siblings continue."""

    def test_unverified_file_parks_alone_at_stage_finish(self):
        a, ra = self.file('a')
        b, rb = self.file('b')
        c = self.cohort('c1', [a, b], [rb], state='staging')
        ev = self.env['read_events'](c['stage']['log'])
        self.env['finish_stage'](c, ev, c['stage']['log'])
        self.assertEqual(c['state'], 'staged')
        self.assertEqual([f['id'] for f in c['files']], ['b'])
        self.assertEqual(self.parked_ids(), ['a'])

    def test_incoherent_terminal_still_parks_the_cohort(self):
        a, ra = self.file('a')
        b, rb = self.file('b')
        c = self.cohort('c1', [a, b], [rb], state='staging', terminal=False)
        ev = self.env['read_events'](c['stage']['log'])
        ev.append(dict(event='batch_complete', files=2, bytes=8))
        self.env['finish_stage'](c, ev, c['stage']['log'])
        self.assertEqual(c['state'], 'parked')
        self.assertEqual(self.parked_ids(), [])

    def test_bad_staged_file_parks_alone_and_sibling_uploads(self):
        a, ra = self.file('a')
        b, rb = self.file('b')
        (self.pres / 'a' / 'a.mov').write_bytes(b'short')
        c = self.cohort('c1', [a, b], [ra, rb])
        self.env['external_rows'] = lambda: []
        self.env['import_'](c)
        self.assertEqual(c['state'], 'imported')
        self.assertEqual(self.parked_ids(), ['a'])
        (args,) = self.uploads
        self.assertEqual([pathlib.Path(x).name for x in args[2:-3]], ['b.mov'])
        mapping = json.loads(pathlib.Path(c['import']['mapping']['path']).read_text())
        self.assertEqual([m['source_id'] for m in mapping], ['b'])

    def test_missing_staged_file_parks_alone(self):
        a, ra = self.file('a')
        b, rb = self.file('b')
        (self.pres / 'a' / 'a.mov').unlink()
        c = self.cohort('c1', [a, b], [ra, rb])
        self.env['external_rows'] = lambda: []
        self.env['import_'](c)
        self.assertEqual((c['state'], self.parked_ids()), ('imported', ['a']))

    def test_unresolved_readback_parks_alone(self):
        a, ra = self.file('a')
        b, rb = self.file('b')
        c = self.cohort('c1', [a, b], [ra, rb])
        self.env['external_rows'] = lambda: []
        real = self.popen

        def popen(args, **kw):
            p = real(args, **kw)
            self.native.pop('n-a')
            return p

        self.env['subprocess'].Popen = popen
        self.env['import_'](c)
        self.assertEqual(c['state'], 'imported')
        self.assertEqual(self.parked_ids(), ['a'])
        self.assertEqual(c['bytes'], b['bytes'])
        self.assertEqual(len(self.uploads), 1)

    def test_restart_after_isolation_ignores_parked_stage_rows(self):
        a, ra = self.file('a')
        b, rb = self.file('b')
        (self.pres / 'a' / 'a.mov').write_bytes(b'short')
        c = self.cohort('c1', [a, b], [ra, rb])
        self.env['external_rows'] = lambda: []
        # Simulate an exit right after the upload started: state importing, no result.
        real = self.popen

        def crash(args, **kw):
            real(args, **kw)
            raise KeyboardInterrupt

        self.env['subprocess'].Popen = crash
        with self.assertRaises(KeyboardInterrupt):
            self.env['import_'](c)
        self.assertEqual((c['state'], [f['id'] for f in c['files']]), ('importing', ['b']))
        self.env['import_'](c)
        self.assertEqual(c['state'], 'imported')
        mapping = json.loads(pathlib.Path(c['import']['mapping']['path']).read_text())
        self.assertEqual([m['source_id'] for m in mapping], ['b'])

    def test_interrupted_import_keeps_whole_cohort_park(self):
        a, ra = self.file('a')
        (self.pres / 'a' / 'a.mov').write_bytes(b'short')
        c = self.cohort('c1', [a], [ra], state='importing')
        self.env['import_'](c)
        self.assertEqual(c['state'], 'parked')
        self.assertEqual(self.uploads, [])


class ImportOnlyTest(Harness):
    """(b) Verified-staged originals re-pin as import-only instead of being refused."""

    def pin_setup(self, files):
        cen = {
            f['id']: dict(
                parent_id='par',
                project_id='proj',
                file_size=f['bytes'],
                name=f['name'],
                folder_path='folder',
                media_type='video/mp4',
            )
            for f in files
        }
        self.env['census'] = lambda: cen
        self.env['preservation_state'] = lambda: (
            {p.name for p in self.pres.iterdir()},
            {q.name for p in self.pres.iterdir() for q in p.iterdir()},
        )

    def test_verified_staged_original_goes_to_import_only(self):
        a, ra = self.file('a')
        b, rb = self.file('b', stage=False)
        old = self.cohort('old', [a], [ra], state='parked')
        old['park'] = {'reason': 'synthetic'}
        c = self.cohort('new', [a, b], [], state='pending', terminal=False)
        self.pin_setup([a, b])
        self.env['pin'](c)
        self.assertEqual(c['state'], 'staging')
        self.assertEqual([f['id'] for f in c['files']], ['b'])
        io = self.ledger['cohorts'][self.ledger['cohorts'].index(c) + 1]
        self.assertEqual((io['cohort'], io['state'], io['import_only']), ('new-io', 'staged', True))
        self.assertEqual([f['id'] for f in io['files']], ['a'])
        self.assertEqual(self.parked_ids(), [])
        self.env['external_rows'] = lambda: []
        self.env['import_'](io)
        self.assertEqual(io['state'], 'imported')
        self.assertEqual(len(self.uploads), 1)

    def test_import_started_before_is_never_import_only(self):
        a, ra = self.file('a')
        old = self.cohort('old', [a], [ra], state='parked')
        old['import'] = {'started': 'earlier'}
        c = self.cohort('new', [a], [], state='pending', terminal=False)
        self.pin_setup([a])
        self.env['pin'](c)
        self.assertEqual(c['state'], 'parked')
        self.assertIn('already owns a directory', self.ledger['parked'][0]['reason'])

    def test_mapped_source_is_never_import_only(self):
        a, ra = self.file('a')
        self.cohort('old', [a], [ra], state='parked')
        c = self.cohort('new', [a], [], state='pending', terminal=False)
        self.scratch = [dict(source_id='a', aspect_id='n')]
        self.pin_setup([a])
        self.env['pin'](c)
        self.assertIn('native mapping', self.ledger['parked'][0]['reason'])

    def test_repinned_legacy_file_passes_the_import_team_guard(self):
        a, ra = self.file('a')
        c = self.cohort('old', [a], [ra], state='staging')
        del c['files'][0]['team']
        self.env['park_source'](c, c['files'][0], 'synthetic')
        self.env['REPIN'] = ['a']
        self.env['reconcile']()
        new = self.ledger['cohorts'][-1]
        new['state'], new['stage'] = 'staged', {'log': c['stage']['log']}
        self.env['external_rows'] = lambda: []
        self.env['import_'](new)
        self.assertEqual(new['state'], 'imported')

    def test_configured_repin_returns_parked_source_once(self):
        a, ra = self.file('a')
        c = self.cohort('old', [a], [ra], state='staging')
        self.env['park_source'](c, c['files'][0], 'synthetic')
        self.env['REPIN'] = ['a']
        self.env['reconcile']()
        self.env['reconcile']()
        new = [x for x in self.ledger['cohorts'] if x['cohort'].startswith('old-repin')]
        self.assertEqual(len(new), 1)
        self.assertEqual(new[0]['files'][0]['team'], TEAM)
        self.assertEqual(
            (new[0]['state'], new[0]['team'], new[0]['files'][0]['id']), ('pending', TEAM, 'a')
        )


class ExactCopySkipTest(Harness):
    """(g) Staging hash and bytes equal to a confirmed same-team mapping skip the import."""

    def test_exact_copy_is_skipped_without_credit(self):
        a, ra = self.file('a', content=b'same')
        b, rb = self.file('b', content=b'diff')
        self.receipts = [
            dict(
                source_id='first',
                aspect_id='n-first',
                team_id=TEAM,
                local_sha256=ra['local_sha256'],
                bytes=a['bytes'],
            )
        ]
        c = self.cohort('c1', [a, b], [ra, rb])
        self.env['external_rows'] = lambda: []
        self.env['import_'](c)
        self.assertEqual(c['state'], 'imported')
        (entry,) = self.ledger['skipped_exact_copy']
        self.assertEqual(
            (
                entry['source_id'],
                entry['state'],
                entry['first_source_id'],
                entry['first_aspect_id'],
                entry['credit'],
            ),
            ('a', 'skipped_exact_copy', 'first', 'n-first', False),
        )
        (args,) = self.uploads
        self.assertEqual([pathlib.Path(x).name for x in args[2:-3]], ['b.mov'])
        self.assertEqual(self.ledger['totals']['count'], 0)
        self.assertEqual(self.parked_ids(), [])

    def test_other_team_or_bytes_is_not_a_copy(self):
        a, ra = self.file('a', content=b'same')
        self.receipts = [
            dict(
                source_id='first',
                aspect_id='n',
                team_id='team-b',
                local_sha256=ra['local_sha256'],
                bytes=a['bytes'],
            )
        ]
        self.scratch = [
            dict(
                source_id='f2',
                aspect_id='n2',
                team_id=TEAM,
                local_sha256=ra['local_sha256'],
                bytes=a['bytes'] + 1,
            )
        ]
        c = self.cohort('c1', [a], [ra])
        self.env['external_rows'] = lambda: []
        self.env['import_'](c)
        self.assertNotIn('skipped_exact_copy', self.ledger)
        self.assertEqual(len(self.uploads), 1)

    def test_whole_cohort_of_copies_never_contacts_provider(self):
        a, ra = self.file('a', content=b'same')
        self.native = None
        self.env['listing'] = Mock(side_effect=AssertionError('no listing'))
        ext = dict(
            source_id='first',
            aspect_id='n',
            team_id=TEAM,
            local_sha256=ra['local_sha256'],
            bytes=a['bytes'],
        )
        self.env['external_rows'] = lambda: [ext]
        c = self.cohort('c1', [a], [ra])
        self.env['import_'](c)
        self.assertEqual(c['state'], 'exact_copy_skipped')
        self.assertEqual(self.uploads, [])
        self.assertEqual(c['exact_copies'][0]['first_source_id'], 'first')

    def test_interrupted_import_never_skips(self):
        a, ra = self.file('a', content=b'same')
        self.receipts = [
            dict(
                source_id='first',
                aspect_id='n',
                team_id=TEAM,
                local_sha256=ra['local_sha256'],
                bytes=a['bytes'],
            )
        ]
        self.native = {'n-a': dict(id='n-a', name='a.mov', size=a['bytes'])}
        c = self.cohort('c1', [a], [ra], state='importing')
        self.env['cohort_dir'](c).joinpath('pre-import.json').write_text('{"known":[]}')
        self.env['external_rows'] = lambda: []
        self.env['import_'](c)
        self.assertNotIn('skipped_exact_copy', self.ledger)
        self.assertEqual(c['state'], 'imported')
        self.assertEqual(self.uploads, [])


class ColdResumeWiringTest(Harness):
    """Portland: an interrupted stage reports validator state instead of a bare refusal."""

    def test_interrupted_stage_reports_resume_ready(self):
        a, ra = self.file('a', stage=False)
        (self.pres / 'a').mkdir()
        partial = self.pres / 'a' / 'a.mov.partial'
        partial.write_bytes(b'ab')
        sidecar = partial.with_name('a.mov.partial.validator.json')
        sidecar.write_text(
            json.dumps(
                dict(
                    source_id='a',
                    volume_uuid='VOL',
                    etag='"e1"',
                    total_bytes=4,
                    retained_bytes=2,
                    writer_pid=999999,
                    partial=str(partial),
                )
            )
        )
        c = self.cohort('c1', [a], [], state='staging', terminal=False)
        out = self.root / 'cohorts' / 'c1'
        out.mkdir(parents=True)
        (out / 'stage.out').write_text('{"event": "start"}\n')
        c['stage'] = {'attempts': 1, 'pid': 999999}
        self.env['alive'] = lambda pid, script: False
        orig = cold_resume.writer_alive
        cold_resume.writer_alive = lambda pid: False
        self.addCleanup(setattr, cold_resume, 'writer_alive', orig)
        self.env['cold_resume'] = type(
            'M',
            (),
            dict(
                validate=staticmethod(
                    lambda *a, **k: cold_resume.validate(*a, alive=lambda p: False, **k)
                ),
                Refused=cold_resume.Refused,
            ),
        )
        self.env['stage'](c)
        self.assertEqual(c['state'], 'parked')
        self.assertIn('validated for cold resume', c['park']['reason'])
        (row,) = c['park']['evidence'][0]['cold_resume']
        self.assertEqual((row['status'], row['offset'], row['total']), ('resume_ready', 2, 4))
        self.assertEqual(partial.read_bytes(), b'ab')


if __name__ == '__main__':
    unittest.main()
