"""Preview and import bounded meeting files into the existing Workspace calendar."""

import csv
import io
import json
import re
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from itertools import islice
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile, ZipFile
from zoneinfo import ZoneInfo

from django.http import JsonResponse
from django.views.decorators.http import require_POST
from icalendar import Calendar
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from . import operating_api
from .models import Workspace, WorkspaceMembership, WorkspaceStudioMeetingDetails, WorkspaceStudioMeetingSeries
from .operating_models import OperatingMeeting, OperatingProcess
from .platform_access import can_view
from .layer_access import record_activity
from .workspace_studio_api import _new_meeting_agenda_item, _projects_for_workspace, studio_access
from .workspace_studio_projects import meeting_visible_reference


MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 100
MAX_COLUMNS = 64
LOCAL_ZONE = ZoneInfo('Asia/Tehran')
FIELDS = {
    'title': ('title', 'subject', 'summary', 'meeting_title', 'meeting_name'),
    'date': ('date', 'meeting_date', 'start_date'),
    'start': ('start', 'start_time', 'time', 'dtstart'),
    'end': ('end', 'end_time', 'dtend'),
    'duration': ('duration', 'duration_minutes'),
    'organizer': ('organizer', 'owner', 'owner_id', 'host'),
    'participants': ('participants', 'attendees', 'participant_ids'),
    'agenda': ('agenda', 'agenda_items'),
    'notes': ('notes', 'description'),
    'decisions': ('decisions', 'outcomes'),
    'actions': ('actions', 'action_items', 'followups'),
    'area': ('area', 'work_area', 'area_id', 'process_id'),
    'project': ('project', 'project_id'),
    'workflow': ('workflow', 'workflow_id'),
    'recurrence': ('recurrence', 'repeat', 'rrule'),
    'repeat_end': ('repeat_end', 'until'),
}


def _problem(message, status=400):
    return JsonResponse({'ok': False, 'error': 'meeting_import_invalid', 'message': message}, status=status)


def _key(value):
    return re.sub(r'[^\w]+', '_', str(value).strip().casefold()).strip('_')


def _text(value):
    return str(value).strip() if value is not None else ''


def _table(rows):
    headers = [_text(value) for value in next(rows, ())]
    if not headers or len(headers) > MAX_COLUMNS or '' in headers or len(set(headers)) != len(headers):
        raise ValueError('Use a first row with unique column names and at most 64 columns.')
    result = []
    for row in rows:
        if not any(_text(value) for value in row):
            continue
        if len(row) > len(headers) and any(_text(value) for value in row[len(headers):]):
            raise ValueError('A meeting row has more cells than the header. Check its delimiter or quoting.')
        result.append(dict(zip(headers, row)))
        if len(result) > MAX_ROWS:
            break
    return headers, result


def _ics_rule(event, start):
    rule = event.get('RRULE')
    if event.get('RECURRENCE-ID') or event.get('EXDATE') or event.get('RDATE'):
        return 'unsupported exceptions', None
    if not rule:
        return '', None
    days = ['MO', 'TU', 'WE', 'TH', 'FR', 'SA', 'SU']
    if (set(rule) - {'FREQ', 'INTERVAL', 'UNTIL', 'COUNT', 'BYDAY', 'WKST'}
            or rule.get('FREQ') != ['WEEKLY'] or rule.get('INTERVAL', [1]) != [1]
            or rule.get('BYDAY', [days[start.weekday()]]) != [days[start.weekday()]]):
        return 'unsupported recurrence', None
    until = rule.get('UNTIL', [None])[0]
    if until is None and rule.get('COUNT'):
        count = int(rule['COUNT'][0])
        if not 1 <= count <= 520:
            return 'unsupported recurrence count', None
        until = start + timedelta(weeks=count - 1)
    if isinstance(until, datetime):
        until = _local(until).date()
    return 'weekly', until


def _ics_rows(raw):
    result = []
    for event in islice((item for item in Calendar.from_ical(raw).walk() if item.name == 'VEVENT'), MAX_ROWS + 1):
        start = event.decoded('DTSTART', None)
        stop = event.decoded('DTEND', None)
        recurrence, until = _ics_rule(event, start) if isinstance(start, date) else ('', None)
        attendees = event.get('ATTENDEE', [])
        duration = event.decoded('DURATION', None)
        result.append({
            'title': _text(event.get('SUMMARY')), 'start': start, 'end': stop,
            'duration': duration.total_seconds() // 60 if isinstance(duration, timedelta) else None,
            'organizer': _text(event.get('ORGANIZER')),
            'participants': attendees if isinstance(attendees, list) else [attendees],
            'notes': _text(event.get('DESCRIPTION')), 'recurrence': recurrence, 'repeat_end': until,
        })
    return list(FIELDS), result


def _read(raw, file_format):
    if file_format == 'ics':
        return _ics_rows(raw)
    if file_format == 'xlsx':
        with ZipFile(io.BytesIO(raw)) as archive:
            entries = archive.infolist()
            if len(entries) > 256 or sum(item.file_size for item in entries) > 15 * MAX_BYTES:
                raise ValueError('The expanded spreadsheet is too large.')
        book = load_workbook(io.BytesIO(raw), read_only=True, data_only=True, keep_links=False)
        try:
            sheet = book.active
            if sheet.max_column and sheet.max_column > MAX_COLUMNS:
                raise ValueError('The first sheet can contain at most 64 columns.')
            if sheet.max_row and sheet.max_row > MAX_ROWS + 1:
                raise ValueError('The first sheet can contain at most 100 meetings.')
            if not sheet.max_row or not sheet.max_column:
                sheet.calculate_dimension(force=True)
            return _table(islice(sheet.iter_rows(max_col=sheet.max_column, values_only=True), MAX_ROWS + 2))
        finally:
            book.close()
    source = raw.decode('utf-8-sig').strip()
    if file_format == 'auto':
        file_format = 'ics' if source.upper().startswith('BEGIN:VCALENDAR') else 'json' if source.startswith(('[', '{')) else 'csv'
    if file_format == 'ics':
        return _ics_rows(raw)
    if file_format == 'json':
        rows = json.loads(source)
        if isinstance(rows, dict):
            rows = rows.get('meetings', [rows])
        if not isinstance(rows, list) or len(rows) > MAX_ROWS or any(not isinstance(row, dict) for row in rows):
            raise ValueError('Use a JSON array with up to 100 meeting objects.')
        columns = list(dict.fromkeys(column for row in rows for column in row))
        if len(columns) > MAX_COLUMNS:
            raise ValueError('Use at most 64 source fields.')
        return columns, rows
    first_line = source.splitlines()[0] if source else ''
    delimiter = max((',', ';', '\t'), key=lambda char: first_line.count(char))
    return _table(csv.reader(io.StringIO(source, newline=''), delimiter=delimiter, strict=True))


def _local(value):
    return value.astimezone(LOCAL_ZONE) if value.tzinfo else value.replace(tzinfo=LOCAL_ZONE)


def _date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(_text(value))


def _time(value, day=None):
    if isinstance(value, datetime):
        return _local(value)
    if isinstance(value, str) and ('T' in value or re.match(r'^\d{4}-\d{2}-\d{2} ', value)):
        return _local(datetime.fromisoformat(value.replace('Z', '+00:00')))
    if day is None or isinstance(value, date):
        raise ValueError('Use a timed event with an ISO date and a start time.')
    return _local(datetime.combine(day, value if isinstance(value, time) else time.fromisoformat(_text(value))))


def _schedule(row):
    day = _date(row['date']) if _text(row['date']) else None
    start = _time(row['start'], day)
    stop = _time(row['end'], start.date()) if _text(row['end']) else None
    if stop:
        duration = (stop - start).total_seconds() / 60
    elif _text(row['duration']):
        duration = float(row['duration'])
    else:
        duration = 60
    if not 1 <= duration <= 1440 or duration != int(duration):
        raise ValueError('Use a whole-minute duration between 1 and 1440 minutes.')
    return start, int(duration)


def _items(value, separator):
    values = value if isinstance(value, list) else re.split(separator, _text(value))
    return list(dict.fromkeys(_text(item) for item in values if _text(item)))


def _lookup(rows, keys):
    matches = defaultdict(set)
    for item in rows:
        for value in keys(item):
            if value:
                matches[_text(value).casefold()].add(item.pk)
    return matches


def _resolve(index, value):
    matches = index[_text(value).casefold().removeprefix('mailto:')]
    return next(iter(matches)) if len(matches) == 1 else None


def _meeting_identity(title, start, owner_id):
    return (' '.join(title.casefold().split()), start, owner_id)


def _prepare_rows(rows, mapping, workspace, actor):
    people = [item.user for item in WorkspaceMembership.objects.filter(workspace=workspace, user__is_active=True)
              .select_related('user')]
    members = _lookup(people, lambda user: (user.pk, user.email, user.get_username(), user.get_full_name()))
    areas = _lookup(OperatingProcess.objects.filter(workspace=workspace), lambda item: (item.pk, item.name, f'area-{item.pk}'))
    projects = _lookup((item for item in _projects_for_workspace(workspace) if can_view(actor, item)),
                       lambda item: (item.pk, item.title)) if {'project', 'workflow'} & mapping.keys() else None
    prepared = []
    for index, raw in enumerate(rows, start=1):
        row = {field: raw.get(mapping.get(field)) for field in FIELDS}
        title = _text(row['title'])
        preview = {'row': index, 'title': title[:220], 'warnings': []}
        try:
            if not title or len(title) > 220:
                raise ValueError('Provide a meeting title of 1–220 characters.')
            try:
                start, duration = _schedule(row)
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError('Check the date, start time, end time and duration.') from exc
            owner = _resolve(members, row['organizer']) if _text(row['organizer']) else actor.pk
            if not owner:
                raise ValueError('The organizer must identify one active workspace member.')
            participants = []
            for name in _items(row['participants'], r'[;,\n]'):
                member = _resolve(members, name)
                if member and member != owner:
                    participants.append(member)
                elif not member:
                    preview['warnings'].append(f'Participant skipped: {name[:120]}')
            if len(participants) > 250:
                raise ValueError('A meeting can contain up to 250 participants.')
            agenda = _items(row['agenda'], r'[;\n]')
            if len(agenda) > 100 or any(len(item) > 160 for item in agenda):
                raise ValueError('Use at most 100 agenda items of 160 characters each.')
            notes, decisions = _text(row['notes']), _text(row['decisions'])
            followups, action_text = [], []
            for item in _items(row['actions'], r'[;\n]'):
                if re.fullmatch(r'(?:task:)?[1-9]\d{0,17}', item):
                    ref = 'task:' + item.rsplit(':', 1)[-1]
                    if not meeting_visible_reference(workspace, actor, ref):
                        raise ValueError('A follow-up task is unavailable in this workspace.')
                    followups.append(ref)
                else:
                    action_text.append(item)
            if action_text:
                notes = '\n\n'.join(filter(None, (notes, 'Action items\n' + '\n'.join(f'- {item}' for item in action_text))))
                preview['warnings'].append('Text action items will be kept in the report. Task IDs link existing tasks.')
            if len(notes) > 10000 or len(decisions) > 10000 or len(followups) > 120:
                raise ValueError('The meeting report or follow-up list exceeds the workspace limit.')
            process_id = _resolve(areas, row['area']) if _text(row['area']) else None
            if _text(row['area']) and not process_id:
                raise ValueError('The work area is unavailable or ambiguous.')
            refs = []
            for field in ('project', 'workflow'):
                if _text(row[field]):
                    project_id = _resolve(projects, row[field])
                    if not project_id:
                        raise ValueError('The project or workflow is unavailable or ambiguous.')
                    refs.append(f'workflow:{project_id}')
            recurrence = _key(row['recurrence'] or '')
            if recurrence not in ('', 'none', 'weekly', 'every_week'):
                raise ValueError('Only weekly recurrence is supported. Import other events as separate sessions.')
            until = _date(row['repeat_end']) if _text(row['repeat_end']) else None
            if until and (until < start.date() or not recurrence or recurrence == 'none'):
                raise ValueError('The repeat end requires a weekly series and cannot precede the start.')
            preview.update(date=start.date().isoformat(), time=start.strftime('%H:%M'), duration=duration,
                           participants=len(set(participants)), recurrence=recurrence in ('weekly', 'every_week'))
            prepared.append((preview, {'title': title, 'scheduled_for': start, 'duration_minutes': duration,
                'owner_id': owner, 'process_id': process_id, 'notes': notes, 'decisions': decisions,
                'participant_ids': list(dict.fromkeys(participants)), 'agenda': agenda, 'refs': list(dict.fromkeys(refs)),
                'followups': list(dict.fromkeys(followups)), 'weekly': preview['recurrence'], 'until': until}))
        except (ValueError, TypeError, OverflowError) as exc:
            preview.update(status='invalid', error=str(exc))
            prepared.append((preview, None))
    return prepared


def _skip_duplicates(prepared, workspace):
    starts = {row['scheduled_for'] for _, row in prepared if row}
    existing = {_meeting_identity(title, start, owner) for title, start, owner in
                OperatingMeeting.objects.filter(workspace=workspace, scheduled_for__in=starts)
                .values_list('title', 'scheduled_for', 'owner_id')}
    for preview, row in prepared:
        if row:
            identity = _meeting_identity(row['title'], row['scheduled_for'], row['owner_id'])
            preview['status'] = 'duplicate' if identity in existing else 'ready'
            existing.add(identity)


def _create(row, workspace, actor):
    meeting = OperatingMeeting.objects.create(
        workspace=workspace, kind=OperatingMeeting.Kind.WEEKLY,
        **{key: row[key] for key in ('title', 'scheduled_for', 'duration_minutes', 'owner_id', 'process_id', 'notes', 'decisions')},
    )
    agenda = [_new_meeting_agenda_item(title, actor) for title in row['agenda']]
    details = WorkspaceStudioMeetingDetails(meeting=meeting, participant_ids=row['participant_ids'], agenda=agenda,
                                          references=row['refs'], followups=row['followups'])
    if row['weekly']:
        start = meeting.scheduled_for
        end = start + timedelta(minutes=meeting.duration_minutes)
        if end.date() != start.date():
            end = None
        details.series = WorkspaceStudioMeetingSeries.objects.create(
            first=meeting, start=start.date(), end=row['until'],
            defaults={'title': meeting.title, 'time': start.strftime('%H:%M'), 'end': end.strftime('%H:%M') if end else '',
                      'owner': str(meeting.owner_id), 'duration': meeting.duration_minutes, 'agenda': row['agenda'],
                      'agenda_authors': {item['text']: {key: item[key] for key in ('author_id', 'author_name', 'created_at') if key in item}
                                         for item in agenda},
                      'participant_ids': row['participant_ids'], 'refs': row['refs']},
        )
        details.slot = start.date()
    details.save()
    record_activity(layer='core', action='studio.meeting_imported', actor=actor, object_type='operating_meeting',
                    object_id=meeting.pk, detail={'workspace_id': workspace.pk})
    return f'weekly:{details.series_id}:{details.slot}' if details.series_id else str(meeting.pk)


@require_POST
@studio_access
def studio_meeting_import(request, workspace):
    if not operating_api._editable(request, workspace):
        return _problem('Workspace edit access is required.', 403)
    upload = request.FILES.get('source')
    if upload and upload.size > MAX_BYTES:
        return _problem('Choose a file up to 2 MB.')
    raw = upload.read() if upload else request.POST.get('pasted', '').encode()
    if not raw or len(raw) > MAX_BYTES:
        return _problem('Provide a file or pasted meetings up to 2 MB.')
    file_format = upload.name.rsplit('.', 1)[-1].lower() if upload else 'auto'
    if file_format not in {'csv', 'xlsx', 'ics', 'json', 'auto'}:
        return _problem('Choose CSV, XLSX, ICS or JSON.')
    mode = request.POST.get('mode')
    if mode not in {'columns', 'preview', 'import'}:
        return _problem('Choose an import step.')
    try:
        columns, rows = _read(raw, file_format)
    except (ValueError, TypeError, KeyError, OverflowError, csv.Error, BadZipFile, InvalidFileException, OSError, ParseError):
        return _problem('The source could not be read. Check the file format and values.')
    if not rows or len(rows) > MAX_ROWS:
        return _problem('Include between 1 and 100 meetings.')
    if mode == 'columns':
        names = {_key(column): column for column in columns}
        proposed = {field: next((names[alias] for alias in aliases if alias in names), '')
                    for field, aliases in FIELDS.items()}
        return JsonResponse({'ok': True, 'columns': columns, 'mapping': proposed, 'count': len(rows)})
    try:
        mapping = json.loads(request.POST.get('mapping', ''))
    except (ValueError, TypeError):
        return _problem('Review the field mapping.')
    if (not isinstance(mapping, dict) or set(mapping) - FIELDS.keys()
            or any(not isinstance(column, str) or column not in columns for column in mapping.values())
            or not {'title', 'start'} <= mapping.keys()):
        return _problem('Map a source column to both meeting title and start.')
    if mode == 'import':
        # Serialize imports for this workspace while rechecking duplicates at commit.
        Workspace.objects.select_for_update().get(pk=workspace.pk)
    prepared = _prepare_rows(rows, mapping, workspace, request.user)
    _skip_duplicates(prepared, workspace)
    if mode == 'preview':
        return JsonResponse({'ok': True, 'rows': [preview for preview, _ in prepared]})
    created = [_create(row, workspace, request.user) for preview, row in prepared if preview['status'] == 'ready']
    return JsonResponse({'ok': True, 'created': created, 'rows': [preview for preview, _ in prepared]}, status=201)
