"""Sanitized retained-folder contract, with no real media, account or provider."""

import csv
import json
import os
import pathlib
import subprocess
import sys
from unittest.mock import Mock, patch

from test_followup_1219 import Harness

HERE = pathlib.Path(__file__).resolve().parents[1]


class FolderContractTest(Harness):
    def retained(self):
        f, row = self.file('source-a', content=b'aaaa', stage=False)
        p = self.pres / '@Channel' / 'Extra Footage' / 'Trip' / 'Coffee Shop' / 'B Roll' / f['name']
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b'aaaa')
        f['source_locator'] = dict(
            source_id=f['id'],
            name=f['name'],
            bytes=f['bytes'],
            source_project_id=f['project'],
            source_parent_id=f['parent'],
            local_path=str(p),
            source_root=str(self.pres),
        )
        return f, row, p

    def test_import_only_resolves_retained_folder_without_uuid_directory(self):
        f, row, p = self.retained()
        self.assertTrue(self.env['import_only_ok'](f, row))
        self.assertFalse((self.pres / f['id']).exists())
        self.assertEqual(p.read_bytes(), b'aaaa')

    def test_import_uses_exact_retained_path(self):
        f, row, p = self.retained()
        c = self.cohort('retained', [f], [row])
        self.env['external_rows'] = lambda: []
        self.env['import_'](c)
        self.assertEqual(c['state'], 'imported')
        self.assertEqual(self.uploads[0][2], str(p))
        self.assertEqual(c['files'][0]['id'], 'source-a')
        self.assertFalse((self.pres / f['id']).exists())
        self.assertEqual(p.read_bytes(), b'aaaa')

    def test_same_size_retained_content_mismatch_cannot_repin(self):
        f, row, p = self.retained()
        p.write_bytes(b'bbbb')
        self.assertFalse(self.env['import_only_ok'](f, row))

    def test_same_size_retained_content_mismatch_cannot_upload_or_map(self):
        f, row, p = self.retained()
        p.write_bytes(b'bbbb')
        c = self.cohort('mismatch', [f], [row])
        self.env['external_rows'] = lambda: []
        self.env['import_'](c)
        self.assertEqual(c['state'], 'parked')
        self.assertEqual(self.uploads, [])
        self.assertNotIn('mapping', c.get('import', {}))
        self.assertEqual(p.read_bytes(), b'bbbb')

    def test_retained_repin_requires_valid_hash_and_decode_evidence(self):
        f, row, _ = self.retained()
        for field, value in (
            ('local_sha256', None),
            ('local_sha256', 'not-a-hash'),
            ('source_range_and_etag', False),
            ('full_audio_video_decode', False),
        ):
            with self.subTest(field=field, value=value):
                self.assertFalse(self.env['import_only_ok'](f, dict(row, **{field: value})))

    def test_crosswalk_preserves_inflight_paths_and_finishes_native_readback(self):
        self.env['external_rows'] = lambda: []
        for index, (state, has_locator) in enumerate(
            (('importing', False), ('importing', True), ('staged', False), ('staged', True))
        ):
            with self.subTest(state=state, has_locator=has_locator):
                f, row = self.file(f'legacy-{index}', content=b'aaaa')
                legacy = self.pres / f['id'] / f['name']
                alternate = self.pres / 'retained' / f['name']
                alternate.parent.mkdir(exist_ok=True)
                alternate.write_bytes(b'bbbb')
                locator = dict(
                    source_id=f['id'],
                    name=f['name'],
                    bytes=f['bytes'],
                    source_project_id=f['project'],
                    source_parent_id=f['parent'],
                    local_path=str(alternate),
                    source_root=str(self.pres),
                )
                c = self.cohort(f'inflight-{index}', [f], [row], state=state)
                d = self.env['cohort_dir'](c)
                (d / 'pre-import.json').write_text('{"known": []}')
                if state == 'staged':
                    (d / 'upload-result.json').write_text('{"exit": 0, "result": {}}')
                before = json.dumps(c, sort_keys=True)
                self.env['policy'].bind_source_locators(
                    self.ledger,
                    {f['id']: locator} if has_locator else {},
                    self.root / 'cohorts',
                )
                self.assertEqual(json.dumps(c, sort_keys=True), before)
                self.native = {'existing': dict(id='existing', name=f['name'], size=f['bytes'])}
                self.env['import_'](c)
                self.assertEqual(c['state'], 'imported')
                mapping = json.loads(pathlib.Path(c['import']['mapping']['path']).read_text())
                self.assertEqual(mapping[0]['path'], str(legacy))
                self.assertEqual(self.uploads, [])

    def test_default_binding_keeps_inflight_state_unchanged(self):
        for state in ('staging', 'importing', 'staged'):
            f, row = self.file(state, content=b'aaaa')
            c = self.cohort('existing-' + state, [f], [row], state=state)
            d = self.env['cohort_dir'](c)
            (d / 'upload-result.json').write_text('{"exit": 0, "result": {}}')
        before = json.dumps(self.ledger, sort_keys=True)
        self.env['policy'].bind_source_locators(self.ledger, {})
        self.assertEqual(json.dumps(self.ledger, sort_keys=True), before)

    def legacy_staging_with_crosswalk(self, has_locator, adopted):
        f, row = self.file(f'legacy-{has_locator}-{adopted}', content=b'aaaa')
        c = self.cohort(f['id'], [f], [], state='staging', terminal=False)
        d = self.env['cohort_dir'](c)
        out = d / 'stage.out'
        start = {'event': 'start', 'asset_id': f['id']}
        out.write_text(json.dumps(start) + '\n')
        c['stage'] = {'pid': 4242, 'attempts': 1, 'log': str(out)}
        alternate = self.pres / 'retained' / f['name']
        alternate.parent.mkdir(exist_ok=True)
        alternate.write_bytes(b'bbbb')
        partial = self.pres / f['id'] / (f['name'] + '.partial')
        partial.write_bytes(b'aa')
        locator = dict(
            source_id=f['id'],
            name=f['name'],
            bytes=f['bytes'],
            source_project_id=f['project'],
            source_parent_id=f['parent'],
            local_path=str(alternate),
            source_root=str(self.pres),
        )
        worker = Mock(pid=4242)
        worker.poll.side_effect = [None, 0]
        self.env['CHILD'][:] = [] if adopted else [worker]
        alive = Mock(side_effect=[True, True, False])
        self.env['alive'] = alive
        self.env['subprocess'].Popen = self.provider
        self.env['build_cfg'] = self.provider

        def finish_worker(_seconds):
            events = [start, row, {'event': 'batch_complete', 'files': 1, 'bytes': f['bytes']}]
            out.write_text(''.join(json.dumps(e) + '\n' for e in events))

        self.env['time'].sleep.side_effect = finish_worker
        before = json.dumps(c, sort_keys=True)
        self.env['policy'].bind_source_locators(
            self.ledger, {f['id']: locator} if has_locator else {}, self.root / 'cohorts'
        )
        bound = json.dumps(c, sort_keys=True)
        self.env['stage'](c)
        self.assertEqual(c['state'], 'staged')
        self.assertEqual(bound, before)
        self.assertEqual(
            alive.call_count if adopted else worker.poll.call_count, 3 if adopted else 2
        )
        worker.terminate.assert_not_called()
        self.assertNotIn('source_locator', c['files'][0])
        self.assertNotIn('retained_locator_required', c['files'][0])
        self.assertNotIn('import', c)
        self.assertEqual(partial.read_bytes(), b'aa')
        self.assertEqual(alternate.read_bytes(), b'bbbb')
        self.assertEqual((self.pres / f['id'] / f['name']).read_bytes(), b'aaaa')
        self.assertEqual(self.uploads, [])
        self.provider.assert_not_called()

    def test_crosswalk_keeps_legacy_child_monitored_until_staged(self):
        for has_locator in (False, True):
            with self.subTest(has_locator=has_locator):
                self.legacy_staging_with_crosswalk(has_locator, adopted=False)

    def test_crosswalk_adopts_legacy_worker_until_staged(self):
        for has_locator in (False, True):
            with self.subTest(has_locator=has_locator):
                self.legacy_staging_with_crosswalk(has_locator, adopted=True)

    def test_external_mapping_accepts_only_exact_locator(self):
        f, row, p = self.retained()
        f['local_sha256'] = row['local_sha256']
        mapping = dict(
            source_id=f['id'],
            path=str(p),
            bytes=f['bytes'],
            local_sha256=row['local_sha256'],
            aspect_id='native-a',
            team_id=f['team'],
        )
        policy = self.env['policy']
        accepted, conflicts = policy.exact_external([mapping], {f['id']: f}, self.pres)
        self.assertEqual(conflicts, {})
        self.assertEqual(set(accepted), {f['id']})
        wrong = dict(mapping, path=str(self.pres / f['id'] / f['name']))
        self.assertEqual(policy.exact_external([wrong], {f['id']: f}, self.pres)[0], {})

    def test_partial_check_uses_locator_and_never_resumes(self):
        f, _, p = self.retained()
        partial = p.with_name(p.name + '.partial')
        partial.write_bytes(b'aa')
        _, rows = self.env['cold_resume_check'](dict(files=[f]))
        self.assertEqual(rows[0]['status'], 'no_validator_sidecar')
        self.assertEqual(partial.read_bytes(), b'aa')
        self.provider.assert_not_called()

    def test_locator_identity_and_path_changes_refuse_without_upload(self):
        for field, value in (
            ('source_id', 'different'),
            ('name', 'other.mov'),
            ('bytes', 9),
            ('source_parent_id', 'different'),
            ('source_project_id', 'different'),
            ('local_path', str(self.root / 'outside.mov')),
            ('local_path', str(self.pres / '..' / 'outside.mov')),
        ):
            f, row, _ = self.retained()
            f['source_locator'][field] = value
            with self.subTest(field=field, value=value):
                self.assertFalse(self.env['import_only_ok'](f, row))
        self.assertEqual(self.uploads, [])

    def test_symlink_ancestor_refuses(self):
        f, row, p = self.retained()
        alias = self.pres / 'alias'
        alias.symlink_to(p.parent, target_is_directory=True)
        f['source_locator']['local_path'] = str(alias / p.name)
        self.assertFalse(self.env['import_only_ok'](f, row))

    def test_retained_mode_never_launches_download_worker(self):
        f, _, _ = self.retained()
        f['retained_locator_required'] = True
        c = self.cohort('staging', [f], [], state='staging')
        self.env['build_cfg'] = Mock(
            side_effect=AssertionError('retained source attempted download configuration')
        )
        self.env['stage'](c)
        self.assertEqual(c['state'], 'parked')
        self.assertIn('never launches', c['park']['reason'])
        self.provider.assert_not_called()
        self.assertEqual(self.uploads, [])

    def test_retained_file_without_verified_stage_is_not_downloaded(self):
        f, _, p = self.retained()
        f['retained_locator_required'] = True
        c = self.cohort('pending', [f], [], state='pending')
        self.env.update(
            BASE=self.pres,
            census=lambda: {
                f['id']: dict(
                    parent_id=f['parent'],
                    project_id=f['project'],
                    file_size=f['bytes'],
                    name=f['name'],
                    folder_path=c['folder'],
                    media_type='video/mp4',
                )
            },
        )
        self.env['pin'](c)
        self.assertEqual(c['state'], 'parked')
        self.assertIn('no download', self.ledger['parked'][0]['reason'])
        self.assertNotIn('scope', c)
        self.assertEqual(p.read_bytes(), b'aaaa')
        self.provider.assert_not_called()

    def test_current_crosswalk_required_after_repin_and_history_unchanged(self):
        f, row, _ = self.retained()
        policy = self.env['policy']
        prior = self.cohort('published', [f], [row], state='published')
        before = json.dumps(prior, sort_keys=True)
        pending = self.cohort('repin', [dict(f)], [], state='pending')
        with self.assertRaises(ValueError):
            policy.bind_source_locators(self.ledger, {})
        self.assertNotIn('retained_locator_required', pending['files'][0])
        self.assertEqual(json.dumps(prior, sort_keys=True), before)
        pending['files'][0].pop('source_locator')
        policy.bind_source_locators(self.ledger, {})
        self.assertTrue(pending['files'][0]['retained_locator_required'])
        self.assertFalse(self.env['import_only_ok'](pending['files'][0], row))
        self.assertEqual(json.dumps(prior, sort_keys=True), before)

    def test_partial_validator_cannot_redirect_to_a_sibling(self):
        f, _, p = self.retained()
        partial = p.with_name(p.name + '.partial')
        partial.write_bytes(b'aa')
        partial.with_name(partial.name + '.validator.json').write_text(
            json.dumps({'partial': str(p.parent / 'other.partial')})
        )
        with patch.object(self.env['cold_resume'], 'validate') as validate:
            _, rows = self.env['cold_resume_check'](dict(files=[f]))
            validate.assert_not_called()
        self.assertEqual(rows[0]['status'], 'refused')
        self.assertEqual(partial.read_bytes(), b'aa')

    def test_csv_binding_is_exact_id_and_metadata_not_basename(self):
        f, _, p = self.retained()
        path = self.root / 'locators.csv'
        row = dict(f['source_locator'])
        row.pop('source_root')
        with path.open('w') as stream:
            w = csv.DictWriter(stream, fieldnames=list(row))
            w.writeheader()
            w.writerow(row)
        c = self.cohort('pending', [dict(f)], [], state='pending')
        c['files'][0].pop('source_locator')
        policy = self.env['policy']
        rows = policy.load_source_locators(path, self.pres)
        policy.bind_source_locators(self.ledger, rows)
        self.assertEqual(c['files'][0]['source_locator']['local_path'], str(p))
        self.assertEqual(c['files'][0]['id'], 'source-a')
        self.assertTrue(c['files'][0]['retained_locator_required'])
        bad = dict(rows, **{'source-a': dict(rows['source-a'], source_parent_id='other')})
        with self.assertRaises(ValueError):
            policy.bind_source_locators(self.ledger, bad)
        with path.open('a', newline='') as stream:
            csv.DictWriter(stream, fieldnames=list(row)).writerow(row)
        with self.assertRaises(ValueError):
            policy.load_source_locators(path, self.pres)


class UserContextTest(Harness):
    def test_entrypoint_runs_without_private_config_or_packet(self):
        env = dict(os.environ, ASPECT_QUEUE_CONFIG=str(self.root / 'unreadable-private-config'))
        result = subprocess.run(
            [
                sys.executable,
                '-B',
                str(HERE / 'user_context.py'),
                '--uid',
                str(os.getuid()),
                '--home',
                str(pathlib.Path.home()),
                '--aspect',
                str(self.root / 'missing-cli'),
            ],
            env=env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 2)
        receipt = json.loads(result.stdout)
        self.assertFalse(receipt['operation_ready'])
        self.assertEqual(receipt['scope'], 'user_context_only')
        self.assertEqual(receipt['phase'], 'cli')
        self.assertNotIn('Traceback', result.stderr)

    def test_own_user_contract_and_cross_user_refusal(self):
        sys.path.insert(0, str(HERE))
        import user_context

        home = self.root / 'home'
        aspect = home / '.aspect' / 'bin' / 'aspect'
        aspect.parent.mkdir(parents=True)
        aspect.write_bytes(b'synthetic executable')
        aspect.chmod(0o700)
        with patch.object(user_context.pwd, 'getpwuid') as account:
            account.return_value.pw_dir = str(home)
            with patch.dict(os.environ, HOME=str(home)):
                self.assertEqual(
                    user_context.validate(os.getuid(), home, aspect)['uid'], os.getuid()
                )
                with self.assertRaises(user_context.Refused):
                    user_context.validate(os.getuid() + 1, home, aspect)
                with self.assertRaises(user_context.Refused):
                    user_context.validate(os.getuid(), self.root, aspect)


if __name__ == '__main__':
    import unittest

    unittest.main()
