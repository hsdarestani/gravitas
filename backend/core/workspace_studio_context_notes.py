"""Persistent Studio context discussions with live object access and shared Inbox delivery."""

import hashlib
import json
from pathlib import PurePath
from uuid import UUID

from django.db.models import Prefetch
from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from django.utils.http import content_disposition_header
from django.views.decorators.http import require_http_methods, require_GET

from .layer_access import record_activity
from .layer_models import ActivityEvent
from .models import (
    WorkspaceMembership, WorkspaceStudioContextAttachment as Attachment, WorkspaceStudioContextNote as Note,
)
from .platform_runtime_v3 import core_role
from .workspace_studio_api import _body, _person, error, studio_access
from .workspace_studio_context import (
    PERSONAL_PAGES, PROJECT_VIEWS, TASK_VIEWS, WORKSPACE_PAGES, normalize_context, resolve_context, studio_id,
)
from .workspace_studio_mentions import notify_studio_members, studio_mention_directory, studio_mentioned_users

MAX_ATTACHMENT_BYTES = 5 * 1024 * 1024
MAX_ATTACHMENTS = 3
PAGE_SIZE = 100
PAGES = PERSONAL_PAGES | WORKSPACE_PAGES | {'area', 'admin'}
VIEWS = PROJECT_VIEWS | TASK_VIEWS | {'idea-notes', 'focus', 'tasks', 'showroom', 'review'}


def _context_for(workspace, note):
    return resolve_context(workspace, note.context_type, note.context_id, note.context_anchor)


def _same_context(note, context):
    return (note.context_type, note.context_id, note.context_anchor) == (context.kind, context.identity, context.anchor)


def _can_read(workspace, user, note, context):
    if not context or not _same_context(note, context) or not context.can_read(user, member=True):
        return False
    # Moving a task does not disclose prior project discussion to the new audience.
    if note.source_project_id and note.source_project_id != (context.project.pk if context.project else 0):
        old = resolve_context(workspace, 'project', str(note.source_project_id))
        return bool(old and old.can_read(user, member=True))
    return True


def _can_manage(note, user, workspace):
    return note.author_id == user.pk or core_role(user, workspace) in ('owner', 'admin')


def _can_resolve(note, user, workspace, context):
    return context.can_post(user) and (_can_manage(note, user, workspace) or user.pk in context.owner_ids)


def _rows(workspace):
    return Note.objects.filter(workspace=workspace).select_related('author').prefetch_related(
        'mentions', Prefetch('attachments', queryset=Attachment.objects.defer('content').order_by('pk')),
    )


def _projection(note, context, user, *, admin=False):
    return {
        'id': str(note.pk), 'author': {
            'id': note.author_id, 'name': _person(note.author)['name'] if note.author else note.author_name,
        },
        'context': context.data(page=note.page, view=note.view, note_id=note.pk),
        'annotation': note.annotation, 'body': note.body, 'mentions': [str(user.pk) for user in note.mentions.all()],
        'parent_id': str(note.parent_id) if note.parent_id else None, 'revision': note.revision,
        'created_at': note.created_at, 'updated_at': note.updated_at, 'edited_at': note.edited_at,
        'resolved_at': note.resolved_at, 'deleted_at': note.deleted_at,
        'can_manage': admin or user.pk == note.author_id,
        'can_resolve': not note.parent_id and (admin or user.pk == note.author_id or user.pk in context.owner_ids)
                       and context.can_post(user),
        'attachments': [
            {'id': file.pk, 'filename': file.filename, 'size': file.size,
             'url': f'/api/workspace-v2/context-notes/{note.pk}/attachments/{file.pk}/'}
            for file in note.attachments.all()
        ] if context.can_download(user) else [],
    }


def _resolved_payload(workspace, user, note, context=None, *, status=200):
    context = context or _context_for(workspace, note)
    row = _rows(workspace).get(pk=note.pk)
    return JsonResponse({
        'ok': True, 'note': _projection(row, context, user, admin=core_role(user, workspace) in ('owner', 'admin')),
    }, status=status)


def readable_context_note(workspace, user, note_id, *, context=None):
    if not (note_pk := studio_id(note_id)):
        return None
    note = Note.objects.filter(workspace=workspace, pk=note_pk, deleted_at=None, parent__deleted_at=None).first()
    if note and _can_read(workspace, user, note, context or _context_for(workspace, note)):
        return note
    return None


def _audit(workspace, user, note, context, action):
    record_activity(
        layer=ActivityEvent.Layer.CORE, actor=user, action=f'studio_context_note.{action}',
        object_type='studio_context_note', object_id=note.pk, detail={
            'workspace_id': workspace.pk, 'entity_type': context.kind, 'entity_id': context.identity,
            'project_id': context.project.pk if context.project else None,
            'task_id': context.task.pk if context.task else None, 'area_id': context.area_id,
            'revision': note.revision,
        },
    )


def _notify(workspace, actor, note, context, mentioned, *, reply_to=None, newly_mentioned=False):
    recipients = mentioned
    if not newly_mentioned:
        owner_ids = set(context.owner_ids)
        if reply_to:
            owner_ids.add(reply_to)
        recipients = [
            *mentioned,
            *(membership.user for membership in WorkspaceMembership.objects.filter(
                workspace=workspace, user_id__in=owner_ids, user__is_active=True,
            ).select_related('user')),
        ]
    notify_studio_members(
        workspace, actor, recipients, event_key=f'studio-context-note:{note.pk}',
        event_type='context-note', context=context, title='Contextual note', note_id=note.pk,
    )


def _request_data(request):
    if not request.content_type.startswith('multipart/form-data'):
        return _body(request), []
    try:
        payload = json.loads(request.POST.get('payload', ''))
    except (TypeError, ValueError):
        return None, []
    files = request.FILES.getlist('attachments')
    if len(files) > MAX_ATTACHMENTS or any(file.size < 1 or file.size > MAX_ATTACHMENT_BYTES for file in files):
        return None, []
    return payload, files


def _body_text(raw):
    return raw.strip() if isinstance(raw, str) and 0 < len(raw.strip()) <= 6000 else ''


def valid_annotation(a):
    def point(p):
        return isinstance(p, list) and len(p) == 2 and all(type(n) in (float, int) and 0 <= n <= 1 for n in p)

    def text(obj, key, limit):
        return isinstance(obj.get(key), str) and len(obj[key]) <= limit

    if not isinstance(a, dict) or set(a) - {'target', 'route', 'surface', 'label', 'kind', 'point', 'strokes'}:
        return False
    target = a.get('target')
    if not (text(a, 'route', 550) and text(a, 'surface', 180) and text(a, 'label', 120)
            and isinstance(target, dict) and set(target) == {'kind', 'key', 'value'}
            and target['kind'] in ('root', 'explicit', 'id', 'action', 'name', 'region')
            and text(target, 'key', 180) and text(target, 'value', 180)):
        return False
    if a.get('kind') == 'pin':
        return 'strokes' not in a and point(a.get('point'))
    lines = a.get('strokes')
    return (a.get('kind') == 'markup' and 'point' not in a and isinstance(lines, list) and 0 < len(lines) <= 8
            and all(isinstance(line, list) and 2 <= len(line) <= 350 and all(map(point, line)) for line in lines))


def _create(request, workspace):
    user = request.user
    payload, uploads = _request_data(request)
    if not isinstance(payload, dict) or set(payload) - {'context', 'parent_id', 'client_id', 'body', 'annotation'}:
        return error('invalid_note', 400)
    if not (body := _body_text(payload.get('body'))):
        return error('invalid_note', 400)
    annotation = payload.get('annotation')
    if annotation is not None and not valid_annotation(annotation):
        return error('invalid_note_annotation', 400)
    try:
        client_id = UUID(payload.get('client_id', ''))
    except (AttributeError, TypeError, ValueError):
        return error('invalid_note', 400)
    if not (context := normalize_context(workspace, user, payload.get('context'))):
        return error('note_not_found', 404)
    if not context.can_post(user) or uploads and not context.can_download(user):
        return error('permission_denied', 403)
    parent = None
    if raw := payload.get('parent_id'):
        parent_pk = studio_id(raw)
        parent = Note.objects.select_for_update().filter(workspace=workspace, pk=parent_pk, deleted_at=None, parent=None).first()
        if not parent or not _can_read(workspace, user, parent, context):
            return error('note_not_found', 404)
    files = [(PurePath(file.name).name[:180], file.read()) for file in uploads]
    page, view = payload['context'].get('page', ''), payload['context'].get('view', '')
    page = page if isinstance(page, str) and page in PAGES else ''
    view = view if isinstance(view, str) and view in VIEWS else ''
    if context.kind == 'personal' and page not in PERSONAL_PAGES:
        page = 'mine'
    digest = hashlib.sha256(json.dumps([
        *([annotation] if annotation else []), body, context.kind, context.identity, context.anchor, parent.pk if parent else None, page, view,
        [(filename, hashlib.sha256(content).hexdigest()) for filename, content in files],
    ], ensure_ascii=False).encode()).hexdigest()
    note, created = Note.objects.get_or_create(workspace=workspace, author=user, client_id=client_id, defaults={
        'author_name': _person(user)['name'][:180], 'context_type': context.kind, 'context_id': context.identity,
        'context_anchor': context.anchor, 'source_project_id': context.project.pk if context.project else 0,
        'annotation': annotation, 'body': body, 'page': page, 'view': view, 'parent': parent, 'request_digest': digest,
    })
    if not created:
        if note.request_digest != digest:
            return error('note_retry_conflict', 409)
        if note.deleted_at or not _can_read(workspace, user, note, context):
            return error('note_not_found', 404)
    else:
        mentioned = studio_mentioned_users(workspace, body, context.can_read)
        note.mentions.set(mentioned)
        Attachment.objects.bulk_create([
            Attachment(note=note, filename=filename, content=content, size=len(content)) for filename, content in files
        ])
        _audit(workspace, user, note, context, 'replied' if parent else 'created')
        _notify(workspace, user, note, context, mentioned, reply_to=parent.author_id if parent else None)
    return _resolved_payload(workspace, user, note, context, status=201 if created else 200)


def _list(request, workspace):
    user = request.user
    admin = core_role(user, workspace) in ('owner', 'admin')
    rows = _rows(workspace)
    report = request.GET.get('report_project')
    trash = request.GET.get('trash') == '1'
    context = None
    if report:
        if not admin:
            return error('permission_denied', 403)
        if trash:
            return error('invalid_note', 400)
        project = resolve_context(workspace, 'project', report)
        if not project or not project.can_read(user, member=True):
            return error('project_not_found', 404)
        rows = rows.filter(source_project_id=project.project.pk)
    else:
        context = normalize_context(workspace, user, {
            'type': request.GET.get('type', 'workspace'), 'id': request.GET.get('id', ''),
            'anchor': request.GET.get('anchor', '0'),
        })
        if not context:
            return error('note_not_found', 404)
        rows = rows.filter(context_type=context.kind, context_id=context.identity, context_anchor=context.anchor)
    if trash:
        rows = rows.filter(deleted_at__isnull=False)
        if not admin:
            rows = rows.filter(author=user)
    else:
        rows = rows.filter(deleted_at=None, parent__deleted_at=None)
    if raw_before := request.GET.get('before'):
        if not (before := studio_id(raw_before)):
            return error('invalid_note', 400)
        rows = rows.filter(pk__lt=before)
    page = list(rows[:PAGE_SIZE + 1])
    notes = []
    resolved = {}
    for note in page[:PAGE_SIZE]:
        identity = (note.context_type, note.context_id, note.context_anchor)
        if not context and identity not in resolved:
            resolved[identity] = _context_for(workspace, note)
        scope = context or resolved.get(identity)
        if _can_read(workspace, user, note, scope):
            notes.append(_projection(note, scope, user, admin=admin))
    return JsonResponse({
        'ok': True, 'notes': notes, 'before': str(page[PAGE_SIZE - 1].pk) if len(page) > PAGE_SIZE else None,
        'can_post': bool(context and context.can_post(user)), 'context': context.data() if context else None,
    })


@require_http_methods(['GET', 'POST'])
@studio_access
def studio_context_notes(request, workspace):
    return _create(request, workspace) if request.method == 'POST' else _list(request, workspace)


@require_http_methods(['GET', 'PATCH', 'DELETE'])
@studio_access
def studio_context_note(request, workspace, note_id):
    user = request.user
    if request.method == 'GET':
        note = readable_context_note(workspace, user, note_id)
        return _resolved_payload(workspace, user, note) if note else error('note_not_found', 404)
    note = Note.objects.select_for_update().filter(workspace=workspace, pk=note_id).first()
    context = _context_for(workspace, note) if note else None
    if not note or not _can_read(workspace, user, note, context):
        return error('note_not_found', 404)
    if note.parent_id and not Note.objects.select_for_update().filter(pk=note.parent_id, deleted_at=None).exists():
        return error('note_not_found', 404)
    payload = _body(request) or {}
    action = 'delete' if request.method == 'DELETE' else payload.get('action')
    if action not in ('edit', 'delete', 'restore', 'resolve', 'reopen'):
        return error('invalid_note', 400)
    if action in ('resolve', 'reopen'):
        if note.parent_id or not _can_resolve(note, user, workspace, context):
            return error('permission_denied', 403)
    elif not _can_manage(note, user, workspace):
        return error('permission_denied', 403)
    if type(payload.get('revision')) is not int or note.revision != payload['revision']:
        return error('note_revision_changed', 409)
    if bool(note.deleted_at) != (action == 'restore'):
        return error('note_not_found', 404)
    fields = ['revision', 'updated_at']
    now = timezone.now()
    if action == 'edit':
        if 'annotation' in payload:
            if payload['annotation'] is not None and not valid_annotation(payload['annotation']):
                return error('invalid_note_annotation', 400)
            note.annotation = payload['annotation']
            fields.append('annotation')
        if not (body := _body_text(payload.get('body'))):
            return error('invalid_note', 400)
        if body == note.body and 'annotation' not in payload:
            return _resolved_payload(workspace, user, note, context)
        previous = set(note.mentions.values_list('pk', flat=True))
        mentioned = studio_mentioned_users(workspace, body, context.can_read)
        note.mentions.set(mentioned)
        note.body, note.edited_at = body, now
        fields.extend(['body', 'edited_at'])
        _notify(workspace, user, note, context, [person for person in mentioned if person.pk not in previous],
                newly_mentioned=True)
    elif action in ('delete', 'restore'):
        note.deleted_at = now if action == 'delete' else None
        fields.append('deleted_at')
    else:
        note.resolved_at = now if action == 'resolve' else None
        fields.append('resolved_at')
    note.revision += 1
    note.save(update_fields=fields)
    _audit(workspace, user, note, context, action)
    if action == 'delete':
        return JsonResponse({'ok': True})
    return _resolved_payload(workspace, user, note, context)


@require_GET
@studio_access
def studio_context_attachment(request, workspace, note_id, attachment_id):
    note = readable_context_note(workspace, request.user, note_id)
    if not note:
        return error('note_not_found', 404)
    context = _context_for(workspace, note)
    if not context.can_download(request.user):
        return error('permission_denied', 403)
    attachment = Attachment.objects.filter(note=note, pk=attachment_id).first()
    if not attachment:
        return error('note_not_found', 404)
    response = HttpResponse(bytes(attachment.content), content_type='application/octet-stream')
    response['Content-Disposition'] = content_disposition_header(True, attachment.filename)
    response['X-Content-Type-Options'] = 'nosniff'
    return response


@require_GET
@studio_access
def studio_mentions(request, workspace):
    context = normalize_context(workspace, request.user, {
        'type': request.GET.get('type', 'workspace'), 'id': request.GET.get('id', ''),
        'anchor': request.GET.get('anchor', '0'),
    })
    if not context:
        return error('note_not_found', 404)
    return JsonResponse({'ok': True, 'members': list(studio_mention_directory(workspace, context, request.user))})
