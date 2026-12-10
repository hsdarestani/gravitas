"""Build and verify a staging manifest from fixture producer provenance."""
from collections import Counter
import importlib.util
import json
from pathlib import Path
import re
import sys

INSTALLED = Path('/usr/local/lib/gravitas-staging')
CANDIDATE = re.compile(r'^(?:qa(?=$|[ #_\d-])|(?:synthetic|fixture|test|demo)(?=$|[ @_\d-]))', re.I)
BROWSER = re.compile(r'QA452-Browser-[1-9]\d{0,19}-[1-9]\d{0,3}(?:-[0-9a-f]{7})?-([1-9]|1[0-2])')
DEFAULT_AREAS = {
    'Media & Content', 'Scientific Research', 'Commercial Scientific Projects',
    'Technology & Infrastructure', 'Operations / Management', 'Gravitas Core',
}


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    mode, revision = sys.argv[1:]
    guard = INSTALLED / 'check_target.py'
    exec(compile(guard.read_bytes(), str(guard), 'exec'), {})
    from django.apps import apps
    from django.db import connection, transaction
    from django.db.models import Q
    from django.db.models.deletion import ProtectedError, RestrictedError

    from core import cloud
    from core.canonical_projects import active, dav_read

    def model(name):
        return apps.get_model('core', name)

    cleanup = load_module('cleanup_apply', INSTALLED / 'workspace-cleanup-apply.py')
    old = prior_manifest
    assert old['revision'] == revision and len(old['records']) == 116
    notes = model('KnowledgeResource')
    tasks = model('OperatingTask')
    exports = model('CanonicalStudioExport')
    outbox = model('CanonicalTaskSyncOutbox')
    studio_project = model('WorkspaceStudioProject')
    prior_notes = [row['pk'] for row in old['records'] if row['model'] == 'core.knowledgeresource']
    prior_tasks = [row['pk'] for row in old['records'] if row['model'] == 'core.operatingtask']
    assert len(set(prior_notes)) == len(set(prior_tasks)) == 40
    stale = exports.objects.filter(object_type='KnowledgeResource', object_id__in=prior_notes)

    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        cursor.execute("SET LOCAL statement_timeout = '15s'")
        assert not notes._base_manager.filter(pk__in=prior_notes).exists()
        assert not tasks._base_manager.filter(pk__in=prior_tasks).exists()
        if mode == 'verify':
            note_ids = prior_notes + [e['pk'] for e in applied_manifest['records'] if e['model'] == notes._meta.label_lower]
            task_ids = prior_tasks + [e['pk'] for e in applied_manifest['records'] if e['model'] == tasks._meta.label_lower]
            for entry in applied_manifest['records']:
                assert not apps.get_model(entry['model'])._base_manager.filter(pk=entry['pk']).exists()
            pending_notes = exports.objects.filter(object_type='KnowledgeResource', object_id__in=note_ids).count()
            pending_tasks = outbox.objects.filter(task_id__in=task_ids).count()
            print(json.dumps({'pending_deleted_note_exports': pending_notes, 'pending_deleted_task_sync_jobs': pending_tasks}))
            assert pending_notes == pending_tasks == 0
            return

        assert mode == 'select'
        assert stale.count() <= 20, 'The previous note backlog changed unexpectedly'
        records = {}
        exclusions = {}

        def add(group, evidence):
            rows = {(type(row), row.pk): row for row in group}
            try:
                cleanup.collect(rows, connection.alias)
                cleanup.native_targets(rows)
            except (ValueError, ProtectedError, RestrictedError):
                for row in group:
                    exclusions[row._meta.label_lower, row.pk] = 'linked_data_or_native_content'
                return
            for key, row in rows.items():
                records[key] = {'model': row._meta.label_lower, 'pk': row.pk,
                                'sha256': cleanup.fingerprint(row), 'evidence': evidence}

        def flag(row, reason):
            exclusions.setdefault((row._meta.label_lower, row.pk), reason)

        # Select orphan note exports first using the checkpointed note identities.
        # A note deleted before native export may have no canonical file row.
        files = model('CanonicalFile')
        for job in stale.order_by('pk'):
            project = job.project
            area = getattr(getattr(project, 'studio_project', None), 'process', None)
            owner = project.owner_id
            path = f'02_Working/Research/notes/KnowledgeResource-{job.object_id}/content.md'
            mapping = files.objects.filter(project=project, object_type='KnowledgeResource',
                                           object_id=job.object_id)
            if (not owner or project.title != f'QA #452 · Managed performance ({owner})'
                    or not area or area.owner_id != owner or area.name != f'QA #452 · Managed staging ({owner})'
                    or mapping.exclude(path=path, deleted=True).exists()
                    or (active(project) and dav_read(cloud.project_mountpoint(project) + '/' + path) is not None)):
                flag(job, 'native_note_deletion_could_not_be_confirmed')
                continue
            add([job], 'Obsolete note export matches the checkpointed deleted note and its QA project')

        entries = studio_project.objects.filter(project__title__startswith='QA', process__isnull=False).select_related(
            'project', 'process')
        fixture_projects = {}
        for studio in entries:
            project, area = studio.project, studio.process
            owner = project.owner_id
            if (owner and project.title == f'QA #452 · Managed performance ({owner})'
                    and project.description == 'Synthetic staging acceptance for Task #452.'
                    and area.name == f'QA #452 · Managed staging ({owner})' and area.owner_id == owner):
                fixture_projects[project.pk] = studio
                flag(project, 'confirmed_fixture_project_requires_audit_preserving_removal')
                flag(area, 'confirmed_fixture_area_linked_to_retained_project')
            if (project.pk == 26 and re.fullmatch(r'QA #452 · f82c2bb performance(?: [^\n]+)?', project.title)):
                fixture_projects[project.pk] = studio
                flag(project, 'legacy_benchmark_project_requires_dependency_review')
            if (project.title == 'QA 473 · Synthetic Notes benchmark'
                    and area.name == 'QA 471 · Candidate save 20' and area.owner_id is None):
                flag(project, 'confirmed_fixture_project_requires_dependency_review')
                flag(area, 'confirmed_fixture_area_linked_to_retained_project')

        for row in tasks._base_manager.filter(Q(title__startswith='QA') | Q(project_id__in=fixture_projects)):
            match = BROWSER.fullmatch(row.title)
            if not match or row.project_id not in fixture_projects:
                flag(row, 'task_provenance_unconfirmed')
                continue
            studio = fixture_projects[row.project_id]
            slot = int(match[1]) - 1
            items = list(row.checklist_items.all())
            legacy = row.project_id == 26 and studio.project.title.startswith('QA #452 · f82c2bb performance')
            if ((not legacy and row.owner_id != studio.project.owner_id) or row.workspace_id != studio.process.workspace_id
                    or row.description or row.definition_of_done != 'Synthetic staging evidence is persisted.'
                    or row.studio_duration_days != slot % 4 + 1
                    or row.status not in ('draft', 'ready', 'archived')
                    or any((row.source_key, row.parent_id, row.dependency_id, row.meeting_id, row.milestone_id,
                            row.initiative_id, row.work_package_id, row.cycle_id, row.workflow_state,
                            row.workflow_position is not None, row.blocked_reason, row.started_at, row.completed_at))
                    or [item.title for item in items] != (['Verify persistence'] if slot % 2 else [])
                    or any(item.is_completed or (not legacy and item.created_by_id != row.owner_id) for item in items)):
                flag(row, 'browser_fixture_differs_from_producer')
                continue
            tag = f'task:{row.pk}'
            details = model('WorkspaceStudioMeetingDetails')
            if details._base_manager.filter(Q(references__icontains=tag) | Q(followups__icontains=tag)).exists():
                flag(row, 'referenced_by_meeting')
                continue
            for job in outbox.objects.filter(task_id=row.pk):
                flag(job, 'fixture_task_has_pending_sync')
            if not outbox.objects.filter(task_id=row.pk).exists():
                add([row, *items], 'Legacy browser producer title, isolated project, duration, criterion and checklist')

        # Include archived/private rows and models outside the previous candidate manifest.
        for table in apps.get_models():
            if table._meta.app_label not in ('auth', 'core') or table._meta.label_lower in cleanup.PROTECTED:
                continue
            labels = {field.name for field in table._meta.concrete_fields
                      if field.get_internal_type() in ('CharField', 'TextField', 'EmailField')}
            fields = sorted(labels & {'name', 'title', 'username', 'email', 'label', 'slug', 'key'})
            if table is notes:
                fields.append('body')
            if not fields:
                continue
            predicate = Q()
            for field in fields:
                predicate |= Q(**{f'{field}__iregex': CANDIDATE.pattern})
            for row in table._base_manager.filter(predicate).iterator(chunk_size=500):
                if (table, row.pk) not in records:
                    flag(row, 'fixture_marker_requires_provenance')
        for label, pks in old['ambiguous'].items():
            for row in apps.get_model(label)._base_manager.filter(pk__in=pks):
                if (type(row), row.pk) not in records:
                    flag(row, 'prior_candidate_requires_provenance')
        default_areas = model('OperatingProcess')._base_manager.filter(owner__isnull=True, name__in=DEFAULT_AREAS)
        for row in default_areas:
            flag(row, 'legacy_default_area')
        for table, pk in records:
            exclusions.pop((table._meta.label_lower, pk), None)
        assert not stale.exclude(pk__in=[pk for table, pk in records if table is exports]).exists(), (
            'An obsolete note export lacks the expected native deletion evidence')
        if records:
            cleanup.collect({(table, pk): table._base_manager.get(pk=pk) for table, pk in records}, connection.alias)
        report = Counter(f'{label}:{reason}' for (label, _), reason in exclusions.items())
        print(json.dumps({'revision': revision, 'records': list(records.values()),
                          'remaining': dict(report),
                          'private_findings': [{'model': label, 'pk': pk, 'reason': reason}
                                               for (label, pk), reason in exclusions.items()]}))


if __name__ == '__main__':
    main()
