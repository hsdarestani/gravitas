"""Validate immutable release evidence emitted by the reviewed workflows."""
import json
import re
import sys
from pathlib import Path


CI = '.github/workflows/platform-ci.yml'
STAGING = '.github/workflows/platform-staging.yml'


def exact_sha(value):
    if not re.fullmatch(r'[0-9a-f]{40}', value):
        raise ValueError('an immutable 40-character Git commit is required')
    return value


def approved_environment(data, branch_rules, branch='main'):
    rules = data.get('protection_rules', [])
    reviewers = next((r for r in rules if r.get('type') == 'required_reviewers'), {})
    staging_control = branch == 'ops/staging-release-control'
    if staging_control and data.get('name') != 'workspace-staging':
        raise ValueError('the staging control branch can only deploy to workspace-staging')
    if not reviewers.get('reviewers'):
        raise ValueError('the GitHub environment requires a human reviewer')
    if not staging_control and reviewers.get('prevent_self_review') is not True:
        raise ValueError('the GitHub environment requires prevent self-review')
    policy = data.get('deployment_branch_policy') or {}
    policies = branch_rules.get('branch_policies', [])
    if (policy.get('protected_branches') is not False or policy.get('custom_branch_policies') is not True
            or branch_rules.get('total_count') != 1 or len(policies) != 1
            or policies[0].get('type') != 'branch' or policies[0].get('name') != branch):
        raise ValueError(f'the GitHub environment must allow exactly the {branch} branch and no tags')
    admin_bypass = data.get('can_admins_bypass')
    if admin_bypass is True or (staging_control and admin_bypass is not False):
        raise ValueError('GitHub environment administrator bypass must be disabled')


def verified_run(data, repo, path, revision=None):
    if any((
        data.get('repository', {}).get('full_name') != repo,
        data.get('head_repository', {}).get('full_name') != repo,
        data.get('path', '').split('@')[0] != path,
        data.get('status') != 'completed',
        data.get('conclusion') != 'success',
    )):
        raise ValueError('wrong repository, workflow or unsuccessful validation')
    if revision is not None and data.get('head_sha') != revision:
        raise ValueError('CI did not test the selected commit')


def acceptance(data, revision, run_id):
    exact_sha(revision)
    if (data.get('revision') != revision or str(data.get('run_id')) != run_id
            or data.get('operation') != 'accept' or data.get('environment') != 'staging-final-approval'
            or data.get('status') != 'accepted'):
        raise ValueError('staging evidence does not accept this release revision')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._/-]{0,119}', data.get('qa', '')):
        raise ValueError('staging acceptance is missing a QA record')


def main(cmd, first, *args):
    data = json.loads(Path(first).read_text())
    if cmd == 'environment':
        approved_environment(data, json.loads(Path(args[0]).read_text()), *args[1:])
    elif cmd == 'ci':
        verified_run(data, args[0], CI, exact_sha(args[1]))
    elif cmd == 'staging':
        verified_run(data, args[0], STAGING)
        if data.get('event') != 'workflow_dispatch' or data.get('head_branch') != 'main':
            raise ValueError('staging approval must come from the reviewed main workflow')
    elif cmd == 'acceptance':
        acceptance(data, *args)
    else:
        raise ValueError('unknown release check')


if __name__ == '__main__':
    try:
        main(*sys.argv[1:])
    except (ValueError, KeyError, TypeError) as exc:
        raise SystemExit(str(exc)) from None
