"""Select staging fixtures using the persisted identities written by the QA producers."""
import importlib.util
import json
import re
import sys
import uuid
from collections import defaultdict
from pathlib import Path

INSTALLED = Path('/usr/local/lib/gravitas-staging')
ORIGIN = 'https://staging.graviquest.com'
RUN_KEY = r'[1-9][0-9]{0,19}-[1-9][0-9]{0,3}-[0-9a-f]{7}'
MODERN = re.compile(rf'QA-Workspace-(api|browser|note)-({RUN_KEY})-([1-9][0-9]?)')
LEGACY_TASK = re.compile(rf'QA452-API-({RUN_KEY}|[1-9][0-9]{{0,19}})-([1-9]|10)')
LEGACY_NOTE = re.compile(rf'QA483-Notes-({RUN_KEY}|[1-9][0-9]{{0,19}})-([1-9]|1[0-9]|20)')


def identity(value):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f'{ORIGIN}/{value}'))


def fixture_key(label, kind):
    match = MODERN.fullmatch(label)
    if match and match[1] == kind and int(match[3]) <= {'api': 10, 'browser': 12, 'note': 20}[kind]:
        return identity(f'workspace-qa/{label}')
    legacy = {'api': LEGACY_TASK, 'note': LEGACY_NOTE}.get(kind)
    match = legacy and legacy.fullmatch(label)
    if match:
        family = 'qa452' if kind == 'api' else 'qa483'
        return identity(f'{family}/{match[1]}/{int(match[2]) - 1}')
    return None


def main():
    (revision,) = sys.argv[1:]
    records = []
    guard = INSTALLED / 'check_target.py'
    exec(compile(guard.read_bytes(), str(guard), 'exec'), {})
    spec = importlib.util.spec_from_file_location('cleanup_apply', INSTALLED / 'workspace-cleanup-apply.py')
    apply = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(apply)

    from django.apps import apps
    from django.db import connection, transaction
    from django.db.models import Q
    from django.db.models.deletion import ProtectedError, RestrictedError

    def model(name):
        return apps.get_model('core', name)

    task_model = model('OperatingTask')
    note_model = model('KnowledgeResource')
    groups = defaultdict(dict)
    ambiguous = defaultdict(list)

    def fixture_project(row):
        project = row.project
        if not project or project.pk == 21 or project.owner_id != row.owner_id:
            return False
        studio = getattr(project, 'studio_project', None)
        area = studio.process if studio else None
        return (project.title == f'QA #452 · Managed performance ({row.owner_id})'
                and area and area.name == f'QA #452 · Managed staging ({row.owner_id})'
                and area.owner_id == row.owner_id)

    def add(group, row, evidence):
        groups[group][(type(row), row.pk)] = (row, evidence)

    def mark(row):
        ambiguous[row._meta.label_lower].append(row.pk)

    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        tasks = task_model._base_manager.filter(
            Q(pk__range=(135, 178)) | Q(title__startswith='QA452-') | Q(title__startswith='QA-Workspace-')
        ).select_related('project')
        for row in tasks:
            key = fixture_key(row.title, 'api') or fixture_key(row.title, 'browser')
            source = row.source_metadata
            browser = row.title.startswith('QA-Workspace-browser-')
            suffix = row.title.rsplit('-', 1)[-1]
            done = ('Synthetic staging evidence is persisted.' if browser else
                    ('Fixture persists', 'Native copy exists')[(int(suffix) - 1) % 2] if key else '')
            items = list(row.checklist_items.all())
            if (not key or not fixture_project(row) or source.get('studio_create_key') != key
                    or source.get('studio_create_actor') != row.owner_id
                    or row.description not in ('', 'Persisted synthetic edit')
                    or row.definition_of_done != done or row.status not in ('draft', 'ready', 'archived')
                    or any((row.parent_id, row.dependency_id, row.meeting_id, row.milestone_id,
                            row.initiative_id, row.work_package_id, row.cycle_id, row.workflow_state))
                    or any(item.title not in ('Verify fixture', 'Review log') or item.is_completed
                           or item.created_by_id != row.owner_id for item in items)):
                mark(row)
                continue
            group = ('task', row.pk)
            add(group, row, 'QA #452: exact staging create UUID, actor, fixture project, and generated content')
            for item in items:
                add(group, item, 'QA #452: untouched generated checklist entry of confirmed fixture')

        notes = note_model._base_manager.filter(
            Q(pk__range=(12, 51)) | Q(body__startswith='QA483-Notes-') | Q(body__startswith='QA-Workspace-note-')
        ).select_related('project')
        for row in notes:
            key = fixture_key(row.body, 'note')
            meta = row.metadata
            if (not key or not fixture_project(row) or row.kind != 'note' or meta.get('studio_note') is not True
                    or meta.get('studio_client_id') != key
                    or any((row.description, row.source_url, row.storage_path, row.collection_id))):
                mark(row)
                continue
            add(('notes', row.project_id), row, 'QA #483/#496: exact staging create UUID, owner, body and fixture project')

        # Report known fixture containers and meetings that need independent evidence.
        for name, filters in (
            ('ResearchProject', {'title__startswith': 'QA #452 · Managed performance ('}),
            ('OperatingProcess', {'name__startswith': 'QA #452 · Managed staging ('}),
            ('OperatingMeeting', {'title__startswith': 'QA #481 · '}),
        ):
            for row in model(name)._base_manager.filter(**filters):
                mark(row)

        # Retain task and note records referenced by surviving Studio JSON rows.
        for group, rows in groups.items():
            task_ids = {pk for (cls, pk) in rows if cls is task_model}
            note_ids = {pk for (cls, pk) in rows if cls is note_model}
            if task_ids or note_ids:
                token = Q()
                for pk in task_ids:
                    token |= Q(references__icontains=f'task:{pk}') | Q(followups__icontains=f'task:{pk}')
                details = apps.get_model('core', 'WorkspaceStudioMeetingDetails')
                fields = {field.name for field in details._meta.fields}
                if task_ids and (not {'references', 'followups'} <= fields
                                 or details._base_manager.filter(token).exists()):
                    for row, _ in rows.values():
                        mark(row)
                    continue
                if note_ids:
                    external_notes = note_model._base_manager.filter(project_id=group[1], kind='note').exclude(pk__in=note_ids)
                    identifiers = {str(pk) for pk in note_ids}
                    if any(str(meta.get('studio_parent_id')) in identifiers
                           for meta in external_notes.values_list('metadata', flat=True)):
                        for row, _ in rows.values():
                            mark(row)
                        continue
            try:
                apply.native_targets({key: value[0] for key, value in rows.items()})
                apply.collect({key: value[0] for key, value in rows.items()}, connection.alias)
            except (ValueError, ProtectedError, RestrictedError):
                for row, _ in rows.values():
                    mark(row)
                continue
            for row, evidence in rows.values():
                records.append({'model': row._meta.label_lower, 'pk': row.pk,
                                'sha256': apply.fingerprint(row), 'evidence': evidence})

    # Keep identifiers private on the staging host.
    result = {'revision': revision, 'records': records, 'ambiguous': dict(ambiguous)}
    print(json.dumps(result))


if __name__ == '__main__':
    main()
