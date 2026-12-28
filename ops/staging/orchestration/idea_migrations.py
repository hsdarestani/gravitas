"""One-time forward-only bridge for the pinned 890 candidate, as the staging user."""
import sys

import django
from django.db import connection, transaction
from django.db.migrations.executor import MigrationExecutor

ALLOWED = {'0116_pulsar_production_budget', '0153_studio_note_source', '0154_idea_bank_bidirectional_sync'}


def run(mode):
    django.setup()
    from django.conf import settings
    db = connection.settings_dict
    if (not settings.GRAVIQUEST_STAGING or settings.MIGRATION_MODULES.get('core') != 'core.staging_migrations'
            or (db['NAME'], db['USER'], db['HOST'], str(db['PORT'])) !=
            ('gravitas_workspace_staging', 'gravitas_workspace_staging', '127.0.0.1', '15432')):
        raise SystemExit('Unexpected migration target')
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL lock_timeout = '4s'")
            cursor.execute("SET LOCAL statement_timeout = '60s'")
        executor = MigrationExecutor(connection)
        executor.loader.check_consistent_history(connection)
        targets = executor.loader.graph.leaf_nodes()
        plan = executor.migration_plan(targets)
        print('Staging migration plan', [(m.app_label, m.name, reverse) for m, reverse in plan], flush=True)
        if any(reverse or m.app_label != 'core' or m.name not in ALLOWED or not m.atomic for m, reverse in plan):
            raise SystemExit('Unexpected migration, no schema writes permitted')
        if mode == 'apply':
            executor.migrate(targets, plan=plan)
            from core.models import StudioMaterial, StudioIdeaSyncState
            if StudioMaterial.objects.exclude(pk__in=StudioIdeaSyncState.objects.values('material_id')).exists():
                raise SystemExit('Incomplete baseline, rolling back')
            print('Staging Idea Bank baseline verified')


if __name__ == '__main__':
    run(sys.argv[1])
