"""Apply only the reviewed additive Workspace V2 migrations on staging."""

import sys

import django
from django.core.management import call_command
from django.db import connection, migrations
from django.db.migrations.executor import MigrationExecutor


REVIEWED = (
    '0136_workspace_studio_trash',
    '0138_studio_context_notes',
    '0139_workspace_studio_workflow_review',
    '0140_studio_my_work',
    '0141_studio_checklist_collaboration',
)
ALLOWED = (migrations.CreateModel, migrations.AddField, migrations.AddIndex, migrations.AddConstraint)


def main():
    django.setup()
    if connection.vendor != 'postgresql':
        raise SystemExit('Workspace staging requires PostgreSQL')
    with connection.cursor() as cursor:
        cursor.execute('SELECT current_database(), current_user, pg_is_in_recovery()')
        if cursor.fetchone() != ('gravitas_workspace_staging', 'gravitas_workspace_staging', False):
            raise SystemExit('Wrong Workspace staging database')
    executor = MigrationExecutor(connection)
    plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
    applied = executor.loader.applied_migrations
    planned = tuple(migration.name for migration, _ in plan)
    missing = tuple(name for name in REVIEWED if ('core', name) not in applied)
    if planned != missing or any(
        migration.app_label != 'core' or backwards or any(not isinstance(op, ALLOWED) for op in migration.operations)
        for migration, backwards in plan
    ):
        raise SystemExit('Unexpected or non-additive staging migration plan')
    print('staging_reviewed_migration_plan=' + (','.join(planned) or 'already_applied'), flush=True)
    if sys.argv[1:] == ['apply']:
        call_command('migrate', interactive=False, verbosity=1)
    elif sys.argv[1:] != ['plan']:
        raise SystemExit('Expected plan or apply')


if __name__ == '__main__':
    main()
