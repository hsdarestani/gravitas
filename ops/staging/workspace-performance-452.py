"""Measure Workspace V2 task operations in the dedicated staging fixture."""
import json
import math
import os
import statistics
import sys
import time
import uuid
from datetime import date
from http.cookiejar import CookieJar
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import HTTPCookieProcessor, Request, build_opener

from smoke import NoRedirect, ORIGIN

TASKS = '/api/workspace-v2/tasks/'
STATE = '/api/workspace-v2/state/'
cookies = CookieJar()
client = build_opener(NoRedirect(), HTTPCookieProcessor(cookies))
timings = {}


def call(path, *, method='GET', data=None, expected=200, metric=None):
    headers = {'Accept': 'application/json'}
    if method != 'GET':
        headers.update({
            'Origin': ORIGIN, 'Referer': ORIGIN + '/workspace-v2',
            'Content-Type': 'application/json',
            'X-CSRFToken': next(cookie.value for cookie in cookies
                               if cookie.name == 'gravitas_staging_csrftoken'),
        })
    request = Request(ORIGIN + path, json.dumps(data).encode() if data is not None else None,
                      headers, method=method)
    start = time.perf_counter()
    try:
        response = client.open(request, timeout=20)
    except HTTPError as error:
        response = error
    with response:
        raw = response.read()
        elapsed = (time.perf_counter() - start) * 1000
        expected_codes = expected if isinstance(expected, tuple) else (expected,)
        if response.code not in expected_codes:
            raise RuntimeError(f'{method} {path} returned {response.code}, expected {expected}')
        if metric is not None:
            timings.setdefault(metric, []).append({
                'ms': round(elapsed, 1),
                'bytes': len(raw),
                'server_timing': response.headers.get('Server-Timing'),
            })
        return json.loads(raw)


def print_timings():
    results = {}
    for name, rows in timings.items():
        durations = sorted(row['ms'] for row in rows)
        summary = {
            'n': len(durations), 'p50_ms': statistics.median(durations),
            'p95_ms': durations[math.ceil(0.95 * len(durations)) - 1],
            'p99_ms': durations[math.ceil(0.99 * len(durations)) - 1],
            'max_ms': durations[-1],
            'samples': rows,
        }
        results[name] = summary
        print(json.dumps({name: summary}), flush=True)
    return results


def fixture(state, prepare=False):
    owner = state['actor']['id']
    area_name = f'QA #452 · Managed staging ({owner})'
    title = f'QA #452 · Managed performance ({owner})'
    area = next((entry for entry in state['areas'] if entry['name'] == area_name), None)
    if area is None and prepare:
        created = call('/api/workspace-v2/areas/', method='POST', expected=201, data={
            'action': 'area', 'title': area_name, 'owner_id': owner,
        })
        area = {'id': created['id'], 'owner_id': owner}
    assert area and area['owner_id'] == owner, 'The staging owner must own the synthetic work area'
    project = next((entry for entry in state['projects'] if entry['title'] == title), None)
    if project is None and prepare:
        created = call('/api/workspace-v2/projects/', method='POST', expected=201, data={
            'action': 'create', 'title': title, 'owner_id': owner, 'process_id': area['id'],
            'start_date': date.today().isoformat(), 'description': 'Synthetic staging acceptance for Task #452.',
        })
        project = next(entry for entry in call(STATE)['projects'] if entry['id'] == created['id'])
    assert (project and project['owner_id'] == owner and project['process_id'] == area['id']
            and project['id'] != 21 and project['can_edit'] and not project['archived']), 'Invalid #452 QA project'
    return project['id'], area['id']


def measure_work_area(run):
    area_id = 13
    name = 'QA 471 · Candidate save 20'
    prefix = f'QA 471 API {run} '
    path = f'/api/workspace-v2/areas/{area_id}/'

    def read_area():
        state = call(STATE)
        assert any(row['id'] == 29 and row['process_id'] == area_id
                   and row['title'] == 'QA 473 · Synthetic Notes benchmark'
                   for row in state['projects']), 'The Work Area QA fixture moved'
        return next(row for row in state['areas'] if row['id'] == area_id)

    def save(title, expected, metric=None):
        return call(path, method='PATCH', metric=metric, data={
            'action': 'area', 'title': title, 'owner_id': None,
            'expected_updated_at': expected,
        })['area']

    area = read_area()
    assert area['name'] == name and area['owner_id'] is None, 'The Work Area QA fixture changed'
    try:
        for index in range(20):
            title = prefix + str(index + 1)
            latest = save(title, area['updated_at'], 'work_area_save')
            assert (latest['id'], latest['name'], latest['owner_id']) == (area_id, title, None)
            if index == 0:
                assert save(title, area['updated_at'], 'work_area_same_value_retry') == latest
                stale = call(path, method='PATCH', expected=409, metric='work_area_stale_rejection',
                             data={'action': 'area', 'title': prefix + 'stale',
                                   'owner_id': None, 'expected_updated_at': area['updated_at']})
                assert stale['error'] == 'work_area_changed_elsewhere'
            area = latest
        committed = read_area()
        assert (committed['name'], committed['updated_at']) == (area['name'], area['updated_at'])
    finally:
        current = read_area()
        if current['name'].startswith(prefix) and current['owner_id'] is None:
            save(name, current['updated_at'])
        restored = read_area()
        assert restored['name'] == name and restored['owner_id'] is None, 'QA fixture restoration unconfirmed'



def measure_project_notes(run):
    initial = call(STATE)
    project_id, area_id = fixture(initial)
    fixture_project = next(row for row in initial['projects'] if row['id'] == project_id)
    prefix = f'QA483-Notes-{run}-'
    assert fixture_project['process_id'] == area_id
    assert not any(note['body'].startswith(prefix) for note in fixture_project['notes'])
    endpoint = f'/api/workspace-v2/projects/{project_id}/notes/'
    expected_notes = {}
    parent = None
    for index in range(20):
        data = {
            'body': f'{prefix}{index + 1}',
            'client_id': str(uuid.uuid5(uuid.NAMESPACE_URL, f'{ORIGIN}/qa483/{run}/{index}')),
            'parent_id': parent if index else None,
        }
        result = call(endpoint, method='POST', expected=201, metric='project_note_save', data=data)
        print(json.dumps({'qa_run': run, 'qa_project_note': result['id'], 'project': project_id,
                          'client_id': data['client_id']}), flush=True)
        note = result['note']
        assert note['id'] == str(result['id']) and note['body'] == data['body']
        assert note['parentId'] == (str(parent) if parent else None)
        assert note['id'] not in expected_notes
        expected_notes[note['id']] = (note['body'], note['parentId'])
        if index == 0:
            parent = result['id']
            assert call(endpoint, method='POST', data=data, metric='project_note_same_key_retry')['note'] == note
            conflict = call(endpoint, method='POST', expected=409, data={**data, 'body': f'{prefix}conflict'})
            assert conflict['error'] == 'note_retry_conflict'
    saved = next(row for row in call(STATE)['projects'] if row['id'] == project_id)['notes']
    matching = [note for note in saved if note['body'].startswith(prefix)]
    assert len(matching) == len(expected_notes), 'Project Notes read-back lost or duplicated fixture notes'
    assert {note['id']: (note['body'], note['parentId']) for note in matching} == expected_notes
    print(json.dumps({'project_notes_fixture': project_id, 'persisted': len(matching)}), flush=True)

def main():
    prepare = '--prepare-fixture' in sys.argv
    baseline = '--baseline' in sys.argv
    call('/api/auth/csrf/')
    assert call('/api/auth/login/', method='POST', data={
        'email': os.environ['STAGE_OWNER_EMAIL'], 'password': os.environ['STAGE_OWNER_PASSWORD'],
        'keep': False,
    })['ok']
    try:
        release = call('/api/staging/release/')
        expected_sha = os.environ.get('STAGE_EXPECTED_REVISION') or os.environ['EXPECTED_SHA']
        assert release['environment'] == 'staging' and release['revision'] == expected_sha
        run = '-'.join((os.environ['GITHUB_RUN_ID'], os.environ['GITHUB_RUN_ATTEMPT'], expected_sha[:7]))
        if os.environ.get('STAGE_BENCHMARK') == 'workspace-startup':
            for _ in range(10):
                assert call(STATE, metric='workspace_state')['ok']
            print_timings()
            return
        if os.environ.get('STAGE_BENCHMARK') in ('workspace-area-471', 'workspace-saves'):
            measure_work_area(run)
            if os.environ.get('STAGE_BENCHMARK') == 'workspace-saves':
                measure_project_notes(run)
            print_timings()
            return
        state = call(STATE, metric=None if prepare else 'workspace_state')
        project, area = fixture(state, prepare)
        if prepare:
            with open(os.environ['GITHUB_ENV'], 'a', encoding='utf-8') as env:
                env.write(f'STAGE_QA_PROJECT_ID={project}\nSTAGE_QA_AREA_ID={area}\n')
            print(json.dumps({'qa_project': project, 'qa_area': area}), flush=True)
            return
        assert project == int(os.environ['STAGE_QA_PROJECT_ID'])
        marker = f'QA452-API-{run}-'
        assert not any(row['title'].startswith(marker) for row in state['tasks'])
        ids = set()
        for index in range(10):
            payload = {
                'title': marker + str(index + 1), 'project_id': project,
                'owner_id': state['actor']['id'],
                'priority': 'p2', 'status': 'ready', 'duration_days': index % 4 + 1,
                'checklist': ['Verify fixture', 'Review log'][:index % 3],
                'definition_of_done': ['Fixture persists', 'Native copy exists'][index % 2],
                'client_create_id': str(uuid.uuid5(uuid.NAMESPACE_URL, f'{ORIGIN}/qa452/{run}/{index}')),
            }
            data = call(TASKS, method='POST', data=payload, expected=201, metric='task_create')
            task_id = data['id']
            print(json.dumps({'qa_run': run, 'qa_task': task_id, 'project': project,
                              'client_id': payload['client_create_id']}), flush=True)
            assert data['canonical_sync'] == 'pending' and data['task']['title'] == payload['title']
            assert task_id not in ids
            ids.add(task_id)
            duplicate = call(TASKS, method='POST', data=payload, metric='same_key_retry')
            assert duplicate['id'] == task_id and duplicate['replayed'] is True
            if index == 0:
                conflict = call(TASKS, method='POST', expected=409,
                                data={**payload, 'description': 'Deliberately changed replay'})
                assert conflict['error'] == 'creation_request_payload_mismatch'
            expected_at = data['task']['updated_at']
            updated = call(f'{TASKS}{task_id}/', method='PATCH', metric='task_edit',
                           data={'description': 'Persisted synthetic edit', 'expected_updated_at': expected_at})
            assert updated['id'] == task_id and updated['canonical_sync'] == 'pending'
            if index == 0:
                stale = call(f'{TASKS}{task_id}/', method='PATCH', expected=409,
                             data={'description': 'Stale synthetic edit', 'expected_updated_at': expected_at})
                assert stale['error'] == 'task_changed_elsewhere'

        after = [row for row in call(STATE, metric='workspace_state')['tasks']
                 if row['project_id'] == project and row['title'].startswith(marker)]
        assert len(after) == 10 and {row['id'] for row in after} == ids
        assert all(row['description'] == 'Persisted synthetic edit' for row in after)
        print(json.dumps({'revision': release['revision'], 'project': project,
                          'persisted_ids': sorted(ids), 'replays': 10, 'duplicates': 0}), flush=True)
        results = print_timings()
        if baseline:
            return

        root = f'/api/platform/projects/{project}/structure/?path='
        folder = '02_Working/Research/tasks'
        expected = {f'OperatingTask-{task_id}' for task_id in ids}
        deadline = time.monotonic() + 240
        seen = set()
        pending = {}
        while time.monotonic() < deadline:
            listing = call(root + quote(folder, safe=''), expected=(200, 409))
            if listing.get('error') == 'studio_project_storage_pending':
                time.sleep(12)
                continue
            seen = {row['name'] for row in listing['items']} & expected
            if seen == expected:
                pending = {}
                for task_id in sorted(ids):
                    row = call(f'/api/operating/task-board/{task_id}/')['task']
                    assert row['description'] == 'Persisted synthetic edit'
                    if row['canonical_sync'] is not None:
                        pending[task_id] = row['canonical_sync']
                if not pending:
                    break
            time.sleep(12)
        print(json.dumps({'native_folders': len(seen), 'expected': len(expected)}), flush=True)
        print(json.dumps({'pending_canonical_sync': pending}), flush=True)
        assert seen == expected and not pending, 'The native export did not finish in the observation window'
        for metric in ('task_create', 'task_edit'):
            assert results[metric]['p95_ms'] <= 500, f'{metric} exceeds 500 ms p95'
            assert results[metric]['p99_ms'] <= 1000, f'{metric} exceeds 1 second p99'
    finally:
        call('/api/auth/logout/', method='POST', data={})


if __name__ == '__main__':
    main()
