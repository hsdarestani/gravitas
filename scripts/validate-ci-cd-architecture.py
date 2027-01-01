from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WF = ROOT / '.github' / 'workflows'


def text(name):
    return (WF / name).read_text(encoding='utf-8')


def assert_true(condition, message):
    if not condition:
        raise SystemExit(message)

readiness = text('openedx-readiness.yml')
assert_true('workflow_dispatch:' in readiness and '\n  push:' not in readiness, 'Open edX readiness must be manual-only')
assert_true('group: gravitas-readonly-diagnostics' in readiness, 'Readiness must have its independent lock')
assert_true('group: gravitas-production' not in readiness, 'Readiness must not use production lock')

historical = {
    'science-universe-release-357.yml',
    'export-open-tasks.yml',
    'canonical-208-postdeploy-recover.yml',
    'cleanup-production-e2e-users.yml',
    'enable-content-proxy.yml',
    'forum-pulsar-provision.yml',
    'provision-kiarash-core.yml',
    'pulsar-public-acceptance.yml',
    'repair-operating-roadmap.yml',
    'reviewed-task-consolidation-once.yml',
    'team-folder-migration.yml',
}
for name in historical:
    body = text(name)
    assert_true('workflow_dispatch:' in body, f'{name} must remain manually dispatchable')
    assert_true('workflow_run:' not in body, f'{name} must not subscribe to workflow_run')

for name in ('deploy.yml', 'platform-staging.yml'):
    body = text(name)
    assert_true('gravitas-production' in body or 'gravitas-workspace-staging' in body,
                f'{name} lost its shared infrastructure lock')

print('CI/CD architecture invariants passed')
