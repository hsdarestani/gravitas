"""Apply a root-reviewed staging manifest under the maintenance dispatcher."""

from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import re
import sys


# Audit streams and canonical revision history are deliberately ineligible.
CORE_TARGETS = {
    'accessgrant', 'accessrequest', 'canonicalfile', 'canonicalstudioexport',
    'collection', 'communityprofile', 'knowledgelink', 'knowledgeresource', 'operatingmeeting', 'operatingmilestone',
    'operatingprocess', 'operatingtask', 'operatingtaskchecklistitem', 'operatingtaskcomment', 'operatingtaskexternallink',
    'operatingtaskpredecessor', 'projectapplication', 'projectmembership', 'researchproject',
    'workspacemembership', 'objectpolicy', 'pulsarfeedback', 'layeraccessmembership',
    'workspacestudiocalendarnote', 'workspacestudiocanvas', 'workspacestudiocheckin',
    'workspacestudioidea', 'workspacestudiomeetingdetails', 'workspacestudiomeetingseries',
    'workspacestudionotebook', 'workspacestudionotebookimage', 'workspacestudiopreferences',
    'workspacestudioproject', 'workspacestudioresultlink', 'workspacestudiotemplate', 'workspacestudiotemplaterevision',
}
PROTECTED = {'core.activityevent', 'core.projectauditevent', 'core.canonicalfilerevision', 'admin.logentry'}


def eligible(label):
    return label == 'auth.user' or (label.startswith('core.') and label.removeprefix('core.') in CORE_TARGETS)


def manifest(revision):
    raw = sys.stdin.buffer.read(2_000_001)
    if len(raw) > 2_000_000:
        raise ValueError('Manifest exceeds the maintenance size limit')
    data = json.loads(raw)
    if data['revision'] != revision or not 1 <= len(data['records']) <= 5_000:
        raise ValueError('Invalid staging manifest revision or size')
    seen = set()
    for row in data['records']:
        key = (row['model'], row['pk'])
        if not eligible(key[0]) or key in seen or not isinstance(key[1], (str, int)):
            raise ValueError('Ineligible or duplicate manifest record')
        seen.add(key)
    return data['records']


def fingerprint(obj):
    from django.core.serializers import serialize

    return sha256(serialize('json', [obj]).encode()).hexdigest()


def load_rows(entries, mode, apps):
    rows = {}
    for entry in entries:
        model = apps.get_model(entry['model'])
        query = model._base_manager
        if mode != 'inspect':
            query = query.select_for_update()
        obj = query.get(pk=entry['pk'])
        if model._meta.label_lower == 'core.canonicalstudioexport' and obj.object_type != 'KnowledgeResource':
            raise ValueError('Audit export jobs must be preserved')
        canonical_key = (type(obj), obj.pk)
        if canonical_key in rows:
            raise ValueError('Duplicate record after primary-key normalization')
        digest = fingerprint(obj)
        if mode != 'inspect' and (not entry['evidence'].strip() or digest != entry['sha256']):
            raise ValueError(f'Provenance missing or record changed: {model._meta.label_lower} {obj.pk}')
        rows[canonical_key] = obj
        entry['sha256'] = digest
    return rows


def collect(rows, using):
    from django.db.models import QuerySet
    from django.db.models.deletion import Collector

    class ReviewedCollector(Collector):
        def can_fast_delete(self, *args, **kwargs):
            return False

    collector = ReviewedCollector(using=using)
    grouped = defaultdict(list)
    for model, pk in rows:
        if model._meta.label_lower != 'core.canonicalfile':
            grouped[model].append(rows[model, pk])
    for objects in grouped.values():
        collector.collect(objects, fail_on_restricted=False)
    deletions = {(model, obj.pk) for model, objects in collector.data.items() for obj in objects}
    for model, pk in deletions:
        if model._meta.label_lower in PROTECTED or ((model, pk) not in rows and not model._meta.auto_created):
            raise ValueError(f'Unreviewed cascade or protected history: {model._meta.label_lower} {pk}')
    for (field, _value), groups in collector.field_updates.items():
        for group in groups:
            keys = group.values_list('pk', flat=True) if isinstance(group, QuerySet) else [obj.pk for obj in group]
            if any((field.model, pk) not in deletions for pk in keys):
                raise ValueError(f'Would update surviving rows: {field.model._meta.label_lower}.{field.name}')
    return collector


def native_targets(rows):
    from core import cloud
    from core.canonical_models import CanonicalFile
    from core.canonical_projects import active, dav_read, project_for, relative_path, SPECS

    targets = []
    for (model, pk), obj in rows.items():
        name = model.__name__
        if getattr(obj, 'storage_path', '') or getattr(obj, 'file', None):
            raise ValueError(f'Unmanaged attachment storage needs operator review: {name} {pk}')
        if name == 'ResearchProject' and (active(obj) or getattr(obj, 'nextcloud_path', '')):
            raise ValueError('Project root needs dedicated review of its files and preserved audit history')
        orphan = name == 'CanonicalFile'
        if orphan:
            from django.apps import apps
            if obj.object_type not in SPECS or obj.object_type == 'ProjectAuditEvent' or not obj.object_id:
                raise ValueError('Only a known canonical content orphan is eligible')
            if apps.get_model('core', obj.object_type)._base_manager.filter(pk=obj.object_id).exists():
                raise ValueError('Orphan manifest points to an existing application record')
            project, file = obj.project, obj
            relative = file.path
            expected_folder = f'{file.object_type}-{file.object_id}'
            if PurePosixPath(relative).parent.name != expected_folder:
                raise ValueError('Canonical orphan path does not match its stored object identity')
        elif name in SPECS and (project := project_for(obj)) and active(project):
            relative = relative_path(obj)
            file = CanonicalFile.objects.filter(project=project, object_type=name, object_id=pk).first()
            if file and file.path != relative:
                raise ValueError('The canonical mapping changed')
        else:
            continue
        if (not relative.startswith('02_Working/Research/') or '..' in PurePosixPath(relative).parts
                or PurePosixPath(relative).name not in ('content.json', 'content.md')):
            raise ValueError('Unexpected canonical content path')
        path = cloud.project_mountpoint(project) + '/' + relative
        remote = dav_read(path)
        if remote and (not file or file.deleted or not file.etag or file.etag != remote['etag']
                       or (file.file_id and file.file_id != remote['file_id'])):
            raise ValueError('Untracked or changed Nextcloud content needs separate evidence')
        if not remote and file and not file.deleted and not orphan:
            raise ValueError('Canonical mapping points to a missing file')
        targets.append((path, remote, file if orphan else None))
    return targets


def main(mode, revision):
    if mode not in ('inspect', 'validate', 'apply') or not re.fullmatch(r'[0-9a-f]{40}', revision):
        raise ValueError('Invalid cleanup operation')
    guard = Path('/usr/local/lib/gravitas-staging/check_target.py')
    exec(compile(guard.read_bytes(), str(guard), 'exec'), {})

    from django.apps import apps
    from django.db import connection, transaction
    from core.canonical_journal import canonical_operation, guarded_delete
    from core.canonical_projects import dav_read

    entries = manifest(revision)
    if mode == 'inspect':
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
            load_rows(entries, mode, apps)
            from core.layer_models import ActivityEvent
            from core.platform_models import ProjectAuditEvent

            for entry in entries:
                model = apps.get_model(entry['model'])
                matches = {'object_id': str(entry['pk']), 'object_type__iexact': model.__name__}
                entry['project_audit_ids'] = list(ProjectAuditEvent.objects.filter(**matches).values_list('pk', flat=True))
                if model.__name__ == 'OperatingTask':
                    matches['object_type__iexact'] = 'operating_task'
                activity = ActivityEvent.objects.filter(**matches)
                if model._meta.label_lower == 'auth.user':
                    activity = ActivityEvent.objects.filter(subject_user_id=entry['pk'])
                entry['activity_ids'] = list(activity.values_list('pk', flat=True))
        print(json.dumps({'revision': revision, 'records': entries}, indent=2))
        return

    with canonical_operation():
        rows = load_rows(entries, mode, apps)
        collector = collect(rows, connection.alias)
        targets = native_targets(rows)
        if mode == 'apply':
            for path, remote, orphan in targets:
                if orphan:
                    if remote and not guarded_delete(orphan.project, path, remote['etag']):
                        raise ValueError('Nextcloud orphan changed during maintenance')
                    orphan.deleted = True
                    orphan.save(update_fields=['deleted', 'updated_at'])
            total, counts = collector.delete()
            with connection.cursor() as cursor:
                cursor.execute('SET CONSTRAINTS ALL IMMEDIATE')
    if mode == 'apply':
        if any(model._base_manager.filter(pk=pk).exists() for model, pk in rows if model.__name__ != 'CanonicalFile'):
            raise ValueError('A reviewed record survived deletion')
        if any(dav_read(path) is not None for path, _, _ in targets):
            raise ValueError('Canonical content still exists after cleanup')
        print(json.dumps({'deleted': total, 'models': counts, 'verified_native_paths': len(targets)}))
    else:
        print(json.dumps({'reviewed_rows': len(rows), 'verified_native_paths': len(targets)}))


if __name__ == '__main__':
    main(*sys.argv[1:])
