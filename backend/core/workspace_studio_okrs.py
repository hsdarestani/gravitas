"""Management of Core OKRs through the Workspace Studio."""

import re
from collections import defaultdict

from django.core.exceptions import ValidationError
from django.db.models import Max, Prefetch, Q
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_POST

from .layer_models import ActivityEvent
from .layer_access import record_activity
from .models import Workspace, WorkspaceMembership
from .operating_models import KeyResult, KeyResultMilestone, StrategicObjective, WorkStatus
from .platform_runtime_v3 import core_role
from .roadmap_okr import ROADMAP_PERIOD, _state, operational_okrs
from .roadmap_models import RoadmapOKRSyncState
from .workspace_studio_api import _body, error, studio_access
from .workspace_studio_trash_models import exclude_trashed

CODE = re.compile(r'[A-Z0-9][A-Z0-9._-]{0,31}')
OBJECTIVE_FIELDS = ('title', 'description', 'start_date', 'due_date', 'quarter')
RESULT_FIELDS = ('title', 'description', 'metric_name', 'unit', 'baseline_value',
                 'target_value', 'target_text', 'priority', 'due_date')
MILESTONE_FIELDS = ('month', 'title', 'due_date', 'completed')
ARABIC_TEXT = re.compile(r'[\u0600-\u08ff\ufb50-\ufdff\ufe70-\ufeff]')
SOURCE_COUNTS = {'O1': 6, 'O2': 8, 'O3': 7, 'O4': 4, 'O5': 4, 'O6': 4}


class OkrError(ValueError):
    def __init__(self, code, status=400):
        self.code, self.status = code, status


def _rows(workspace, kind, parent_id=None):
    objectives = exclude_trashed(StrategicObjective.objects.filter(workspace=workspace), workspace, 'objective')
    if kind == 'objective':
        return objectives
    results = exclude_trashed(KeyResult.objects.filter(objective__in=objectives.exclude(
        status=WorkStatus.ARCHIVED)), workspace, 'result')
    if kind == 'result':
        return results.filter(objective_id=parent_id)
    return KeyResultMilestone.objects.filter(result__in=results.exclude(status=WorkStatus.ARCHIVED),
                                             result_id=parent_id)


def _identifier(value):
    if type(value) is not int or not 1 <= value < 2**63:
        raise OkrError('invalid_okr_id')
    return value


def _code(value, required=False):
    if not isinstance(value, str) or (value or required) and not CODE.fullmatch(value):
        raise OkrError('invalid_okr_code')
    return value


def _validated(row, fields, data, members):
    for name in fields:
        if name not in data:
            continue
        model_field = row._meta.get_field(name)
        value = data[name]
        if name == 'completed' and type(value) is not bool:
            raise OkrError('invalid_okr_completed')
        if name == 'month' and (type(value) is not int or not 1 <= value <= 6):
            raise OkrError('invalid_okr_month')
        if model_field.get_internal_type() in ('CharField', 'TextField'):
            if not isinstance(value, str) or len(value) > (model_field.max_length or 6000) or '\x00' in value:
                raise OkrError('invalid_okr_' + name)
            if name == 'title' and not value.strip():
                raise OkrError('invalid_okr_title')
        elif name not in ('month', 'completed') and value == '':
            value = None
        try:
            setattr(row, name, model_field.clean(value, row))
        except (ValidationError, TypeError, OverflowError, ValueError):
            raise OkrError('invalid_okr_' + name) from None

    if not row.title.strip():
        raise OkrError('invalid_okr_title')
    if isinstance(row, StrategicObjective) and row.start_date and row.due_date and row.start_date > row.due_date:
        raise OkrError('invalid_okr_due_date')
    if 'owner_id' in data and not isinstance(row, KeyResultMilestone):
        value = data['owner_id']
        if value is not None and _identifier(value) not in members:
            raise OkrError('invalid_okr_owner')
        row.owner_id = value


def _next_order(rows):
    return (rows.aggregate(last=Max('sort_order'))['last'] or 0) + 100


def _create_or_update(workspace, data, members):
    kind = data.get('kind')
    if kind not in ('objective', 'result', 'milestone'):
        raise OkrError('invalid_okr_kind')
    parent = _identifier(data.get('parent_id')) if kind != 'objective' else None
    rows = _rows(workspace, kind, parent)
    item_id = data.get('id')
    if item_id is not None:
        row = rows.select_for_update(of=('self',)).filter(pk=_identifier(item_id)).first()
        if row is None:
            raise OkrError('okr_not_found', 404)
    elif kind == 'objective':
        row = StrategicObjective(workspace=workspace, source_locked=True)
    elif kind == 'result':
        if not _rows(workspace, 'objective').exclude(status=WorkStatus.ARCHIVED).filter(pk=parent).exists():
            raise OkrError('okr_not_found', 404)
        row = KeyResult(objective_id=parent, source_locked=True)
    else:
        if not _rows(workspace, 'result', data.get('objective_id')).exclude(status=WorkStatus.ARCHIVED).filter(pk=parent).exists():
            raise OkrError('okr_not_found', 404)
        row = KeyResultMilestone(result_id=parent)

    fields = {'objective': OBJECTIVE_FIELDS, 'result': RESULT_FIELDS, 'milestone': MILESTONE_FIELDS}[kind]
    if kind == 'milestone' and row.pk:
        _guard_pending(row)
    was_completed = getattr(row, 'completed', None)
    _validated(row, fields, data, members)
    if kind == 'milestone' and row.completed != was_completed:
        row.progress_percent = 100 if row.completed else 0
    if kind != 'milestone' and 'code' in data:
        code = _code(data['code'])
        if row.code and row.code != code:
            raise OkrError('okr_code_is_fixed', 409)
        # Archived and trashed rows retain their identity.
        codes = StrategicObjective.objects.filter(workspace=workspace) if kind == 'objective' else KeyResult.objects.filter(objective_id=parent)
        if code and codes.filter(code=code).exclude(pk=row.pk).exists():
            raise OkrError('duplicate_okr_code', 409)
        row.code = code
    if row.pk is None:
        same = rows.filter(title__iexact=row.title.strip())
        if kind == 'milestone':
            same = same.filter(month=row.month)
        elif kind == 'objective':
            same = same.filter(quarter=row.quarter, start_date=row.start_date, due_date=row.due_date)
        if same.exists():
            raise OkrError('duplicate_okr_item', 409)
        row.title = row.title.strip()
        row.sort_order = _next_order(rows)
    row.save()
    return row


def _source_shape():
    return {code: {f'KR{code[1:]}.{n}' for n in range(1, count + 1)}
            for code, count in SOURCE_COUNTS.items()}


def _english_text(value):
    return isinstance(value, str) and not ARABIC_TEXT.search(value)


def _translated_fields(row, payload, fields):
    for name in fields:
        if not _english_text(payload.get(name)):
            raise OkrError('okr_english_text_required')
        current = getattr(row, name)
        if current != payload[name] and current != payload.get('source_' + name, ''):
            raise OkrError('okr_translation_conflict', 409)
    changed = [name for name in fields if getattr(row, name) != payload[name]]
    _validated(row, fields, {name: payload[name] for name in fields}, ())
    return changed


def _localize_current(workspace, entries):
    """Update phrasing on the imported roadmap without replacing operational records."""
    if not isinstance(entries, list) or len(entries) != len(SOURCE_COUNTS):
        raise OkrError('incomplete_current_okr_import')
    state = RoadmapOKRSyncState.objects.filter(workspace=workspace).first()
    if not state or not operational_okrs(state):
        raise OkrError('okr_translation_conflict', 409)

    translated = dict.fromkeys(('objectives', 'key_results', 'milestones'), 0)
    expected = _source_shape()
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get('key_results'), list):
            raise OkrError('invalid_okr_import')
        code = _code(entry.get('code'), required=True)
        codes = expected.pop(code, None)
        if codes is None or len(entry['key_results']) != len(codes):
            raise OkrError('incomplete_current_okr_import')
        objective = _rows(workspace, 'objective').select_for_update(of=('self',)).filter(code=code).first()
        if objective is None:
            raise OkrError('okr_translation_conflict', 409)
        changed = _translated_fields(objective, entry, ('title', 'description'))
        if changed:
            objective.save(update_fields=[*changed, 'updated_at'])
            translated['objectives'] += 1
        results = exclude_trashed(objective.key_results.all(), workspace, 'result')
        for spec in entry['key_results']:
            if not isinstance(spec, dict) or not isinstance(spec.get('milestones'), list):
                raise OkrError('invalid_okr_import')
            result_code = _code(spec.get('code'), required=True)
            if result_code not in codes:
                raise OkrError('incomplete_current_okr_import')
            codes.remove(result_code)
            result = results.select_for_update(of=('self',)).filter(code=result_code).first()
            if result is None:
                raise OkrError('okr_translation_conflict', 409)
            changed = _translated_fields(result, spec, ('title', 'description', 'target_text', 'priority'))
            # A scalar measure may be configured only if the result has none.
            if result.target_value is None and not result.unit and not result.metric_name and 'target_value' in spec:
                if not all(_english_text(spec.get(field)) for field in ('metric_name', 'unit')):
                    raise OkrError('okr_english_text_required')
                measurement = ('target_value', 'unit', 'metric_name')
                _validated(result, measurement, {name: spec[name] for name in measurement}, ())
                changed.extend(measurement)
            if changed:
                result.save(update_fields=[*changed, 'updated_at'])
                translated['key_results'] += 1

            matched = set()
            for item in spec['milestones']:
                if (not isinstance(item, dict) or type(item.get('month')) is not int
                        or not isinstance(item.get('source_title'), str) or not _english_text(item.get('title'))):
                    raise OkrError('invalid_okr_import')
                candidates = list(result.monthly_milestones.select_for_update().filter(
                    month=item['month'], title__in=[item['source_title'], item['title']]).exclude(pk__in=matched)[:2])
                if len(candidates) != 1:
                    raise OkrError('okr_translation_conflict', 409)
                milestone = candidates[0]
                matched.add(milestone.pk)
                if _translated_fields(milestone, item, ('title',)):
                    milestone.save(update_fields=['title'])
                    translated['milestones'] += 1
    return translated


def _import(workspace, data, members):
    entries = data.get('objectives')
    replace = data.get('replace_roadmap', False)
    if not isinstance(entries, list) or not 1 <= len(entries) <= 100 or type(replace) is not bool:
        raise OkrError('invalid_okr_import')
    state = RoadmapOKRSyncState.objects.select_for_update().get(pk=_state(workspace).pk) if replace else None
    counts = dict.fromkeys(('objectives', 'key_results', 'milestones'), 0)
    import_shape = {}
    seen = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise OkrError('invalid_okr_import')
        code = _code(entry.get('code'), required=True)
        results = entry.get('key_results', [])
        if code in seen or not isinstance(results, list) or len(results) > 100:
            raise OkrError('invalid_okr_import')
        seen.add(code)
        objective = StrategicObjective.objects.filter(workspace=workspace, code=code).first()
        if objective is None:
            if replace and not all(_english_text(entry.get(field, '')) for field in ('title', 'description')):
                raise OkrError('okr_english_text_required')
            objective = _create_or_update(workspace, {**entry, 'kind': 'objective', 'id': None}, members)
            counts['objectives'] += 1
        else:
            _validated(StrategicObjective(), OBJECTIVE_FIELDS, entry, members)
        seen_results = set()
        for result in results:
            if not isinstance(result, dict):
                raise OkrError('invalid_okr_import')
            result_code = _code(result.get('code'), required=True)
            milestones = result.get('milestones', [])
            if result_code in seen_results or not isinstance(milestones, list) or len(milestones) > 100:
                raise OkrError('invalid_okr_import')
            seen_results.add(result_code)
            existing = objective.key_results.filter(code=result_code).first()
            if existing is None:
                if replace and not all(_english_text(result.get(field, ''))
                                       for field in ('title', 'description', 'target_text', 'priority')):
                    raise OkrError('okr_english_text_required')
                existing = _create_or_update(workspace, {**result, 'kind': 'result', 'id': None,
                                                         'parent_id': objective.pk}, members)
                counts['key_results'] += 1
                for fields in milestones:
                    if not isinstance(fields, dict):
                        raise OkrError('invalid_okr_import')
                    if replace and not _english_text(fields.get('title')):
                        raise OkrError('okr_english_text_required')
                    _create_or_update(workspace, {**fields, 'kind': 'milestone', 'id': None,
                                                  'parent_id': existing.pk, 'objective_id': objective.pk}, members)
                    counts['milestones'] += 1
            else:
                _validated(KeyResult(), RESULT_FIELDS, result, members)
                for fields in milestones:
                    if not isinstance(fields, dict) or 'month' not in fields:
                        raise OkrError('invalid_okr_import')
                    _validated(KeyResultMilestone(), MILESTONE_FIELDS, fields, members)
        import_shape[code] = seen_results
    if replace:
        if import_shape != _source_shape():
            raise OkrError('incomplete_current_okr_import')
        _retire_legacy(workspace, state)
    return counts


def _retire_legacy(workspace, state):
    if operational_okrs(state):
        return
    bindings = state.bindings or {}
    legacy_ids = [int(value) for value in (bindings.get('objectives') or {}).values() if str(value).isdigit()]
    legacy = StrategicObjective.objects.filter(workspace=workspace, code='').filter(
        Q(pk__in=legacy_ids) | Q(quarter=ROADMAP_PERIOD))
    now = timezone.now()
    KeyResult.objects.filter(objective__in=legacy, code='').update(status=WorkStatus.ARCHIVED, updated_at=now)
    legacy.update(status=WorkStatus.ARCHIVED, updated_at=now)
    state.bindings = {**bindings, 'operational_okrs': True}
    state.last_error = ''
    state.save(update_fields=['bindings', 'last_error', 'updated_at'])


REVIEW_ACTION = 'okr.milestone_review'
REVIEW_TYPE = 'key_result_milestone'


def _events(ids):
    # Only look up history for IDs already resolved under Studio access.
    return ActivityEvent.objects.filter(
        layer=ActivityEvent.Layer.CORE, action=REVIEW_ACTION, object_type=REVIEW_TYPE,
        object_id__in=[str(pk) for pk in ids],
    ).order_by('-pk')


def _guard_pending(row):
    # All Studio OKR writes already hold the workspace and milestone locks.
    # An unrelated edit must not consume or hide an outstanding report.
    if _events([row.pk]).values_list('detail__kind', flat=True).first() == 'report':
        raise OkrError('okr_report_pending', 409)


def _record(row, actor, kind, value, priority, blocked, note, *, report_id=None):
    obj = row.result.objective
    return record_activity(
        layer=ActivityEvent.Layer.CORE, action=REVIEW_ACTION, actor=actor,
        object_type=REVIEW_TYPE, object_id=row.pk,
        detail=dict(kind=kind, report_id=report_id, result=row.result_id, objective=obj.pk, quarter=obj.quarter,
                    month=row.month, progress=value, priority=priority, blocked=blocked, note=note),
    )


def _record_change(row, actor):
    previous = _events([row.pk]).filter(detail__kind__in=['review', 'edit']).first()
    prior = previous.detail if previous else {}
    _record(row, actor, 'edit', row.progress_percent, prior.get('priority', ''),
            bool(prior.get('blocked')) and not row.completed, '')


def _review(workspace, data, user, admin):
    parent = _identifier(data.get('parent_id'))
    row = _rows(workspace, 'milestone', parent).select_related(
        'result__objective').select_for_update(of=('self',)).filter(pk=_identifier(data.get('id'))).first()
    if not row or row.result.objective_id != _identifier(data.get('objective_id')):
        raise OkrError('okr_milestone_not_found', 404)
    owns = user.pk in (row.result.owner_id, row.result.objective.owner_id)
    if not admin and not owns:
        raise OkrError('permission_denied', 403)
    previous = _events([row.pk]).first()
    latest = previous.pk if previous else 0
    expected = data.get('expected_review')
    if (type(expected) is not int or expected != latest or type(data.get('month')) is not int
            or data['month'] != row.month or data.get('quarter') != row.result.objective.quarter):
        raise OkrError('okr_review_changed', 409)
    # Old clients used the role to distinguish a report from its approval.
    decision = data.get('decision', 'approve' if admin else 'submit')
    if decision not in ('submit', 'approve', 'request_changes'):
        raise OkrError('invalid_okr_review')
    # The workspace administrator or assigned owner may report as themselves.
    # Only a different administrator may decide the recorded submission.
    if decision != 'submit' and not admin:
        raise OkrError('permission_denied', 403)
    pending = previous and previous.detail.get('kind') == 'report'
    note = data.get('note', '')
    if (not isinstance(note, str) or len(note) > 1600 or '\x00' in note
            or (decision != 'approve' and not note.strip())):
        raise OkrError('invalid_okr_review')
    if decision == 'submit':
        if pending:
            raise OkrError('okr_report_pending', 409)
        progress, blocked, priority = data.get('progress_percent'), data.get('blocked'), data.get('priority', '')
        if (type(progress) is not int or not 0 <= progress <= 100 or type(blocked) is not bool
                or (blocked and progress == 100) or priority not in ('', 'P0', 'P1', 'P2', 'P3', 'P4')):
            raise OkrError('invalid_okr_review')
        event = _record(row, user, 'report', progress, priority, blocked, note.strip())
    else:
        if not pending:
            raise OkrError('okr_review_changed' if 'decision' in data else 'invalid_okr_review',
                           409 if 'decision' in data else 400)
        if previous.actor_id == user.pk:
            raise OkrError('okr_own_report', 403)
        snapshot = previous.detail
        if (snapshot.get('month'), snapshot.get('quarter'), snapshot.get('result'), snapshot.get('objective')) != (
                row.month, row.result.objective.quarter, parent, row.result.objective_id):
            raise OkrError('okr_review_changed', 409)
        # Decide the exact reviewed snapshot. A reviewer cannot silently replace
        # the member's progress with a different value in the submitted JSON.
        progress, priority, blocked = snapshot['progress'], snapshot['priority'], snapshot['blocked']
        if any(key in data and (type(data[key]) is not type(value) or data[key] != value)
               for key, value in (('progress_percent', progress), ('priority', priority), ('blocked', blocked))):
            raise OkrError('okr_review_changed', 409)
        if decision == 'approve':
            row.progress_percent, row.completed = progress, progress == 100
            row.save(update_fields=['progress_percent', 'completed'])
        event = _record(row, user, 'review' if decision == 'approve' else 'changes_requested',
                        progress, priority, blocked, note.strip(), report_id=previous.pk)
    return JsonResponse({'ok': True, 'id': row.pk, 'review_id': event.pk,
                         'decision': decision, 'applied': decision == 'approve'})


@require_POST
@studio_access
def studio_okrs(request, workspace):
    admin = core_role(request.user, workspace) in ('owner', 'admin')
    data = _body(request)
    if data is None or len(request.body) > 512_000:
        return error('invalid_okr_payload', 400)
    action = data.get('action')
    if not admin and action != 'milestone_review':
        return error('permission_denied', 403)
    Workspace.objects.select_for_update(no_key=True).get(pk=workspace.pk)
    if action == 'milestone_review':
        try:
            return _review(workspace, data, request.user, admin)
        except OkrError as exc:
            return error(exc.code, exc.status)
    members = set(WorkspaceMembership.objects.filter(workspace=workspace, user__is_active=True)
                  .values_list('user_id', flat=True))
    try:
        if action == 'save':
            row = _create_or_update(workspace, data, members)
            if isinstance(row, KeyResultMilestone) and data.get('id') is not None:
                _record_change(row, request.user)
            return JsonResponse({'ok': True, 'id': row.pk})
        if action == 'import':
            return JsonResponse({'ok': True, **_import(workspace, data, members)})
        if action == 'localize':
            return JsonResponse({'ok': True, **_localize_current(workspace, data.get('objectives'))})
        kind = data.get('kind')
        if kind not in ('objective', 'result', 'milestone'):
            raise OkrError('invalid_okr_kind')
        rows = _rows(workspace, kind, _identifier(data.get('parent_id')) if kind != 'objective' else None)
        if kind != 'milestone':
            rows = rows.exclude(status=WorkStatus.ARCHIVED)
        if action == 'milestone_progress' and kind == 'milestone':
            row = rows.select_for_update().filter(pk=_identifier(data.get('id'))).first()
            if not row:
                raise OkrError('okr_milestone_not_found', 404)
            _guard_pending(row)
            value, expected = data.get('progress_percent'), data.get('expected_progress')
            if type(value) is not int or not 0 <= value <= 100 or type(expected) is not int:
                raise OkrError('invalid_okr_milestone_progress')
            current = row.progress_percent if row.progress_percent is not None else int(row.completed) * 100
            if current not in (expected, value):
                raise OkrError('okr_milestone_progress_conflict', 409)
            row.progress_percent, row.completed = value, value == 100
            row.save(update_fields=['progress_percent', 'completed'])
            if value != current:
                _record_change(row, request.user)
            return JsonResponse({'ok': True, 'progress_percent': value, 'id': row.pk})
        if action in ('archive', 'remove'):
            row = rows.select_for_update(of=('self',)).filter(pk=_identifier(data.get('id'))).first()
            if row is None:
                raise OkrError('okr_not_found', 404)
            if action == 'remove' and kind == 'milestone':
                _guard_pending(row)
                row.delete()
            elif action == 'archive' and kind != 'milestone':
                row.status = WorkStatus.ARCHIVED
                row.save(update_fields=['status', 'updated_at'])
            else:
                raise OkrError('invalid_okr_action')
        elif action == 'move':
            item = _identifier(data.get('id'))
            direction = data.get('direction')
            if type(direction) is not int or direction not in (-1, 1):
                raise OkrError('invalid_okr_order')
            siblings = list(rows.select_for_update(of=('self',)).order_by('sort_order', 'pk'))
            positions = {row.pk: index for index, row in enumerate(siblings)}
            if item not in positions:
                raise OkrError('okr_not_found', 404)
            index = positions[item]
            neighbor = index + direction
            if 0 <= neighbor < len(siblings):
                siblings[index], siblings[neighbor] = siblings[neighbor], siblings[index]
                for index, row in enumerate(siblings, start=1):
                    row.sort_order = index * 100
                rows.bulk_update(siblings, ['sort_order'])
        else:
            raise OkrError('invalid_okr_action')
    except OkrError as exc:
        # Studio rolls back the outer transaction for any failed response.
        return error(exc.code, exc.status)
    return JsonResponse({'ok': True})


def _visible_link(link, project_ids, milestone_ids, task_ids, area_ids):
    if link.task_id in task_ids:
        return {'kind': 'task', 'taskId': str(link.task_id)}
    if link.area_id in area_ids:
        return {'kind': 'area', 'areaId': f'area-{link.area_id}'}
    if link.project_id in project_ids and (not link.milestone_id or link.milestone_id in milestone_ids):
        return {'kind': 'milestone' if link.milestone_id else 'project', 'projectId': str(link.project_id),
                'milestoneId': str(link.milestone_id or '')}
    return None


def studio_okr_state(workspace, trashed, project_ids, milestone_ids, task_ids, area_ids):
    results = KeyResult.objects.exclude(status=WorkStatus.ARCHIVED).exclude(pk__in=trashed['result'])
    results = results.order_by('sort_order', 'pk').prefetch_related('studio_checkins', 'studio_links', 'monthly_milestones')
    objectives = StrategicObjective.objects.filter(workspace=workspace).exclude(
        status=WorkStatus.ARCHIVED).exclude(pk__in=trashed['objective']).order_by('sort_order', 'pk')
    visible = list(objectives.prefetch_related(Prefetch('key_results', queryset=results, to_attr='active_results')))
    history = defaultdict(list)
    ids = [row.pk for obj in visible for kr in obj.active_results for row in kr.monthly_milestones.all()]
    for event in _events(ids):
        history[int(event.object_id)].append({
            **event.detail, 'id': event.pk, 'actor': event.actor_id, 'at': event.created_at,
        })
    return [
        {'id': obj.pk, 'code': obj.code, 'title': obj.title, 'description': obj.description,
         'quarter': obj.quarter, 'start_date': obj.start_date, 'due_date': obj.due_date, 'owner_id': obj.owner_id,
         'results': [
             {'id': kr.pk, 'code': kr.code, 'title': kr.title, 'description': kr.description,
              'target_text': kr.target_text, 'priority': kr.priority, 'metric_name': kr.metric_name,
              'unit': kr.unit, 'target': kr.target_value, 'due_date': kr.due_date,
              'current': kr.current_value, 'baseline': kr.baseline_value, 'owner_id': kr.owner_id,
              'monthly_milestones': [{'id': row.pk, 'month': row.month, 'title': row.title,
                                      'due_date': row.due_date, 'completed': row.completed, 'progress_percent': row.progress_percent,
                                      'reviews': history[row.pk]}
                                     for row in kr.monthly_milestones.all()],
              'checkins': [{'value': row.value, 'note': row.note, 'actor': row.actor_id, 'at': row.created_at}
                           for row in sorted(kr.studio_checkins.all(), key=lambda row: row.pk)],
              'links': [visible for link in kr.studio_links.all()
                        if (visible := _visible_link(link, project_ids, milestone_ids, task_ids, area_ids))]}
             for kr in obj.active_results]}
        for obj in visible
    ]
