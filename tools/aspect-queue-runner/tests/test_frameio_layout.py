import ast
import errno
import os
import pathlib
import sys
import tempfile
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import frameio_layout as fl  # noqa: E402

RUNNER = pathlib.Path(__file__).resolve().parents[1] / 'runner.py'


class DisplayedNameTest(unittest.TestCase):
    def test_exact_name_is_kept_byte_for_byte(self):
        nfd = 'Cafe\u0301 Interview  Take 2 .mov'
        self.assertEqual(fl.displayed_name(nfd, nfd), (nfd, None))

    def test_extension_frameio_does_not_display_is_dropped_and_reported(self):
        self.assertEqual(
            fl.displayed_name('Speaker reel', 'Speaker reel.mp4'), ('Speaker reel', '.mp4')
        )
        self.assertEqual(
            fl.displayed_name('Room tone 1', 'Room tone 1.WAV'), ('Room tone 1', '.WAV')
        )

    def test_extension_is_never_added_or_rewritten(self):
        for frameio, disk in (
            ('clip.mov', 'clip.mp4'),
            ('clip', 'clip copy.mp4'),
            ('clip', 'clip.mp4.mov'),
            ('clip', 'Clip.mp4'),
            ('clip.mp4', 'clip'),
        ):
            with self.subTest(frameio=frameio, disk=disk), self.assertRaises(fl.LayoutRefused):
                fl.displayed_name(frameio, disk)

    def test_names_that_cannot_be_written_exactly_are_refused(self):
        for bad in ('', '.', '..', 'a/b', 'a\x00b', 'x' * 256):
            with self.subTest(bad=bad[:8]), self.assertRaises(fl.LayoutRefused):
                fl.relative_path('Project', 'Folder', bad, bad)
        with self.assertRaises(fl.LayoutRefused):
            fl.relative_path('Project', 'A//B', 'n', 'n')

    def test_path_is_project_then_nested_folders_then_displayed_name(self):
        rel, hidden = fl.relative_path('AGI', 'YouTube/2024/Shorts', 'Ep 1', 'Ep 1.mp4')
        self.assertEqual(str(rel), 'AGI/YouTube/2024/Shorts/Ep 1')
        self.assertEqual(hidden, '.mp4')
        rel, _ = fl.relative_path('EP Shared', '', 'Promo.mov', 'Promo.mov')
        self.assertEqual(str(rel), 'EP Shared/Promo.mov')


class PlaceTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.base = pathlib.Path(t.name)
        self.root = self.base / 'layout'
        self.staged = self.base / 'stage' / 'uuid-1' / 'Ep 1.mp4'
        self.staged.parent.mkdir(parents=True)
        self.staged.write_bytes(b'original bytes')

    def test_hard_link_shares_bytes_and_leaves_staging_untouched(self):
        rel = pathlib.PurePosixPath('AGI/YouTube/Ep 1')
        self.assertEqual(fl.place(self.root, rel, self.staged), 'linked')
        dest = self.root / rel
        self.assertTrue(os.path.samefile(dest, self.staged))
        self.assertEqual(self.staged.stat().st_nlink, 2)
        self.assertEqual(self.staged.read_bytes(), b'original bytes')
        self.assertEqual(fl.place(self.root, rel, self.staged), 'already_linked')

    def test_different_file_at_the_exact_name_is_never_overwritten(self):
        rel = pathlib.PurePosixPath('AGI/Ep 1')
        (self.root / 'AGI').mkdir(parents=True)
        (self.root / rel).write_bytes(b'other')
        with self.assertRaises(fl.LayoutRefused):
            fl.place(self.root, rel, self.staged)
        self.assertEqual((self.root / rel).read_bytes(), b'other')

    def test_volume_without_hard_links_is_a_permanent_refusal(self):
        real = os.link
        os.link = Mock(side_effect=OSError(errno.ENOTSUP, 'not supported'))
        try:
            with self.assertRaises(fl.LayoutRefused):
                fl.place(self.root, pathlib.PurePosixPath('AGI/Ep 1'), self.staged)
            os.link = Mock(side_effect=PermissionError(errno.EACCES, 'denied'))
            with self.assertRaises(PermissionError):
                fl.place(self.root, pathlib.PurePosixPath('AGI/Ep 2'), self.staged)
        finally:
            os.link = real

    def test_symlinks_are_refused(self):
        (self.root).mkdir()
        (self.root / 'AGI').symlink_to(self.base)
        with self.assertRaises(fl.LayoutRefused):
            fl.place(self.root, pathlib.PurePosixPath('AGI/Ep 1'), self.staged)
        link = self.base / 'link.mp4'
        link.symlink_to(self.staged)
        with self.assertRaises(fl.LayoutRefused):
            fl.place(self.root, pathlib.PurePosixPath('EP/Ep 1'), link)


class RunnerLayoutStepTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        base = pathlib.Path(t.name) / 'Frame.io Transfer (December 2026)'
        self.stage_root = base / 'originals'
        self.layout_root = base / 'Frame.io layout'
        self.stage_root.mkdir(parents=True)
        self.ledger = {'cohorts': [], 'parked': []}
        self.saves = []
        self.events = []
        self.env = dict(
            pathlib=pathlib,
            frameio_layout=fl,
            LAYOUT={'root': 'Frame.io layout'},
            LAYOUT_ROOT=self.layout_root,
            LAYOUT_PROJECTS={'proj-agi': 'AGI', 'proj-ep': 'EP Shared'},
            ROOT=self.stage_root,
            volume_ok=lambda: True,
            LEDGER=self.ledger,
            utc=lambda: 'now',
            log=lambda e, **kw: self.events.append((e, kw)),
            save=lambda *a: self.saves.append(a),
            subprocess=Mock(side_effect=AssertionError('no external calls')),
        )
        tree = ast.parse(RUNNER.read_text())
        tree.body = [
            n
            for n in tree.body
            if isinstance(n, ast.FunctionDef) and n.name in {'lay_out', 'staged_original'}
        ]
        exec(compile(tree, str(RUNNER), 'exec'), self.env)

    def stage(self, sid, disk_name, data=b'1234'):
        d = self.stage_root / sid
        d.mkdir()
        (d / disk_name).write_bytes(data)

    def cohort(self, state, folder, *files):
        c = {'cohort': 'c' + str(len(self.ledger['cohorts'])), 'state': state, 'folder': folder}
        c['files'] = [dict(id=i, name=n, project=p, bytes=4) for i, n, p in files]
        self.ledger['cohorts'].append(c)
        return c

    def test_configured_projects_are_laid_out_exactly_and_ids_stay_in_tracking(self):
        self.stage('uuid-a', 'Ep 1.mp4')
        self.stage('uuid-b', 'Promo.mov')
        self.stage('uuid-c', 'Other.mov')
        self.cohort('published', 'YouTube/2024', ('uuid-a', 'Ep 1', 'proj-agi'))
        self.cohort('staged', 'Promos', ('uuid-b', 'Promo.mov', 'proj-ep'))
        self.cohort('staged', 'X', ('uuid-c', 'Other.mov', 'proj-other'))
        self.env['lay_out']()
        a = self.layout_root / 'AGI' / 'YouTube' / '2024' / 'Ep 1'
        b = self.layout_root / 'EP Shared' / 'Promos' / 'Promo.mov'
        self.assertTrue(os.path.samefile(a, self.stage_root / 'uuid-a' / 'Ep 1.mp4'))
        self.assertTrue(os.path.samefile(b, self.stage_root / 'uuid-b' / 'Promo.mov'))
        rec = self.ledger['layout']
        self.assertEqual(set(rec), {'uuid-a', 'uuid-b'})
        self.assertEqual(rec['uuid-a']['hidden_extension'], '.mp4')
        self.assertEqual(rec['uuid-a']['original_basename'], 'Ep 1.mp4')
        every = [str(p) for p in self.layout_root.rglob('*')]
        self.assertFalse(any('uuid' in p for p in every))
        self.assertEqual(len(self.saves), 1)
        self.env['lay_out']()
        self.assertEqual(len(self.saves), 1)

    def test_publish_blocked_cohort_is_laid_out(self):
        self.stage('uuid-a', 'A.mov')
        self.cohort('publish_blocked', 'F', ('uuid-a', 'A.mov', 'proj-agi'))
        self.env['lay_out']()
        self.assertEqual(self.ledger['layout']['uuid-a']['state'], 'linked')

    def test_pending_and_parked_cohorts_are_not_laid_out(self):
        self.stage('uuid-a', 'A.mov')
        self.cohort('pending', 'F', ('uuid-a', 'A.mov', 'proj-agi'))
        self.cohort('parked', 'F', ('uuid-a', 'A.mov', 'proj-agi'))
        self.env['lay_out']()
        self.assertFalse(self.layout_root.exists())

    def test_same_displayed_name_in_one_folder_refuses_the_second_without_parking(self):
        self.stage('uuid-a', 'Take.wav', b'aaaa')
        self.stage('uuid-b', 'Take.wav', b'bbbb')
        c = self.cohort(
            'imported', 'Audio', ('uuid-a', 'Take', 'proj-agi'), ('uuid-b', 'Take', 'proj-agi')
        )
        self.env['lay_out']()
        rec = self.ledger['layout']
        self.assertEqual(rec['uuid-a']['state'], 'linked')
        self.assertEqual(rec['uuid-b']['state'], 'refused')
        self.assertEqual(c['state'], 'imported')
        self.assertEqual(len(c['files']), 2)
        self.assertEqual((self.layout_root / 'AGI' / 'Audio' / 'Take').read_bytes(), b'aaaa')

    def test_name_mismatch_is_refused_and_staging_is_unchanged(self):
        self.stage('uuid-a', 'renamed.mov')
        self.cohort('staged', 'F', ('uuid-a', 'Original.mov', 'proj-agi'))
        self.env['lay_out']()
        self.assertEqual(self.ledger['layout']['uuid-a']['state'], 'refused')
        self.assertTrue((self.stage_root / 'uuid-a' / 'renamed.mov').exists())
        self.assertFalse(self.layout_root.exists())

    def test_unmounted_volume_does_nothing_and_os_errors_retry(self):
        self.stage('uuid-a', 'A.mov')
        self.cohort('staged', 'F', ('uuid-a', 'A.mov', 'proj-agi'))
        self.env['volume_ok'] = lambda: False
        self.env['lay_out']()
        self.assertNotIn('layout', self.ledger)
        self.env['volume_ok'] = lambda: True
        self.env['ROOT'] = self.stage_root / 'missing'
        self.env['lay_out']()
        self.assertEqual(self.ledger['layout'], {})
        self.env['ROOT'] = self.stage_root
        real = fl.place
        fl.place = Mock(side_effect=PermissionError('denied'))
        try:
            self.env['lay_out']()
        finally:
            fl.place = real
        self.assertEqual(self.ledger['layout'], {})
        self.assertIn('layout_deferred', [e for e, _ in self.events])
        self.env['lay_out']()
        self.assertEqual(self.ledger['layout']['uuid-a']['state'], 'linked')

    def test_no_layout_configuration_is_a_no_op(self):
        self.env['LAYOUT'] = None
        self.stage('uuid-a', 'A.mov')
        self.cohort('staged', 'F', ('uuid-a', 'A.mov', 'proj-agi'))
        self.env['lay_out']()
        self.assertNotIn('layout', self.ledger)


if __name__ == '__main__':
    unittest.main()
