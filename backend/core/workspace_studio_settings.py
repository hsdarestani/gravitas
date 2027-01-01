import uuid

from django.contrib.auth import get_user_model
from django.db.models import Q
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

from .models import Workspace, WorkspaceMembership
from .operating_models import KeyResult, OperatingProcess, StrategicObjective
from .platform_models import WorkspaceProfile
from .platform_runtime_v3 import core_role
from .team_api import core_team
from .workspace_studio_api import _body, error, studio_access, studio_save_timing
from .workspace_studio_projects import _text
from .workspace_studio_trash_models import exclude_trashed


@require_http_methods(['PATCH'])
@studio_access
def studio_review_interval(request, workspace):
    if core_role(request.user, workspace) not in ('owner', 'admin'):
        return error('permission_denied', 403)
    days = (_body(request) or {}).get('days')
    if type(days) is not int or days not in (7, 14, 30):
        return error('invalid_review_interval', 400)
    WorkspaceProfile.objects.filter(workspace=workspace).update(studio_review_days=days)
    return JsonResponse({'ok': True})


@require_http_methods(['POST', 'PATCH'])
@studio_save_timing('studio_area')
@studio_access
def studio_area(request, workspace, process_id=None):
    user = request.user
    # Studio access already verified Core enrollment and the module grant.
    admin = user.is_superuser or WorkspaceMembership.objects.filter(
        workspace=workspace, user=user, role__in=('owner', 'admin'),
    ).exists()
    data = _body(request) or {}
    action = data.get('action')
    if action == 'area':
        if not admin:
            return error('permission_denied', 403)
        # Coordinate unique names across Studio creates/renames. Preset writes
        # only need the affected area row.
        Workspace.objects.select_for_update(no_key=True).get(pk=workspace.pk)
    areas = OperatingProcess.objects.filter(workspace=workspace, active=True)
    process = areas.filter(pk=process_id).select_for_update().first() if process_id is not None else None
    if process_id is not None and not process:
        return error('area_not_found', 404)
    if action == 'area':
        title, owner_id = data.get('title'), data.get('owner_id')
        if not _text(title, 180, True) or (owner_id is not None and (
            type(owner_id) is not int or not WorkspaceMembership.objects.filter(
                workspace=workspace, user_id=owner_id, user__is_active=True,
            ).exists()
        )):
            return error('invalid_work_area', 400)
        title = title.strip()
        if process and (process.name, process.owner_id) != (title, owner_id):
            expected = data.get('expected_updated_at')
            if expected is not None and expected != process.updated_at.isoformat():
                return error('work_area_changed_elsewhere', 409)
        if areas.filter(name__iexact=title).exclude(pk=process_id).exists():
            return error('area_name_exists', 409)
        if process is None:
            process = OperatingProcess.objects.create(
                workspace=workspace, key='studio-'+uuid.uuid4().hex[:16], name=title, owner_id=owner_id,
            )
        elif (process.name, process.owner_id) != (title, owner_id):
            process.name, process.owner_id = title, owner_id
            process.save(update_fields=['name', 'owner', 'updated_at'])
        return JsonResponse({
            'ok': True, 'id': process.pk,
            'area': {'id': process.pk, 'key': process.key, 'name': process.name,
                     'owner_id': process.owner_id, 'updated_at': process.updated_at.isoformat()},
        }, status=201 if process_id is None else 200)
    if action not in ('preset', 'delete_preset') or process is None:
        return error('invalid_work_area_action', 400)
    if not (admin or process.owner_id == user.pk):
        return error('permission_denied', 403)
    if action == 'delete_preset':
        preset = next((p for p in process.studio_task_presets if p['id'] == data.get('preset_id')), None)
        if not preset or preset['name'] != data.get('name'):
            return error('preset_not_found', 409)
        process.studio_task_presets.remove(preset)
        process.save(update_fields=['studio_task_presets', 'updated_at'])
        return JsonResponse({'ok': True})
    name, title = data.get('name'), data.get('title')
    checklists = {key: data.get(key) for key in ('checklist', 'dod')}
    if not _text(name, 60, True) or not _text(title, 80, True) or any(
        not isinstance(rows, list) or len(rows) > 60 or not all(_text(label, 500, True) for label in rows)
        for rows in checklists.values()
    ):
        return error('invalid_preset', 400)
    preset_id = data.get('preset_id')
    preset = next((row for row in process.studio_task_presets if row['id'] == preset_id), None)
    if preset_id and not preset:
        return error('preset_not_found', 404)
    if any(row is not preset and row['name'].casefold() == name.strip().casefold() for row in process.studio_task_presets):
        return error('preset_name_exists', 409)
    if preset is None:
        if len(process.studio_task_presets) >= 150:
            return error('preset_limit', 409)
        preset = {'id': str(uuid.uuid4())}
        process.studio_task_presets.append(preset)
    preset.update(name=name.strip(), title=title.strip(), **checklists)
    process.save(update_fields=['studio_task_presets', 'updated_at'])
    return JsonResponse({'ok': True, 'id': preset['id']})


@require_http_methods(['PATCH'])
@studio_access
def studio_okr_owner(request, workspace, item_type, item_id):
    if core_role(request.user, workspace) not in ('owner', 'admin'):
        return error('permission_denied', 403)
    if item_type == 'objective':
        rows = StrategicObjective.objects.filter(workspace=workspace)
    elif item_type == 'result':
        rows = KeyResult.objects.filter(objective__workspace=workspace)
    else:
        return error('okr_not_found', 404)
    row = exclude_trashed(rows, workspace, item_type).select_for_update().filter(pk=item_id).exclude(status='archived').first()
    if not row:
        return error('okr_not_found', 404)
    owner_id = (_body(request) or {}).get('owner_id')
    if type(owner_id) is not int or not WorkspaceMembership.objects.filter(
        workspace=workspace, user_id=owner_id, user__is_active=True,
    ).exists():
        return error('invalid_okr_owner', 400)
    row.owner_id = owner_id
    row.save(update_fields=['owner', 'updated_at'])
    return JsonResponse({'ok': True})


@require_http_methods(['POST'])
@studio_access
def studio_add_member(request, workspace):
    role = core_role(request.user, workspace)
    data = _body(request) or {}
    requested, email = data.get('role'), data.get('email')
    if role not in ('owner', 'admin') or (requested == 'admin' and role != 'owner' and not request.user.is_superuser):
        return error('permission_denied', 403)
    if requested not in ('member', 'admin') or not _text(email, 254, True):
        return error('invalid_member', 400)
    if data.get('create_account') is True:
        return core_team(request)
    lookup = email.strip()
    users = list(get_user_model().objects.select_for_update().filter(
        Q(email__iexact=lookup) | Q(username__iexact=lookup), is_active=True, is_superuser=False,
    )[:2])
    if len(users) != 1:
        return error('existing_account_required', 400)
    user = users[0]
    if WorkspaceMembership.objects.filter(workspace=workspace, user=user).exists():
        return error('already_core_member', 409)
    WorkspaceMembership.objects.create(workspace=workspace, user=user, role=requested)
    return JsonResponse({'ok': True, 'id': user.pk}, status=201)


@require_http_methods(['POST'])
@studio_access
def studio_shared_calendar(request, workspace):
    from datetime import date
    from .workspace_studio_api import _calendar_sources, _studio_payload

    if core_role(request.user, workspace) not in ('owner', 'admin'):
        return error('permission_denied', 403)
    body = _body(request) or {}
    key = body.get('id')
    profile = WorkspaceProfile.objects.select_for_update().get(workspace=workspace)
    calendars = profile.studio_calendars
    previous = next((row for row in calendars if row['id'] == key), None)
    if key and (not previous or previous['revision'] != body.get('revision')):
        return error('calendar_changed', 409)
    if body.get('remove') is True:
        if not previous:
            return error('invalid_calendar', 400)
        calendars.remove(previous)
    else:
        name, refs, notes = body.get('name'), body.get('refs'), body.get('notes')
        if (not isinstance(name, str) or not name.strip() or len(name) > 80
                or not isinstance(refs, list) or len(refs) > 2000
                or not all(isinstance(ref, str) for ref in refs)
                or not isinstance(notes, list) or len(notes) > 100
                or (not previous and len(calendars) >= 100)):
            return error('invalid_calendar', 400)
        clean = []
        for note in notes:
            try:
                day = date.fromisoformat(note['date'])
                title = note['title']
            except (TypeError, KeyError, ValueError):
                return error('invalid_calendar', 400)
            if not isinstance(title, str) or not title.strip() or len(title) > 500:
                return error('invalid_calendar', 400)
            clean.append({'date': day.isoformat(), 'title': title.strip()})
        # Use exactly the viewer's Studio projection, including task policies and trash.
        allowed = _calendar_sources(_studio_payload(request, workspace, calendar_only=True))
        if set(refs) - allowed:
            return error('invalid_calendar', 400)
        if previous:
            # Preserve selections another administrator is unable to see.
            refs = refs + [ref for ref in previous['refs'] if ref not in allowed]
        else:
            key = uuid.uuid4().hex
            previous = {'id': key}
            calendars.append(previous)
        previous.update(name=name.strip(), refs=list(dict.fromkeys(refs)), notes=clean, revision=uuid.uuid4().hex)
    profile.save(update_fields=['studio_calendars'])
    return JsonResponse({'ok': True, 'id': key})
