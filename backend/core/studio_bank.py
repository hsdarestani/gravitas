"""Workspace materials and serialized, non-destructive reuse of canonical tasks."""
import json
from copy import copy
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.core.validators import URLValidator
from django.http import HttpResponse, JsonResponse
from django.views.decorators.http import require_GET, require_POST

from .models import WorkspaceStudioCanvas, WorkspaceStudioIdea, StudioBankThread, StudioIdeaConflict, StudioIdeaSyncState, StudioMaterial, Workspace
from .operating_models import OperatingTask
from .platform_access import can_view
from .platform_runtime_v3 import core_role
from .workspace_studio_api import _body, _change_dependency, _projects_for_workspace, error, studio_access, studio_task
from .workspace_studio_context import studio_id
from .workspace_studio_trash_models import exclude_trashed
from .studio_idea_sync import IdeaSyncConflict, ensure_sync_state, request_card_sync, record_studio_change


def bank_state(workspace, ideas=()):
    threads = StudioBankThread.objects.filter(workspace=workspace).order_by('pk')
    cards = StudioMaterial.objects.filter(thread__workspace=workspace, retired=False).defer('image').order_by('-pk')
    states = {row.material_id: row for row in StudioIdeaSyncState.objects.filter(material_id__in=cards.values('pk')).select_related(
        'common_revision', 'local_revision')}
    open_conflicts = dict(StudioIdeaConflict.objects.filter(
        state__workspace=workspace, status='open').order_by('created_at').values_list('state_id', 'pk'))

    def sync_payload(card):
        state = states.get(card.pk)
        if not state:
            return {'status': 'pending', 'sharedId': None, 'revision': None, 'lastSyncedAt': None,
                    'conflictId': None, 'lastError': ''}
        conflict = open_conflicts.get(state.pk)
        return {'status': state.status, 'sharedId': str(state.shared_id),
                'revision': str(state.local_revision_id or ''),
                'lastSyncedAt': state.last_synced_at, 'conflictId': str(conflict) if conflict else None,
                'lastError': state.last_error, 'nativeFileId': state.native_file_id,
                'nextcloudUrl': (f'/index.php/apps/notes/note/{state.native_file_id}' if state.native_file_id else None)}
    last_sync = max((row.last_synced_at for row in states.values() if row.last_synced_at), default=None)
    result = {'workspace': {
        'threads': [{'id': str(t.pk), 'parent': str(t.parent_id or ''), 'author': t.author_id,
                     'title': t.title, 'tone': t.tone, 'icon': t.icon} for t in threads],
        'cards': [{'id': str(c.pk), 'thread': str(c.thread_id), 'author': c.author_id,
                   'title': c.title, 'url': c.url, 'kind': c.kind, 'body': c.body, 'createdAt': c.created_at,
                   'filename': c.filename, 'asset': str(c.pk) if c.mime else None,
                   'sync': sync_payload(c)} for c in cards],
        'sync': {'lastSuccessfulSync': last_sync},
    }}

    # Keep historical material behind the original project's visibility boundary.
    if ideas:
        result['workspace']['threads'].append(dict(id='legacy', parent='', title='Previous materials',
                                                   tone='blue', icon='book', legacy=True))
        result['workspace']['cards'].extend(
            dict(id=f'idea-{i.pk}', thread='legacy', title=i.title, body=i.body, author=i.author_id,
                 kind='note', url='', createdAt=i.created_at, legacy=True) for i in ideas)
    return result


@require_GET
@studio_access
def bank_image(request, workspace, pk):
    card = StudioMaterial.objects.filter(thread__workspace=workspace, pk=pk, retired=False).first()
    if not card or not card.mime:
        return error('content_card_unavailable', 404)
    return HttpResponse(bytes(card.image), content_type=card.mime, headers={'X-Content-Type-Options': 'nosniff'})


def workflow_position(project, after):
    canvas = WorkspaceStudioCanvas.objects.filter(project=project).values_list('canvas', flat=True).first() or {}
    points = canvas.get('positions', {})
    anchor = points.get(str(after), {'x': 0, 'y': 175})
    x, y = (anchor['x'] + 210 if after else 160), anchor['y']
    while any(abs(p['x'] - x) < 155 and abs(p['y'] - y) < 150 for p in points.values()):
        y += 170
    return {'x': x, 'y': y}


def reuse(request, workspace, card, project_id, admin, workflow=None):
    project = _projects_for_workspace(workspace).filter(pk=studio_id(project_id), archived=False).first()
    if not project or not can_view(request.user, project) or not (admin or project.owner_id == request.user.pk):
        return error('permission_denied', 403)
    thread = isinstance(card, StudioBankThread)
    source = {'scope': 'workspace', 'id': str(card.pk)}
    if thread:
        source['thread'] = True
    tasks = OperatingTask.objects.filter(workspace=workspace, project=project,
                                         source_metadata__bank_source__id=str(card.pk)).exclude(status='archived')
    existing = next((t for t in exclude_trashed(tasks, workspace, 'task')
                     if t.source_metadata.get('bank_source') == source and can_view(request.user, t)), None)
    if existing and (not workflow or existing.status != 'draft'):
        return JsonResponse({'ok': True, 'id': existing.pk, 'project': project.pk})
    fields = {'owner_id': project.owner_id, 'duration_days': None, 'status': 'draft'}
    after = None
    if workflow:
        if WorkspaceStudioIdea.objects.filter(workspace=workspace, project=project, promoted_at=None).exists():
            return error('invalid_project', 400)
        owner = studio_id(workflow.get('owner'))
        after = studio_id(workflow.get('after'))
        if not owner or (workflow.get('after') and not after):
            return error('invalid_payload', 400)
        if after:
            candidates = OperatingTask.objects.filter(workspace=workspace, project=project, pk=after).exclude(
                status__in=('draft', 'archived'))
            previous = exclude_trashed(candidates, workspace, 'task').first()
            if not previous or not can_view(request.user, previous):
                return error('task_not_found', 404)
        fields.update(owner_id=owner, duration_days=1, status='ready')
    write = copy(request)
    if existing:
        write.method = 'PATCH'
        fields['expected_updated_at'] = existing.updated_at.isoformat()
    else:
        if thread:
            children = StudioBankThread.objects.filter(workspace=workspace, parent=card)
            materials = StudioMaterial.objects.filter(thread__workspace=workspace, retired=False,
                thread_id__in=[card.pk, *children.values_list('pk', flat=True)]).order_by('-pk').defer('image')
            description = '\n\n'.join('\n'.join(filter(None, (m.title, m.body, m.url))) for m in materials[:100])
        else:
            description = '\n\n'.join(filter(None, (card.body, card.url)))
        fields.update(client_create_id=str(uuid4()), project_id=project.pk, title=card.title,
                      definition_of_done=card.title, description=description[:1600])
        if workflow:
            fields.update(canvas_position=workflow_position(project, after), canvas_predecessor_id=after)
    write._body = json.dumps(fields).encode()
    response = studio_task(write, task_id=existing.pk if existing else None)
    if response.status_code >= 400:
        return response
    if existing:
        if after:
            failure = _change_dependency(request, workspace, dict(action='add', task_id=existing.pk, predecessor_id=after))
            if failure:
                return failure
        return JsonResponse({'ok': True, 'id': existing.pk, 'project': project.pk})
    task = OperatingTask.objects.get(pk=json.loads(response.content)['id'], workspace=workspace)
    task.source_metadata['bank_source'] = source
    task.save(update_fields=['source_metadata'])
    return JsonResponse({'ok': True, 'id': task.pk, 'project': project.pk}, status=201)


@require_POST
@studio_access
def content_bank(request, workspace):
    try:
        data = json.loads(request.POST['payload']) if request.FILES else _body(request)
    except (ValueError, KeyError):
        data = None
    if not isinstance(data, dict) or data.get('scope') != 'workspace':
        return error('invalid_content_card', 400)
    Workspace.objects.select_for_update(no_key=True).get(pk=workspace.pk)
    threads = StudioBankThread.objects.filter(workspace=workspace)
    action = data.get('action')
    title = data.get('title')
    title = title.strip() if isinstance(title, str) else ''
    if action == 'add-thread':
        parent = threads.filter(pk=studio_id(data.get('parent')), parent=None).first()
        if (data.get('parent') and not parent or not 1 <= len(title) <= 70 or threads.count() >= 50
                or data.get('icon') not in ('video','journal','book','image','light','target','link','messages')
                or data.get('tone') not in ('violet','blue','mint','amber','rose')):
            return error('invalid_content_thread', 400)
        row = threads.create(workspace=workspace, parent=parent, title=title, author=request.user,
                             icon=data['icon'], tone=data['tone'])
        return JsonResponse({'ok': True, 'id': str(row.pk)}, status=201)
    if action == 'thread-to-workflow':
        thread = threads.filter(pk=studio_id(data.get('id'))).first()
        if not thread:
            return error('content_thread_unavailable', 404)
        return reuse(request, workspace, thread, data.get('project'),
                     core_role(request.user, workspace) in ('owner', 'admin'), data)
    if action in ('add-to-project', 'card-to-workflow') and str(data.get('id')).startswith('idea-'):
        from types import SimpleNamespace
        rows = WorkspaceStudioIdea.objects.filter(workspace=workspace, project__in=_projects_for_workspace(workspace),
                                                  pk=studio_id(data['id'][5:]))
        idea = exclude_trashed(rows, workspace, 'idea').first()
        if not idea or not can_view(request.user, idea.project):
            return error('content_card_unavailable', 404)
        return reuse(request, workspace, SimpleNamespace(pk=data['id'], title=idea.title, body=idea.body, url=''),
                     data.get('project'), core_role(request.user, workspace) in ('owner', 'admin'),
                     data if action == 'card-to-workflow' else None)
    active_cards = StudioMaterial.objects.filter(thread__workspace=workspace, retired=False)
    all_cards = StudioMaterial.objects.filter(thread__workspace=workspace)
    card = all_cards.select_for_update().filter(pk=studio_id(data.get('id'))).first()
    if action not in {'restore-card', 'restore', 'history', 'diff'} and card and card.retired:
        return error('content_card_unavailable', 404)
    if not card and (data.get('id') or action != 'save-card'):
        return error('content_card_unavailable', 404)
    admin = core_role(request.user, workspace) in ('owner', 'admin')
    if action == 'card-to-workflow':
        return reuse(request, workspace, card, data.get('project'), admin, data)
    if action == 'add-to-project':
        return reuse(request, workspace, card, data.get('project'), admin)
    if card and card.author_id != request.user.pk and not admin:
        return error('permission_denied', 403)
    if action in {'remove-card', 'delete-card'}:
        if not card or card.retired:
            return error('content_card_unavailable', 404)
        card.retired = True
        card.save(update_fields=['retired'])
        try:
            state, revision, outbox = record_studio_change(card, actor=request.user,
                                                            expected_revision=data.get('expected_revision'))
        except IdeaSyncConflict as exc:
            return JsonResponse({'ok': False, 'error': str(exc)}, status=409)
        return JsonResponse({'ok': True, 'status': state.status, 'revision': str(revision.pk),
                             'outbox_id': str(outbox.pk)})
    if action in {'restore-card', 'restore'}:
        if not card or not card.retired:
            return error('content_card_unavailable', 404)
        card.retired = False
        card.save(update_fields=['retired'])
        try:
            state, revision, outbox = record_studio_change(card, actor=request.user,
                                                            expected_revision=data.get('expected_revision'))
        except IdeaSyncConflict as exc:
            return JsonResponse({'ok': False, 'error': str(exc)}, status=409)
        return JsonResponse({'ok': True, 'status': state.status, 'revision': str(revision.pk),
                             'outbox_id': str(outbox.pk)})
    if action in {'push', 'pull', 'sync-now'}:
        if not card:
            return error('content_card_unavailable', 404)
        state = ensure_sync_state(card, actor=request.user)
        operation = 'sync' if action == 'sync-now' else action
        try:
            outbox = request_card_sync(state, operation, actor=request.user)
        except IdeaSyncConflict as exc:
            return error(str(exc), 409)
        # A resumed receipt carries the locked state, which may have changed
        # from failed to pending since the initial card lookup.
        state = outbox.state
        return JsonResponse({'ok': True, 'status': state.status, 'outbox_id': str(outbox.pk),
                             'revision': str(state.local_revision_id or '')})
    thread = threads.filter(pk=studio_id(data.get('thread'))).first()
    kind, body = data.get('kind'), data.get('body', '')
    if (action != 'save-card' or not thread or not 1 <= len(title) <= 120 or not card and active_cards.count() >= 150
            or kind not in ('image', 'note', 'link', 'markdown') or not isinstance(body, str)
            or len(body) > (163840 if kind == 'markdown' else 6000)
            or kind in ('note', 'markdown') and not body.strip()):
        return error('invalid_content_card', 400)
    card = card or StudioMaterial(author=request.user)
    card.title, card.body, card.kind, card.thread = title, body.strip(), kind, thread
    card.filename = str(data.get('filename') or '')[:160]
    card.url = data.get('url') if kind == 'link' else ''
    if kind == 'link':
        try:
            URLValidator(schemes=['http', 'https'])(card.url)
        except ValidationError:
            return error('invalid_content_card', 400)
    if kind == 'image':
        upload = request.FILES.get('image')
        if upload and 0 < upload.size <= 5 * 1024**2:
            raw = upload.read()
            from .workspace_studio_evidence import _image_type
            card.mime = _image_type(raw)
            card.image = raw
        elif upload:
            return error('invalid_content_card', 400)
        if not card.mime:
            return error('invalid_content_card', 400)
    else:
        card.mime, card.image = '', None
    card.save()
    try:
        state, revision, outbox = record_studio_change(
            card, actor=request.user, expected_revision=data.get('expected_revision'),
        )
    except IdeaSyncConflict as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=409)
    return JsonResponse({'ok': True, 'id': str(card.pk), 'status': state.status,
                         'revision': str(revision.pk), 'outbox_id': str(outbox.pk)})
