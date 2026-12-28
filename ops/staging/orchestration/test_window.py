import os
from pathlib import Path
import tempfile
import unittest

import window


class ManagedWindow(unittest.TestCase):
    def setUp(self):
        self.live, self.rev, self.main, self.blob = [x * 40 for x in 'abcd']
        repo = {'full_name': window.REPO}
        actor = {'login': 'hsdarestani'}
        run = dict(repository=repo, head_repository=repo, id=12, actor=actor, triggering_actor=actor,
                   head_sha=self.main, head_branch='main', event='workflow_dispatch',
                   run_attempt=1, status='in_progress', path=window.WORKFLOW)
        self.stage = dict(name=f'stage deploy {self.rev} {self.live} pr/890 56',
                          head_sha=self.main, status='in_progress')
        self.select = dict(name='select', head_sha=self.main, status='completed', conclusion='success')
        self.api = {'actions/runs/12': run, 'branches/main': {'commit': {'sha': self.main}},
                    'contents/' + window.WORKFLOW + '?ref=' + self.main: {'sha': self.blob},
                    'actions/runs/12/jobs?per_page=100': dict(total_count=2, jobs=[self.select, self.stage]),
                    'actions/runs/56': dict(repository=repo, head_repository=repo, head_sha=self.rev,
                                            path='.github/workflows/platform-ci.yml',
                                            status='completed', conclusion='success')}

    def verify(self):
        return window.verify(self.rev, self.live, '12', 'pr/890', self.blob, self.api.__getitem__)

    def test_exact_authorization_and_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            record = self.verify()
            window.issue(root, record)
            marker = root / 'qa-release'
            self.assertEqual(marker.read_bytes(), (self.live + '\n').encode())
            self.assertEqual(marker.stat().st_mode & 0o777, 0o600)
            marker.unlink()
            with self.assertRaises(FileExistsError):
                window.issue(root, record)
            self.assertFalse(marker.exists())

    def test_denies_unsafe_evidence(self):
        for obj, key, value in [(self.stage, 'status', 'waiting'), (self.select, 'conclusion', 'failure'),
                                (self.stage, 'name', self.stage['name'].replace(self.rev, self.main)),
                                (self.stage, 'name', self.stage['name'].replace(self.live, self.rev)),
                                (self.api['actions/runs/12'], 'run_attempt', 2),
                                (self.api['actions/runs/12'], 'actor', {'login': 'other'}),
                                (self.api['actions/runs/56'], 'head_sha', self.main),
                                (self.api['branches/main']['commit'], 'sha', self.rev)]:
            with self.subTest(key=key):
                old = obj[key]
                obj[key] = value
                with self.assertRaises(ValueError):
                    self.verify()
                obj[key] = old

    def test_preserve_manual_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ('qa-hold', 'qa-release'):
                path = root / name
                for link in (True, False):
                    if link:
                        path.symlink_to(root / 'missing')
                    else:
                        path.write_text('operator')
                    with self.assertRaises(ValueError):
                        window.issue(root, self.verify())
                    self.assertTrue(os.path.lexists(path))
                    path.unlink()
