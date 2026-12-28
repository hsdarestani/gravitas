import json
import os
from pathlib import Path
import subprocess
import unittest


class LiveEvidence(unittest.TestCase):
    def setUp(self):
        self.sha = 'a' * 40
        self.repo = 'hsdarestani/gravitas'
        self.run = dict(id=11, head_sha=self.sha, run_attempt=1, status='completed',
                        conclusion='success', path='.github/workflows/staging-self-service.yml',
                        head_branch='release/consolidated-staging', event='push',
                        actor=dict(login='kiaa-raad'), triggering_actor=dict(login='kiaa-raad'),
                        repository=dict(full_name=self.repo), head_repository=dict(full_name=self.repo))
        self.jobset = dict(total_count=1, jobs=[dict(name='deploy', status='completed',
                                                   head_sha=self.sha, conclusion='success')])

    def check_run(self, tip=None, run_id=None):
        env = dict(os.environ, GITHUB_REPOSITORY=self.repo, LIVE=self.sha,
                   LIVE_RUN=run_id or str(self.run['id']), RUN=json.dumps(self.run),
                   TIP=json.dumps({'object': {'sha': tip or self.sha}}), JOBS=json.dumps(self.jobset))
        script = """
        gh() {
          case "$2" in
            */git/ref/heads/release/consolidated-staging) echo "$TIP";;
            */actions/runs/$LIVE_RUN) echo "$RUN";;
            */actions/runs/$LIVE_RUN/jobs?per_page=100) echo "$JOBS";;
            *) return 1;;
          esac
        }
        source ./verify-live.sh
        """
        return subprocess.run(['bash','-c',script], cwd=Path(__file__).parent,
                              env=env, capture_output=True).returncode

    def test_exact_run_and_tip(self):
        self.assertEqual(self.check_run(), 0)
        self.assertNotEqual(self.check_run('b' * 40), 0)
        self.assertNotEqual(self.check_run(run_id='12'), 0)
        self.assertNotEqual(self.check_run(run_id='11 x'), 0)
        for key, value in (('head_sha', 'b' * 40), ('run_attempt', 2), ('event', 'pull_request'),
                           ('head_branch', 'main'), ('path', 'another.yml'), ('conclusion','failure'),
                           ('actor', {'login':'other'}), ('head_repository', {'full_name':'another/repo'})):
            with self.subTest(key=key):
                old = self.run[key]
                self.run[key] = value
                self.assertNotEqual(self.check_run(), 0)
                self.run[key] = old

    def test_skipped_or_incomplete_deploy(self):
        self.jobset['total_count'] = 2
        self.assertNotEqual(self.check_run(), 0)
        self.jobset['total_count'] = 1
        self.jobset['jobs'][0]['conclusion'] = 'skipped'
        self.assertNotEqual(self.check_run(), 0)
