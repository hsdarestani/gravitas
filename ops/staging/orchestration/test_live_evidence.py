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


class RebindEvidence(unittest.TestCase):
    def setUp(self):
        self.repo = 'hsdarestani/gravitas'
        self.sha = 'd32892b3dffba0b22765ed07630efdbd4f0ba7cd'
        prior = 'ad6ff2c8a4f6a09cfc0ab65d683d1b6bdb3d2784'
        self.run = dict(id=45, run_attempt=1, head_sha='b' * 40, status='completed',
                        conclusion='success', path='.github/workflows/platform-staging.yml',
                        head_branch='main', event='workflow_dispatch',
                        actor=dict(login='hsdarestani'), triggering_actor=dict(login='hsdarestani'),
                        repository=dict(full_name=self.repo), head_repository=dict(full_name=self.repo))
        self.job = dict(name=f'stage deploy {self.sha} {prior} pr/912 52576413317', head_sha='b' * 40,
                        status='completed', conclusion='success')

    def check_run(self, *, deployment='45', blob='c' * 40, job=None, **changes):
        env = dict(os.environ, GITHUB_REPOSITORY=self.repo, LIVE=self.sha,
                   GITHUB_SHA='b' * 40, LIVE_RUN=deployment, RUN=json.dumps({**self.run, **changes}),
                   BLOB=json.dumps({'sha': blob}),
                   JOBS=json.dumps(dict(total_count=1, jobs=[{**self.job, **(job or {})}])))
        script = """
        gh() {
          case "$2" in
            */actions/runs/$LIVE_RUN) echo "$RUN";;
            */actions/runs/$LIVE_RUN/jobs?per_page=100) echo "$JOBS";;
            */contents/.github/workflows/platform-staging.yml?ref=$GITHUB_SHA) echo "$BLOB";;
            *) return 1;;
          esac
        }
        git() { printf '%040d' 0 | tr 0 c; }
        source ./verify-912.sh
        """
        return subprocess.run(['bash','-c',script], cwd=Path(__file__).parent,
                              env=env, capture_output=True).returncode

    def test_only_exact_deployment_and_workflow_can_rebind(self):
        self.assertEqual(self.check_run(), 0)
        for args in (dict(deployment='46'), dict(deployment='45 x'), dict(run_attempt=2),
                     dict(blob='f' * 40), dict(conclusion='failure'), dict(head_branch='not-main'),
                     dict(triggering_actor=dict(login='other')), dict(job={'conclusion':'skipped'}),
                     dict(job={'head_sha': 'd' * 40}), dict(job={'name':self.job['name'][:-1] + '8'}),
                     dict(job={'name':self.job['name'].replace('pr/912','pr/908')})):
            with self.subTest(args=args):
                self.assertNotEqual(self.check_run(**args), 0)

    def test_restore_guard_requires_its_own_pr_ci_and_predecessor(self):
        prior, self.sha = self.sha, '1e8ff95dc78db88abacaa3532ee5958561f1a931'
        self.assertNotEqual(self.check_run(), 0)
        self.job['name'] = f'stage deploy {self.sha} {prior} pr/920 52634327914'
        self.assertEqual(self.check_run(), 0)
        for value in (prior, 'pr/920', '52634327914'):
            self.assertNotEqual(self.check_run(job={'name': self.job['name'].replace(value, 'wrong')}), 0)

    def test_admin_reporting_pins_the_920_predecessor_and_932_ci(self):
        self.sha = 'dd8acc9f277cf56b1cca9a356fa7151bff877dd8'
        prior = '1e8ff95dc78db88abacaa3532ee5958561f1a931'
        self.job['name'] = f'stage deploy {self.sha} {prior} pr/932 52701315859'
        self.assertEqual(self.check_run(), 0)
        for value in (prior, 'pr/932', '52701315859'):
            self.assertNotEqual(self.check_run(job={'name': self.job['name'].replace(value, 'wrong')}), 0)

    def test_studio_import_pins_the_932_predecessor_and_939_ci(self):
        self.sha = '91cfd8904d4ab579751d7962e6379e6b3d1a6d91'
        prior = 'dd8acc9f277cf56b1cca9a356fa7151bff877dd8'
        self.job['name'] = f'stage deploy {self.sha} {prior} pr/939 52792379510'
        self.assertEqual(self.check_run(), 0)
        for value in (prior, 'pr/939', '52792379510'):
            self.assertNotEqual(self.check_run(job={'name': self.job['name'].replace(value, 'wrong')}), 0)
