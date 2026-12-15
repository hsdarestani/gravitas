"""Build and verify a staging manifest from fixture producer provenance."""
from collections import Counter
import importlib.util
import json
from pathlib import Path
import re
import sys
import uuid

INSTALLED = Path('/usr/local/lib/gravitas-staging')
FAMILY = re.compile(
    r'^(?:Staging (?:QA|historical snapshot|nested project)|QA staging acceptance|QA\s*#?\s*(?:452|471))'
    r'(?=$|[ .·:_–—-])', re.I,
)
PRODUCER_EVIDENCE = re.compile(r'\b(?:synthetic|fixture|benchmark|test only|test-only)\b', re.I)
LEGACY_API = re.compile(r'QA452-API-([1-9]\d{0,19}(?:-[1-9]\d{0,3}(?:-[0-9a-f]{7})?)?)-([1-9]|10)')
NUMBERED_TASK = re.compile(r'QA452-0?[1-9]\d? · Confirmed task')
NOTE_LABEL = re.compile(
    r'(QA483-Notes|QA-Workspace-note)-([1-9]\d{0,19}(?:-[1-9]\d{0,3}-[0-9a-f]{7})?)-([1-9]|1\d|20)'
)
FIXTURE_MEETING = re.compile(r'QA #481 · Synthetic meeting · Actions [1-9]\d{0,19}/[1-9]\d{0,3}')
RESERVED_TEST_EMAIL = re.compile(
    r'^(?:qa[-_.](?:staging|452|471)|staging[-_.]qa)[-_.+a-z0-9]*@(?:example\.(?:com|net|org)|example\.test)$',
    re.I,
)
CANDIDATE = re.compile(r'^(?:qa(?=$|[ #_\d-])|(?:synthetic|fixture|test|demo)(?=$|[ @_\d-]))', re.I)
BROWSER = re.compile(r'QA452-Browser-[1-9]\d{0,19}-[1-9]\d{0,3}(?:-[0-9a-f]{7})?-([1-9]|1[0-2])')
# Producer evidence: ops/workspace-staging/{acceptance,storage-and-scheduling,canonical-files,project-files}.sh
# and {team-folder-qa,team-folder-final-qa}.cjs on ops/staging-parity-host-evidence.
HISTORICAL_OWNER = 'workspace-staging-qa-owner@example.test'
RETENTION_PRINCIPAL = 'staging-audit-retention@example.test'
FINAL_QA_PROJECT = 'Staging QA d9e9da65'
FINAL_QA_AREA = re.compile(r'QA staging acceptance [a-f0-9]{12}')

FIXTURE_ACCOUNTS = {
    HISTORICAL_OWNER, 'workspace-staging-qa-member@example.test', 'workspace-staging-qa-research@example.test',
}
HISTORICAL_PROJECT = re.compile(
    r'Staging (?:historical snapshot|nested project|QA(?: Team Folder| promoted idea)?) [a-f0-9]{8}'
)
HISTORICAL_AREA = re.compile(r'Staging QA area [a-f0-9]{8}')
HISTORICAL_TASKS = {
    'Staging canonical task', 'Staging canonical task edited from V1',
    'Staging canonical task edited from V2', 'Second template revision', 'Nested handoff task',
}
DEFAULT_AREAS = {
    'Media & Content', 'Scientific Research', 'Commercial Scientific Projects',
    'Technology & Infrastructure', 'Operations / Management', 'Gravitas Core',
}


def manifest_primary_key(value):
    """Match the installed cleanup operator's string-or-integer manifest contract."""
    return value if isinstance(value, (str, int)) else str(value)


def serialize_manifest(revision, records, exclusions, area_plan=(), retirement_plan=()):
    remaining = Counter(f'{label}:{reason}' for (label, _), reason in exclusions.items())
    return json.dumps({
        'revision': revision,
        'records': [{**entry, 'pk': manifest_primary_key(entry['pk'])} for entry in records],
        'remaining': dict(remaining),
        'area_plan': list(area_plan),
        'retirement_plan': list(retirement_plan),
        'private_findings': [{'model': label, 'pk': manifest_primary_key(pk), 'reason': reason}
                             for (label, pk), reason in exclusions.items()],
    })


def report_failure(phase, log_path):
    """Emit reviewed error categories and source locations, never diagnostic text."""
    allowed_phases = {'previous_selection', 'select', 'verify', 'apply'}
    if phase not in allowed_phases:
        raise ValueError('unknown diagnostic phase')
    with Path(log_path).open('rb') as stream:
        stream.seek(max(0, stream.seek(0, 2) - 131072))
        log = stream.read().decode(errors='replace')
    categories = (
        ('obsolete_note_evidence_guard', ('An obsolete note export lacks the expected native deletion evidence',)),
        ('invalid_database_regular_expression', ('InvalidRegularExpression', 'invalid regular expression')),
        ('database_statement_timeout', ('statement timeout', 'QueryCanceled')),
        ('native_nextcloud_read_error', ('CloudError', 'ReadTimeout', 'ConnectTimeout', 'canonical_file_identity_missing')),
        ('protected_or_unreviewed_dependency', ('ProtectedError', 'RestrictedError', 'Unreviewed cascade', 'Would update surviving rows')),
        ('deleted_fixture_reappeared', ('A previously deleted fixture exists again',)),
        ('obsolete_queue_entries_remain', ('Obsolete queue entries remain after cleanup',)),
        ('target_acceptance_fixture_remains', ('A target acceptance fixture remains',)),
        ('selection_schema_error', ('FieldError', 'UndefinedTable', 'UndefinedColumn', 'LookupError')),
        ('manifest_value_not_json_serializable', ('is not JSON serializable',)),
        ('selection_data_shape_error', ('AttributeError', 'TypeError', 'KeyError')),
        ('selector_precondition_failed', ('AssertionError',)),
        ('service_failure', ('Failed to start', 'Failed with result', 'Result: exit-code', 'exit status')),
    )
    cause = next((name for name, tokens in categories if any(token in log for token in tokens)), 'unclassified')
    names = ('AssertionError', 'AttributeError', 'CloudError', 'DataError', 'FieldError', 'IntegrityError',
             'InvalidRegularExpression', 'KeyError', 'LookupError', 'OperationalError', 'ProgrammingError',
             'ProtectedError', 'QueryCanceled', 'RestrictedError', 'RuntimeError', 'TypeError', 'ValueError')
    exceptions = re.findall(r'(?m)^(?:[a-zA-Z0-9_]+\.)*(' + '|'.join(names) + r')(?=[:\r\n]|$)', log)
    locations = re.findall(r'File "<stdin>", line ([0-9]{1,5}), in (?:<module>|main|add)\b', log)
    summary = {'staging_cleanup_phase': phase, 'cause': cause, 'trace_present': 'Traceback (' in log}
    if exceptions:
        summary['exception'] = exceptions[-1]
    if locations:
        summary['source_line'] = int(locations[-1])
    rejected_type = re.search(
        r'(?m)^TypeError: Object of type (UUID|Decimal|bytes|date|datetime|time) is not JSON serializable[ \t]*\r?$',
        log,
    )
    if rejected_type and cause == 'manifest_value_not_json_serializable':
        summary['json_rejected_type'] = rejected_type[1]
    print(json.dumps(summary, sort_keys=True), flush=True)


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def historical_owner(user):
    return bool(user and not user.is_staff and not user.is_superuser
                and user.username.casefold() == HISTORICAL_OWNER and user.email.casefold() == HISTORICAL_OWNER)


def apply_planned_areas(plan, area_model, studio_model, cleanup):
    from django.db import connection, transaction
    from django.db.models.deletion import ProtectedError, RestrictedError
    from core.canonical_studio_exports import studio_audit

    deleted = []
    blockers = Counter()
    cleared = 0
    for entry in plan:
        try:
            with transaction.atomic():
                area = area_model._base_manager.select_for_update().get(pk=entry['pk'])
                studios = list(studio_model._base_manager.select_for_update()
                               .filter(process=area).select_related('project').order_by('pk'))
                if (not FINAL_QA_AREA.fullmatch(area.name) or not area.key.startswith('studio-')
                        or area.name in DEFAULT_AREAS or cleanup.fingerprint(area) != entry['sha256']):
                    raise ValueError('Work Area identity changed after selection')
                expected_studios = entry['studios']
                if not studios and entry['retirement_planned']:
                    retired = studio_model._base_manager.filter(
                        project_id=entry['linked_project_id'], project__archived=True, process__isnull=True,
                        project__workspace__owner__username=RETENTION_PRINCIPAL,
                        project__audit_events__action='staging_fixture_retired',
                    ).exists()
                    if retired:
                        expected_studios = []
                if [[studio.pk, cleanup.fingerprint(studio), cleanup.fingerprint(studio.project)]
                        for studio in studios] != expected_studios:
                    raise ValueError('Work Area project links changed after selection')
                for studio in studios:
                    # Same Studio relationship and system audit used for move_area.
                    studio.process = None
                    studio.revision += 1
                    studio.save(update_fields=('process', 'revision'))
                    studio_audit(studio.project, None, 'studio_project_move_area', studio.project)
                    if cleanup.fingerprint(studio.project) != expected_studios[0][2]:
                        raise ValueError('Linked project changed while clearing the Work Area')
                cleanup.collect({(type(area), area.pk): area}, connection.alias).delete()
                with connection.cursor() as cursor:
                    cursor.execute('SET CONSTRAINTS ALL IMMEDIATE')
        except (ValueError, ProtectedError, RestrictedError, area_model.DoesNotExist):
            blockers['work_area_dependencies_or_change'] += 1
        else:
            deleted.append(entry['pk'])
            cleared += len(studios)
    if area_model._base_manager.filter(pk__in=deleted).exists():
        raise ValueError('A selected Work Area still exists')
    print(json.dumps({'deleted_work_areas': len(deleted), 'retained_work_areas': dict(blockers),
                      'preserved_project_assignments_cleared': cleared}))


class RetirementConflict(ValueError):
    """A fixture has evidence or normal access outside the retirement boundary."""


def retire_projects(plan, apps, cleanup):
    from django.contrib.auth import get_user_model
    from django.db import transaction
    from django.db.models import Q
    from core import canonical_acl, cloud, nextcloud_bridge
    from core.canonical_journal import canonical_operation
    from core.canonical_models import CanonicalTaskSyncOutbox
    from core.canonical_projects import active, suppress
    from core.canonical_studio_exports import queue_studio_export
    from core.platform_api import _audit
    from core.platform_access import _project, can_view
    from core.workspace_studio_api import _projects_for_workspace

    def model(name):
        return apps.get_model('core', name)

    users = get_user_model()
    projects, workspace_model = model('ResearchProject'), model('Workspace')
    studios, memberships = model('WorkspaceStudioProject'), model('ProjectMembership')
    members = model('WorkspaceMembership')
    tasks, milestones = model('OperatingTask'), model('OperatingMilestone')
    verified_ids = []
    blockers = Counter()
    retired = 0
    retired_tasks = 0
    retained_legacy_folders = 0
    principal, _ = users.objects.get_or_create(
        username=RETENTION_PRINCIPAL, defaults={'email': RETENTION_PRINCIPAL, 'is_active': False, 'password': '!'},
    )
    if (principal.email != RETENTION_PRINCIPAL or principal.is_active or principal.is_staff
            or principal.is_superuser or principal.has_usable_password()
            or members.objects.filter(user=principal).exists()):
        raise RetirementConflict('Retention principal is not isolated')
    workspace, _ = workspace_model.objects.get_or_create(
        owner=principal, kind=workspace_model.Kind.PERSONAL,
        defaults={'name': 'Staging operator audit retention'},
    )
    if workspace.organization_id or workspace.memberships.exists():
        raise RetirementConflict('Retention workspace is not isolated')
    accepted = {entry['pk'] for entry in plan}
    accepted.update(projects.objects.filter(
        workspace=workspace, owner=principal, archived=True, audit_events__action='staging_fixture_retired',
    ).values_list('pk', flat=True))
    known_users = set(users.objects.filter(email__in=FIXTURE_ACCOUNTS, is_staff=False, is_superuser=False)
                      .values_list('pk', flat=True))
    for entry in plan:
        project = None
        original_groups = {}
        native_changed = False
        legacy_folder = None
        legacy_acl_before = None
        legacy_acl_target = None
        legacy_acl_attempted = False
        try:
            with canonical_operation():
                project = projects.objects.select_for_update().get(pk=entry['pk'])
                studio = studios.objects.select_for_update().get(project_id=project.pk)
                if (project.pk == 21 or not project.workspace.organization_id
                        or cleanup.fingerprint(project) != entry['sha256']):
                    raise RetirementConflict('Project identity changed after selection')
                area = studio.process
                if (area is None or area.pk != entry['area_pk'] or project.title == FINAL_QA_PROJECT
                        or not linked_project_provenance(project, studio, area, apps)['confirmed_synthetic']):
                    raise RetirementConflict('fixture_identity_changed')
                origin = project.workspace
                fixture_users = known_users | {project.owner_id}
                links = list(memberships.objects.filter(project=project).select_related('user'))
                # Historical acceptance assigned project roles to test viewers.
                # Preserve all scoping records for the audit, with no change to
                # any participant's user account, roles elsewhere, or content.
                fixture_grants = []
                for item in model('AccessGrant').objects.select_related('content_type'):
                    obj = item.content_object
                    parent = _project(obj) if obj is not None else None
                    if parent is not None and parent.pk == project.pk:
                        if item.user_id not in fixture_users and obj != project:
                            raise RetirementConflict('unreviewed_child_access_grant')
                        fixture_grants.append(item)
                fixture_shares = []
                for item in model('ShareLink').objects.filter(active=True).select_related('content_type'):
                    obj = item.content_object
                    parent = _project(obj) if obj is not None else None
                    if parent is not None and parent.pk == project.pk:
                        if item.created_by_id not in fixture_users:
                            raise RetirementConflict('unreviewed_active_share')
                        fixture_shares.append(item)
                if CanonicalTaskSyncOutbox.objects.filter(project=project).exists():
                    raise RetirementConflict('Project still has pending native task writes')

                related_tasks = tasks.objects.filter(project=project)
                task_ids = list(related_tasks.values_list('pk', flat=True))
                for task in related_tasks.exclude(owner_id__in=fixture_users):
                    creation = task.source_metadata or {}
                    if (task.title not in HISTORICAL_TASKS or task.definition_of_done != 'Evidence verified'
                            or creation.get('studio_create_actor') not in fixture_users):
                        raise RetirementConflict('unreviewed_task_owner_or_provenance')
                if (related_tasks.filter(Q(initiative__isnull=False) | Q(work_package__isnull=False)
                                                | Q(cycle__isnull=False) | Q(meeting__isnull=False)).exists()
                        or related_tasks.exclude(Q(parent__isnull=True) | Q(parent__project_id__in=accepted)).exists()
                        or related_tasks.exclude(Q(dependency__isnull=True) | Q(dependency__project_id__in=accepted)).exists()
                        or related_tasks.exclude(Q(milestone__isnull=True) | Q(milestone__project_id__in=accepted)).exists()
                        or tasks.objects.exclude(project_id__in=accepted).filter(
                            Q(parent_id__in=task_ids) | Q(dependency_id__in=task_ids)).exists()
                        or milestones.objects.filter(project=project).exclude(owner_id__in=fixture_users).exists()):
                    raise RetirementConflict('Project contains tasks or milestones tied to unreviewed work')
                predecessors = model('OperatingTaskPredecessor').objects
                if (predecessors.filter(task_id__in=task_ids).exclude(predecessor__project_id__in=accepted).exists()
                        or predecessors.filter(predecessor_id__in=task_ids).exclude(task__project_id__in=accepted).exists()):
                    raise RetirementConflict('Surviving work has a task predecessor link')
                ideas = model('WorkspaceStudioIdea').objects.filter(project=project)
                if (model('KnowledgeResource').objects.filter(project=project).exclude(owner_id__in=fixture_users).exists()
                        or model('Collection').objects.filter(project=project).exclude(created_by_id__in=fixture_users).exists()
                        or ideas.exclude(author_id__in=fixture_users).exists()):
                    raise RetirementConflict('Project contains files, collections, or ideas owned by another user')

                for canvas in model('WorkspaceStudioCanvas').objects.exclude(project_id__in=accepted).values_list('canvas', flat=True):
                    if any(str(node.get('targetProjectId')) == str(project.pk)
                           for node in (canvas or {}).get('nodes', []) if isinstance(node, dict)):
                        raise RetirementConflict('A surviving project references this project in its graph')
                old_owner_id = project.owner_id
                old_audits = set(project.audit_events.values_list('pk', flat=True))
                revisions = model('CanonicalFileRevision').objects.filter(file__project=project)
                old_revisions = set(revisions.values_list('pk', flat=True))
                native = active(project)
                mountpoint = cloud.project_mountpoint(project)
                folders = [folder for folder in cloud.list_team_folders()
                           if folder.get('mount_point') == mountpoint]
                if len(folders) > 1:
                    raise RetirementConflict('Native Team Folder identity is ambiguous')
                if native and not folders:
                    raise RetirementConflict('Canonical Team Folder is missing')
                if folders:
                    admin_name = cloud._admin_auth()[0]
                    group = cloud.project_group_id(project)
                    canonical_groups = cloud.canonical_native_groups(project)
                    writers = canonical_groups['writers']
                    service = canonical_groups['service']
                    groups = folders[0].get('groups')
                    if (not isinstance(groups, dict) or group not in groups
                            or set(groups) - {group, writers, service}):
                        raise RetirementConflict('Native Team Folder has unreviewed group attachments')
                    scoped_users = fixture_users | {member.user_id for member in links} | {grant.user_id for grant in fixture_grants}
                    known_native = set(model('NextcloudIdentity').objects.filter(user_id__in=scoped_users)
                                       .values_list('username', flat=True))
                    original_groups = {gid: cloud.group_users(gid) for gid in groups}
                    if (admin_name not in original_groups[group]
                            or any(current - ({admin_name} | known_native) for current in original_groups.values())
                            or service in original_groups and original_groups[service] != {admin_name}):
                        raise RetirementConflict('Native project has unreviewed group members')
                    if not native:
                        legacy_folder = int(folders[0]['id'])
                        legacy_acl_before = canonical_acl.read_acl(mountpoint)
                        if any(rule['id'] not in (set(groups) if rule['type'] == 'group'
                                                   else known_native | {admin_name})
                               for rule in legacy_acl_before['rules']):
                            raise RetirementConflict('Legacy Team Folder has an unreviewed direct ACL')
                        legacy_acl_target = canonical_acl.desired_rules(group, {}, 'private', set(groups) - {group})

                with transaction.atomic():
                    # Preserve every existing project/audit/revision identity.
                    # Only the project placement, active status, and access change.
                    projects.objects.filter(pk=project.pk).update(workspace=workspace, owner=principal, archived=True)
                    project.workspace, project.owner, project.archived = workspace, principal, True
                    studio.process = None
                    studio.revision += 1
                    studio.save(update_fields=('process', 'revision'))
                    for table in (tasks, milestones, model('Collection'), model('KnowledgeResource')):
                        table.objects.filter(project=project).update(workspace=workspace)
                    ideas.update(workspace=workspace, process=None)
                    memberships.objects.filter(project=project).delete()
                    model('AccessGrant').objects.filter(pk__in=[item.pk for item in fixture_grants]).delete()
                    model('ShareLink').objects.filter(pk__in=[item.pk for item in fixture_shares]).update(active=False)
                    with suppress():
                        event = _audit(project, None, 'staging_fixture_retired', project,
                                       previous_workspace_id=origin.pk, previous_owner_id=old_owner_id,
                                       previous_memberships=[{'id': link.pk, 'user_id': link.user_id, 'role': link.role}
                                                             for link in links],
                                       previous_fixture_grants=[{'id': item.pk, 'user_id': item.user_id,
                                                                 'role': item.role, 'object_id': item.object_id,
                                                                 'content_type_id': item.content_type_id}
                                                                for item in fixture_grants],
                                       deactivated_fixture_share_ids=[item.pk for item in fixture_shares])
                    queue_studio_export(event)
                    if folders:
                        native_changed = True
                        if legacy_folder is not None and legacy_acl_before['rules'] != legacy_acl_target:
                            legacy_acl_attempted = True
                            if canonical_acl.write_acl(mountpoint, legacy_acl_target, legacy_acl_before) is None:
                                legacy_acl_attempted = False
                                raise RetirementConflict('Legacy Team Folder ACL changed during retirement')
                        for gid, current in original_groups.items():
                            for username in sorted(current - {admin_name}):
                                cloud.remove_user_from_group(username, gid)
                        if native:
                            reconciled = nextcloud_bridge.ensure_project_space(project)
                            if reconciled['folder_id'] != int(folders[0]['id']) or reconciled['warnings']:
                                raise RetirementConflict('Canonical Team Folder reconciliation changed its identity')
                            if cloud.group_users(group) != {admin_name} or cloud.group_users(writers):
                                raise RetirementConflict('Native project remains exposed to a user')
                        else:
                            retained = [folder for folder in cloud.list_team_folders()
                                        if folder.get('mount_point') == mountpoint]
                            if (len(retained) != 1 or int(retained[0]['id']) != legacy_folder
                                    or retained[0].get('groups') != groups
                                    or canonical_acl.read_acl(mountpoint)['rules'] != legacy_acl_target
                                    or any(cloud.group_users(gid) != (members_before & {admin_name})
                                           for gid, members_before in original_groups.items())):
                                raise RetirementConflict('Legacy Team Folder retention could not be verified')
                    if (not old_audits <= set(project.audit_events.values_list('pk', flat=True))
                            or old_revisions != set(revisions.values_list('pk', flat=True))):
                        raise RetirementConflict('Audit or revision identity changed during retirement')

                # These are the same workspace and project permissions used by
                # active, archived, graph and My Work projections.
                core_spaces = workspace_model.objects.filter(
                    organization_id=origin.organization_id, platform_profile__purpose='core',
                )
                if any(_projects_for_workspace(space).filter(pk=project.pk).exists() for space in core_spaces):
                    raise RetirementConflict('Project is still in the live or archived Studio query')
                ui_users = users.objects.filter(gravitas_workspace_memberships__workspace__in=core_spaces,
                                                is_active=True).distinct()
                if any(can_view(user, project) for user in ui_users):
                    raise RetirementConflict('A live Core user can still view the retired project')
            verified_ids.append(project.pk)
            retired += 1
            retired_tasks += len(task_ids)
            retained_legacy_folders += legacy_folder is not None
        except Exception as error:
            if native_changed:
                if legacy_folder is None:
                    nextcloud_bridge.ensure_project_space(projects.objects.get(pk=entry['pk']))
                for gid, members_before in original_groups.items():
                    for username in sorted(members_before - cloud.group_users(gid)):
                        cloud.add_user_to_group(username, gid)
                    if cloud.group_users(gid) != members_before:
                        raise RetirementConflict('Native compensation could not be verified') from error
                if legacy_acl_attempted:
                    current_acl = canonical_acl.read_acl(mountpoint)
                    if current_acl['rules'] != legacy_acl_before['rules']:
                        if (current_acl['rules'] != legacy_acl_target
                                or canonical_acl.write_acl(mountpoint, legacy_acl_before['rules'], current_acl) is None):
                            raise RetirementConflict('Legacy Team Folder ACL compensation could not be verified') from error
            if isinstance(error, RetirementConflict):
                blockers[str(error)] += 1
            elif isinstance(error, cloud.CloudError):
                blockers['native_project_access_could_not_be_verified'] += 1
            else:
                raise
    if projects.objects.filter(pk__in=verified_ids, archived=True, workspace=workspace).count() != retired:
        raise RetirementConflict('Retired project placement did not persist')
    print(json.dumps({'retired_projects': retired, 'retired_fixture_tasks': retired_tasks, 'retained_projects': dict(blockers),
                      'legacy_team_folders_preserved': retained_legacy_folders,
                      'retired_projects_absent_from_studio_and_archived_lists': retired}))


def linked_project_provenance(project, studio, area, apps):
    """Use only the original creation event and corroborating fixture data."""
    event = (project.audit_events.filter(action__in=('studio_project_created', 'project_created'),
                                        object_type='ResearchProject', object_id=str(project.pk))
             .select_related('actor').order_by('created_at', 'pk').first())
    actor = event.actor if event else None
    fixture_actor = bool(actor and not actor.is_staff and not actor.is_superuser
                         and actor.username.casefold() == actor.email.casefold()
                         and actor.email.casefold() in FIXTURE_ACCOUNTS)
    historical = historical_owner(project.owner) and bool(HISTORICAL_PROJECT.fullmatch(project.title))
    run_key = area.name.rsplit(' ', 1)[-1]
    same_acceptance = (
        run_key in project.title and bool(FAMILY.match(project.title))
        and bool(PRODUCER_EVIDENCE.search(project.description))
        and bool(fixture_actor or actor and actor.pk == area.owner_id == project.owner_id)
    )
    fixture_tasks = list(apps.get_model('core', 'OperatingTask').objects.filter(project=project)
                         .values('title', 'definition_of_done', 'owner_id'))
    fixture_user_ids = {project.owner_id}
    if fixture_actor:
        fixture_user_ids.add(actor.pk)
    ambiguous_tasks = sum(row['owner_id'] not in fixture_user_ids or not (
        (row['title'] in HISTORICAL_TASKS and row['definition_of_done'] == 'Evidence verified')
        or (run_key in row['title'] and bool(FAMILY.match(row['title'])))
    ) for row in fixture_tasks)
    content_count = apps.get_model('core', 'KnowledgeResource').objects.filter(project=project).count()
    milestone_count = apps.get_model('core', 'OperatingMilestone').objects.filter(project=project).count()
    studio_data = any((studio.kpis, studio.report, studio.completions, studio.notebook, studio.updates))
    confirmed_synthetic = bool(
        project.pk != 21 and project.title != FINAL_QA_PROJECT and event and (historical or same_acceptance)
        and not (ambiguous_tasks or content_count or milestone_count or studio_data)
    )
    return {
        'project_id': project.pk, 'project_title': project.title, 'project_created_at': project.created_at.isoformat(),
        'creation_audit_id': event.pk if event else None,
        'creation_action': event.action if event else None,
        'creation_recorded_at': event.created_at.isoformat() if event else None,
        'creation_actor_id': event.actor_id if event else None,
        'creation_actor_is_fixture': fixture_actor,
        'producer_match': 'historical_staging_fixture' if historical else 'acceptance_run_key' if same_acceptance else None,
        'task_count': len(fixture_tasks), 'unconfirmed_task_count': ambiguous_tasks,
        'resources': content_count, 'milestones': milestone_count, 'has_studio_data': studio_data,
        'confirmed_synthetic': confirmed_synthetic,
    }


def build_retirement_manifest(revision, apps, cleanup):
    from django.db import connection, transaction

    studio_model = apps.get_model('core', 'WorkspaceStudioProject')
    area_model = apps.get_model('core', 'OperatingProcess')
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        cursor.execute("SET LOCAL statement_timeout = '15s'")
        matches = [area for area in area_model.objects.filter(
            name__startswith='QA staging acceptance ', workspace__platform_profile__purpose='core',
        ) if FINAL_QA_AREA.fullmatch(area.name) and area.key.startswith('studio-')]
        if len(matches) != 1:
            raise ValueError('Expected exactly one QA staging acceptance Work Area')
        area = matches[0]
        linked = list(studio_model.objects.filter(process=area).select_related('project__owner'))
        if len(linked) != 1:
            raise ValueError('Expected exactly one remaining linked project')
        studio = linked[0]
        project = studio.project
        if project.title == FINAL_QA_PROJECT:
            raise ValueError('Previously retired fixture unexpectedly remains linked')
        provenance = linked_project_provenance(project, studio, area, apps)
        planned = provenance['confirmed_synthetic']
        project_sha = cleanup.fingerprint(project)
        projects = [{'pk': project.pk, 'sha256': project_sha, 'area_pk': area.pk}] if planned else []
        areas = [{'pk': area.pk, 'sha256': cleanup.fingerprint(area),
                  'linked_project_id': project.pk, 'retirement_planned': planned,
                  'studios': [[studio.pk, cleanup.fingerprint(studio), project_sha]]}]
        eligibility = {'linked_project_count': len(linked),
                       'linked_project_confirmed_synthetic': planned,
                       'linked_project_has_creation_audit': bool(provenance['creation_audit_id'])}
    manifest = json.loads(serialize_manifest(revision, (), {}, areas, projects))
    manifest['eligibility'] = eligibility
    manifest['linked_project_provenance'] = provenance
    print(json.dumps(manifest))


def main():
    mode, revision = sys.argv[1:]
    guard = INSTALLED / 'check_target.py'
    exec(compile(guard.read_bytes(), str(guard), 'exec'), {})
    from django.apps import apps
    from django.db import connection, transaction
    from django.db.models import Q
    from django.db.models.deletion import ProtectedError, RestrictedError

    from core import cloud
    from core.canonical_projects import active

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
    project_model = model('ResearchProject')
    area_model = model('OperatingProcess')
    meeting_details = model('WorkspaceStudioMeetingDetails')
    user_model = apps.get_model('auth', 'User')
    if mode == 'select-retirement':
        build_retirement_manifest(revision, apps, cleanup)
        return
    if mode == 'retire-projects':
        assert applied_manifest['revision'] == revision
        retire_projects(applied_manifest['retirement_plan'], apps, cleanup)
        return
    if mode == 'apply-areas':
        assert applied_manifest['revision'] == revision
        apply_planned_areas(applied_manifest['area_plan'], area_model, studio_project, cleanup)
        return

    prior_notes = [row['pk'] for row in old['records'] if row['model'] == 'core.knowledgeresource']
    prior_tasks = [row['pk'] for row in old['records'] if row['model'] == 'core.operatingtask']
    assert len(set(prior_notes)) == len(set(prior_tasks)) == 40
    stale = exports.objects.filter(object_type='KnowledgeResource', object_id__in=prior_notes)

    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY')
        cursor.execute("SET LOCAL statement_timeout = '15s'")
        assert not notes._base_manager.filter(pk__in=prior_notes).exists() and not tasks._base_manager.filter(
            pk__in=prior_tasks).exists(), 'A previously deleted fixture exists again'
        if mode == 'verify':
            note_ids = prior_notes + [e['pk'] for e in applied_manifest['records'] if e['model'] == notes._meta.label_lower]
            task_ids = prior_tasks + [e['pk'] for e in applied_manifest['records'] if e['model'] == tasks._meta.label_lower]
            for entry in applied_manifest['records']:
                assert not apps.get_model(entry['model'])._base_manager.filter(pk=entry['pk']).exists()
            pending_notes = exports.objects.filter(object_type='KnowledgeResource', object_id__in=note_ids).count()
            pending_tasks = outbox.objects.filter(task_id__in=task_ids).count()
            print(json.dumps({'pending_deleted_note_exports': pending_notes, 'pending_deleted_task_sync_jobs': pending_tasks}))
            project_present = project_model.objects.filter(
                title=FINAL_QA_PROJECT, workspace__organization__isnull=False,
            ).exists()
            area_present = any(FINAL_QA_AREA.fullmatch(name) for name in area_model.objects.filter(
                name__startswith='QA staging acceptance ', key__startswith='studio-',
                workspace__platform_profile__purpose='core',
            ).values_list('name', flat=True))
            entry, = applied_manifest['area_plan']
            linked = studio_project.objects.select_related('project__workspace__owner').get(
                project_id=entry['linked_project_id'],
            )
            retired = (linked.project.archived
                       and linked.project.workspace.owner_id is not None
                       and linked.project.workspace.owner.username == RETENTION_PRINCIPAL)
            if not retired:
                assert cleanup.fingerprint(linked.project) == entry['studios'][0][2], (
                    'The preserved linked project was changed'
                )
            print(json.dumps({'previously_retired_project_present': project_present,
                              'qa_acceptance_area_present': area_present,
                              'linked_project_retired': retired,
                              'linked_project_assignment_cleared': linked.process_id is None}))
            assert pending_notes == pending_tasks == 0, 'Obsolete queue entries remain after cleanup'
            assert not project_present and not area_present, 'A target acceptance fixture remains'
            assert linked.process_id is None, 'The linked project still has a Work Area assignment'
            assert not entry['retirement_planned'] or retired, 'Confirmed linked fixture remains in the workspace'
            return

        assert mode == 'select'
        assert stale.count() <= 20, 'The previous note backlog changed unexpectedly'
        records = {}
        exclusions = {}

        def add(group, evidence):
            if any(not cleanup.eligible(row._meta.label_lower) for row in group):
                for row in group:
                    flag(row, 'model_outside_installed_operator_scope')
                return False
            rows = {(type(row), row.pk): row for row in group}
            try:
                cleanup.collect(rows, connection.alias)
                cleanup.native_targets(rows)
            except (ValueError, ProtectedError, RestrictedError, cloud.CloudError):
                for row in group:
                    exclusions[row._meta.label_lower, row.pk] = 'linked_data_or_native_content'
                return False
            for key, row in rows.items():
                records[key] = {'model': row._meta.label_lower, 'pk': row.pk,
                                'sha256': cleanup.fingerprint(row), 'evidence': evidence}
            return True

        def flag(row, reason):
            exclusions.setdefault((row._meta.label_lower, row.pk), reason)

        # The checkpointed IDs were selected within this fixture project and
        # the previous committed deletion already verified all native paths.
        # Removing an orphaned queue row leaves every native file untouched.
        for job in stale.select_related('project__studio_project__process').order_by('pk'):
            project = job.project
            area = getattr(getattr(project, 'studio_project', None), 'process', None)
            owner = project.owner_id
            if (not owner or project.title != f'QA #452 · Managed performance ({owner})'
                    or not area or area.owner_id != owner or area.name != f'QA #452 · Managed staging ({owner})'):
                flag(job, 'obsolete_note_export_project_identity_changed')
                continue
            add([job], 'Obsolete note export matches a checkpointed deleted note and its confirmed QA project')

        entries = studio_project.objects.filter(process__isnull=False).select_related('project', 'process')
        fixture_projects = {}
        confirmed_containers = {}
        for studio in entries:
            project, area = studio.project, studio.process
            if project.pk == 21:
                continue
            owner = project.owner_id
            if (owner and project.title == f'QA #452 · Managed performance ({owner})'
                    and project.description == 'Synthetic staging acceptance for Task #452.'
                    and area.name == f'QA #452 · Managed staging ({owner})' and area.owner_id == owner):
                fixture_projects[project.pk] = studio
                confirmed_containers[project.pk] = studio
                flag(project, 'confirmed_fixture_project_requires_audit_preserving_removal')
                flag(area, 'confirmed_fixture_area_linked_to_retained_project')
            if (project.pk == 26 and re.fullmatch(r'QA #452 · f82c2bb performance(?: [^\n]+)?', project.title)):
                fixture_projects[project.pk] = studio
                flag(project, 'legacy_benchmark_project_requires_dependency_review')
            if (project.title == 'QA 473 · Synthetic Notes benchmark'
                    and area.name == 'QA 471 · Candidate save 20' and area.owner_id is None):
                confirmed_containers[project.pk] = studio
                flag(project, 'confirmed_fixture_project_requires_dependency_review')
                flag(area, 'confirmed_fixture_area_linked_to_retained_project')
            if FAMILY.match(project.title) and FAMILY.match(area.name) and PRODUCER_EVIDENCE.search(project.description):
                confirmed_containers[project.pk] = studio

        # Historical roots can be unassigned in Studio and still belong to Core.
        user = user_model._base_manager.filter(username__iexact=HISTORICAL_OWNER).first()
        historical_ids = set()
        if historical_owner(user):
            for studio in studio_project.objects.filter(project__owner=user).select_related('project', 'process'):
                if studio.project.pk != 21 and HISTORICAL_PROJECT.fullmatch(studio.project.title):
                    historical_ids.add(studio.project_id)
                    confirmed_containers[studio.project_id] = studio
        area_plan = []
        known_project_ids = set(confirmed_containers) | set(fixture_projects)
        for studio in studio_project.objects.filter(project_id__in=historical_ids):
            flag(studio.project, 'historical_fixture_project_audit_retention_required')
        for area in area_model._base_manager.filter(name__istartswith='QA') | area_model._base_manager.filter(
                owner=user, name__istartswith='Staging QA area '):
            if area.name in DEFAULT_AREAS or not area.key.startswith('studio-'):
                continue
            managed = area.owner_id and area.name == f'QA #452 · Managed staging ({area.owner_id})'
            benchmark = area.pk == 13 and area.owner_id is None and area.name == 'QA 471 · Candidate save 20'
            historical = historical_owner(user) and area.owner_id == user.pk and HISTORICAL_AREA.fullmatch(area.name)
            if not (managed or benchmark or historical):
                continue
            linked = list(studio_project._base_manager.filter(process=area).select_related('project').order_by('pk'))
            if any(row.project_id not in known_project_ids for row in linked):
                flag(area, 'work_area_contains_unconfirmed_project')
                continue
            if (managed and any(not row.project.title.startswith('QA #452 · Managed performance (') for row in linked)
                    or benchmark and any(row.project_id != 29 for row in linked)
                    or historical and any(row.project_id not in historical_ids for row in linked)):
                flag(area, 'work_area_project_provenance_mismatch')
                continue
            area_plan.append({'pk': area.pk, 'sha256': cleanup.fingerprint(area),
                              'studios': [[row.pk, cleanup.fingerprint(row), cleanup.fingerprint(row.project)]
                                          for row in linked]})

        task_projects = {**confirmed_containers, **fixture_projects}
        for row in tasks._base_manager.filter(Q(title__startswith='QA') | Q(project_id__in=task_projects)):
            browser, api = BROWSER.fullmatch(row.title), LEGACY_API.fullmatch(row.title)
            if row.project_id not in task_projects:
                flag(row, 'task_provenance_unconfirmed')
                continue
            studio = task_projects[row.project_id]
            legacy = row.project_id == 26 and studio.project.title.startswith('QA #452 · f82c2bb performance')
            source = row.source_metadata or {}
            items = list(row.checklist_items.all())
            if browser:
                slot = int(browser[1]) - 1
                valid_payload = (
                    not row.description and row.definition_of_done == 'Synthetic staging evidence is persisted.'
                    and row.studio_duration_days == slot % 4 + 1
                    and [item.title for item in items] == (['Verify persistence'] if slot % 2 else [])
                )
            elif api:
                slot = int(api[2]) - 1
                key = str(uuid.uuid5(uuid.NAMESPACE_URL, f'https://staging.graviquest.com/qa452/{api[1]}/{slot}'))
                valid_payload = (
                    source.get('studio_create_key') in (key, f'qa452-{api[1]}-{slot}')
                    and source.get('studio_create_actor') == studio.project.owner_id
                    and row.description in ('', 'Persisted synthetic edit')
                    and row.definition_of_done == ('Fixture persists', 'Native copy exists')[slot % 2]
                    and [item.title for item in items] == ['Verify fixture', 'Review log'][:slot % 3]
                )
            elif row.project_id in historical_ids:
                valid_payload = (
                    row.title in HISTORICAL_TASKS and row.definition_of_done == 'Evidence verified'
                    and not row.description and not items
                    and row.studio_duration_days == 2
                )
            else:
                valid_payload = (
                    NUMBERED_TASK.fullmatch(row.title) and row.project_id in confirmed_containers
                    and not items and not row.description and not row.definition_of_done
                )
            removable_statuses = ('draft', 'ready', 'archived')
            if row.project_id in historical_ids:
                removable_statuses += ('active', 'done')
            if (not valid_payload
                    or (not legacy and row.owner_id != studio.project.owner_id) or (studio.process_id is not None and row.workspace_id != studio.process.workspace_id)
                    or (row.project_id not in historical_ids and studio.process_id is None)
                    or row.status not in removable_statuses
                    or any((row.source_key, row.parent_id, row.dependency_id, row.meeting_id, row.milestone_id,
                            row.initiative_id, row.work_package_id, row.cycle_id, row.workflow_state,
                            row.workflow_position is not None, row.blocked_reason))
                    or (row.project_id not in historical_ids and (row.started_at or row.completed_at))
                    or any(item.is_completed or (not legacy and item.created_by_id != row.owner_id) for item in items)):
                flag(row, 'task_differs_from_fixture_producer_or_scope')
                continue
            tag = f'task:{row.pk}'
            if meeting_details._base_manager.filter(Q(references__icontains=tag) | Q(followups__icontains=tag)).exists():
                flag(row, 'referenced_by_meeting')
                continue
            for job in outbox.objects.filter(task_id=row.pk):
                flag(job, 'fixture_task_has_pending_sync')
            if not outbox.objects.filter(task_id=row.pk).exists():
                add([row, *items], 'Known QA task family and verified isolated project, producer payload and checklist')

        for project_id, studio in task_projects.items():
            project_notes = list(notes._base_manager.filter(project_id=project_id, kind='note'))
            verified_notes = {}
            for note in project_notes:
                match = NOTE_LABEL.fullmatch(note.body or '')
                if not match:
                    continue
                suffix = (f'qa483/{match[2]}/{int(match[3]) - 1}' if match[1] == 'QA483-Notes'
                          else f'workspace-qa/{note.body}')
                key = str(uuid.uuid5(uuid.NAMESPACE_URL, f'https://staging.graviquest.com/{suffix}'))
                meta = note.metadata or {}
                if (meta.get('studio_note') is not True or meta.get('studio_client_id') != key
                        or note.owner_id != studio.project.owner_id
                        or any((note.description, note.source_url, note.storage_path, note.collection_id))):
                    flag(note, 'note_differs_from_fixture_producer')
                    continue
                verified_notes[str(note.pk)] = note
            if any(str((note.metadata or {}).get('studio_parent_id')) in verified_notes
                   for note in project_notes if str(note.pk) not in verified_notes):
                for note in verified_notes.values():
                    flag(note, 'fixture_note_has_surviving_reply')
                continue
            if verified_notes:
                jobs = exports.objects.filter(project_id=project_id, object_type='KnowledgeResource',
                                              object_id__in=[note.pk for note in verified_notes.values()])
                add([*jobs, *verified_notes.values()], 'Exact stage note producer UUID and isolated fixture project')

        meeting_model = model('OperatingMeeting')
        for meeting in meeting_model._base_manager.filter(title__startswith='QA #481 · Synthetic meeting'):
            details = getattr(meeting, 'studio_details', None)
            series = details.series if details else None
            if (not FIXTURE_MEETING.fullmatch(meeting.title) or not details or not series
                    or series.first_id != meeting.pk or details.participant_ids
                    or meeting.process_id or meeting.decisions
                    or meeting.notes not in ('', 'Synthetic committed report')
                    or not details.agenda
                    or any((item.get('text') if isinstance(item, dict) else item) != 'Synthetic agenda'
                           for item in details.agenda)
                    or meeting_details._base_manager.filter(series=series).exclude(pk=details.pk).exists()):
                flag(meeting, 'meeting_fixture_differs_from_producer')
                continue
            if model('GoogleCalendarEventLink')._base_manager.filter(meeting_id=meeting.pk).exists():
                flag(meeting, 'meeting_has_external_calendar_link')
                continue
            add([meeting, details, series], 'Exact QA #481 Actions meeting title, agenda and isolated series')

        # Consider confirmed containers only as a unit. The installed operator
        # vetoes deletion when an audit row, native project root or other
        # unreviewed relationship would be affected.
        for studio in confirmed_containers.values():
            project, area = studio.project, studio.process
            if any((studio.kpis, studio.report, studio.completions, studio.notebook, studio.updates)):
                flag(project, 'fixture_project_contains_studio_data')
                continue
            if active(project) or getattr(project, 'nextcloud_path', '') or project.audit_events.exists():
                flag(project, 'confirmed_project_requires_preserved_audit_or_native_root')
                continue
            memberships = list(project.memberships.all())
            if any(member.role != 'owner' or member.user_id != project.owner_id for member in memberships):
                flag(project, 'fixture_project_has_unreviewed_memberships')
                continue
            project_rows = [project, studio, *memberships]
            if (area and area.name not in DEFAULT_AREAS and not any(entry['pk'] == area.pk for entry in area_plan)
                    and not studio_project._base_manager.filter(process=area).exclude(pk=studio.pk).exists()):
                if add([*project_rows, area], 'Documented fixture container pair and generated owner membership'):
                    continue
            add(project_rows, 'Documented fixture project and generated owner membership')

        for user in user_model._base_manager.filter(is_staff=False, is_superuser=False):
            if RESERVED_TEST_EMAIL.fullmatch(user.email) and user.username.casefold() == user.email.casefold():
                add([user], 'QA identity in a reserved example domain with matching login and email')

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
                for prefix in ('qa', 'staging ', 'synthetic', 'fixture', 'test', 'demo'):
                    predicate |= Q(**{f'{field}__istartswith': prefix})
            for row in table._base_manager.filter(predicate).iterator(chunk_size=500):
                if (table, row.pk) in records:
                    continue
                values = [getattr(row, field) or '' for field in fields]
                is_family = any(FAMILY.match(value) for value in values)
                if not is_family and not any(CANDIDATE.match(value) for value in values):
                    continue
                project_id = getattr(row, 'project_id', None)
                if (is_family and project_id in confirmed_containers
                        and isinstance(getattr(row, 'description', None), str)
                        and PRODUCER_EVIDENCE.search(row.description)
                        and table not in (tasks, notes, project_model, area_model, meeting_model)):
                    if add([row], 'Named QA family in a corroborated fixture project with explicit synthetic provenance'):
                        continue
                flag(row, 'fixture_marker_requires_provenance')
        for label, pks in old['ambiguous'].items():
            for row in apps.get_model(label)._base_manager.filter(pk__in=pks):
                if (type(row), row.pk) not in records:
                    flag(row, 'prior_candidate_requires_provenance')
        default_areas = area_model._base_manager.filter(owner__isnull=True, name__in=DEFAULT_AREAS)
        for row in default_areas:
            flag(row, 'legacy_default_area')
        for table, pk in records:
            exclusions.pop((table._meta.label_lower, pk), None)
        if records:
            cleanup.collect({(table, pk): table._base_manager.get(pk=pk) for table, pk in records}, connection.alias)
        for area in area_plan:
            exclusions.pop((area_model._meta.label_lower, area['pk']), None)
        print(serialize_manifest(revision, records.values(), exclusions, area_plan))


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'diagnose':
        report_failure(*sys.argv[2:])
    else:
        main()
