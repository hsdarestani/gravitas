"""Measure Workspace V2 task operations in the dedicated staging fixture."""
import json
import math
import os
import statistics
import time
import uuid
from http.cookiejar import CookieJar
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import HTTPCookieProcessor, Request, build_opener

from smoke import NoRedirect, ORIGIN

PROJECT = 26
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
        if response.code != expected:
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
            'samples': rows,
        }
        results[name] = summary
        print(json.dumps({name: summary}), flush=True)
    return results


def main():
    call('/api/auth/csrf/')
    assert call('/api/auth/login/', method='POST', data={
        'email': os.environ['STAGE_OWNER_EMAIL'], 'password': os.environ['STAGE_OWNER_PASSWORD'],
        'keep': False,
    })['ok']
    try:
        release = call('/api/staging/release/')
        expected_sha = os.environ.get('STAGE_EXPECTED_REVISION') or os.environ['EXPECTED_SHA']
        assert release['environment'] == 'staging' and release['revision'] == expected_sha
        state = call(STATE, metric='workspace_state')
        project = next(project for project in state['projects'] if project['id'] == PROJECT)
        assert project['title'].startswith('QA #452 · f82c2bb performance')
        run = os.environ['GITHUB_RUN_ID'] + '-' + os.environ['GITHUB_RUN_ATTEMPT']
        marker = f'QA452-API-{run}-'
        assert not any(row['title'].startswith(marker) for row in state['tasks'])
        ids = set()
        for index in range(10):
            payload = {
                'title': marker + str(index + 1), 'project_id': PROJECT,
                'owner_id': [state['actor']['id'], project['owner_id']][index % 2],
                'priority': 'p2', 'status': 'ready', 'duration_days': index % 4 + 1,
                'checklist': ['Verify fixture', 'Review log'][:index % 3],
                'definition_of_done': ['Fixture persists', 'Native copy exists'][index % 2],
                'client_create_id': str(uuid.uuid5(uuid.NAMESPACE_URL, f'{ORIGIN}/qa452/{run}/{index}')),
            }
            data = call(TASKS, method='POST', data=payload, expected=201, metric='task_create')
            task_id = data['id']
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
                 if row['project_id'] == PROJECT and row['title'].startswith(marker)]
        assert len(after) == 10 and {row['id'] for row in after} == ids
        assert all(row['description'] == 'Persisted synthetic edit' for row in after)
        print(json.dumps({'revision': release['revision'], 'project': PROJECT,
                          'persisted_ids': sorted(ids), 'replays': 10, 'duplicates': 0}), flush=True)
        results = print_timings()

        root = f'/api/platform/projects/{PROJECT}/structure/?path='
        folder = '02_Working/Research/tasks'
        expected = {f'OperatingTask-{task_id}' for task_id in ids}
        deadline = time.monotonic() + 240
        seen = set()
        pending = {}
        while time.monotonic() < deadline:
            listing = call(root + quote(folder, safe=''))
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
