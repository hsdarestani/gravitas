"""Capture comparable table and archive counts using the staging service environment."""

import json
from pathlib import Path


def inventory(connection, apps):
    tables = {model._meta.db_table: model._meta.label for model in apps.get_models(include_auto_created=True)}
    quote = connection.ops.quote_name
    result = {}
    with connection.cursor() as cursor:
        cursor.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        cursor.execute('SET LOCAL statement_timeout = 15000')
        for table in sorted(connection.introspection.table_names(cursor)):
            columns = {field.name for field in connection.introspection.get_table_description(cursor, table)}
            archived = []
            if 'archived' in columns:
                archived.append('archived::text IN (\'true\', \'t\', \'1\')')
            if 'archived_at' in columns:
                archived.append('archived_at IS NOT NULL')
            if 'status' in columns:
                archived.append("lower(status::text) = 'archived'")
            if 'is_archived' in columns:
                archived.append('is_archived::text IN (\'true\', \'t\', \'1\')')
            select = 'count(*)'
            if archived:
                select += ' AS total, count(*) FILTER (WHERE ' + ' OR '.join(archived) + ')'
            cursor.execute(f'SELECT {select} FROM {quote(table)}')
            counts = cursor.fetchone()
            entry = {'model': tables.get(table), 'total': counts[0]}
            if archived:
                entry['archived'] = counts[1]
            result[table] = entry
    return result


def main():
    guard = Path('/usr/local/lib/gravitas-staging/check_target.py')
    exec(compile(guard.read_bytes(), str(guard), 'exec'), {})

    from django.apps import apps
    from django.db import connection, transaction

    with transaction.atomic():
        counts = inventory(connection, apps)
    print(json.dumps({'database': 'gravitas_workspace_staging', 'tables': counts}, indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
