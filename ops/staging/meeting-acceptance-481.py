"""Authenticated acceptance for the isolated Workspace Meeting link release."""
from datetime import datetime
from http.cookiejar import CookieJar
import json
import os
from time import perf_counter
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener
from uuid import uuid4
from zoneinfo import ZoneInfo

from smoke import NoRedirect, ORIGIN

EXPECTED = '496c261bcbbcf231d7505870bfd979b5b659792a'
WORKSPACE = '/api/workspace-v2/'
FIXTURE_PROJECT = 27


class Session:
    def __init__(self):
        self.cookies = CookieJar()
        self.client = build_opener(NoRedirect(), HTTPCookieProcessor(self.cookies))
        self.call('/api/auth/csrf/')
        result = self.call('/api/auth/login/', 'POST', {
            'email': os.environ['STAGE_OWNER_EMAIL'],
            'password': os.environ['STAGE_OWNER_PASSWORD'],
            'keep': False,
        })
        assert result.get('ok'), 'Staging sign-in failed'
        assert any(cookie.name == 'gravitas_staging_sessionid' and cookie.secure and not cookie.domain_specified
                   for cookie in self.cookies), 'Invalid staging session scope'
        assert self.call('/api/staging/release/')['revision'] == EXPECTED, 'Unexpected live staging revision'

    def call(self, path, method='GET', payload=None, *, status=200):
        assert path.startswith('/') and not path.startswith('//'), 'Invalid staging path'
        headers = {}
        if method != 'GET':
            headers = {'Origin': ORIGIN, 'Referer': ORIGIN + '/workspace-v2',
                       'X-CSRFToken': next(cookie.value for cookie in self.cookies
                                          if cookie.name == 'gravitas_staging_csrftoken'),
                       'Content-Type': 'application/json'}
        request = Request(ORIGIN + path, data=json.dumps(payload).encode() if payload is not None else None,
                          headers=headers, method=method)
        try:
            response = self.client.open(request, timeout=20)
        except HTTPError as exc:
            if exc.code != status:
                raise RuntimeError(f'{method} staging request unexpectedly returned {exc.code}') from None
            response = exc
        with response:
            assert response.status == status, 'Unexpected status from staging'
            data = response.read()
            return json.loads(data) if data and response.headers.get_content_type() == 'application/json' else {}


def main():
    assert os.environ['STAGE_EXPECTED_REVISION'] == EXPECTED, 'Wrong acceptance revision'
    editor, concurrent = Session(), Session()
    state = editor.call(WORKSPACE + 'state/')
    owner_id = state['actor']['id']
    project = next((p for p in state['projects'] if p['id'] == FIXTURE_PROJECT), None)
    assert project and project['title'] == f"QA #452 · Managed performance ({project['owner_id']})", 'QA project not visible'
    tasks = {row['id']: row for row in state['tasks'] if row['project_id'] == FIXTURE_PROJECT
             and row['id'] in (169, 170, 171) and row['title'].startswith('QA452-API-48121788621-')}
    assert set(tasks) == {169, 170, 171}, 'Expected isolated QA tasks are unavailable'
    day = datetime.now(ZoneInfo('Asia/Tehran')).date().isoformat()
    title = 'QA #481 · synthetic ' + uuid4().hex
    fields = {'title': title, 'date': day, 'time': '14:15', 'owner_id': owner_id}
    created = editor.call(WORKSPACE + 'meetings/', 'POST', {
        **fields, 'repeat': 'weekly', 'agenda': ['Synthetic agenda'], 'refs': ['task:169'],
    }, status=201)
    identity = created['meeting']['id']
    key = created['studio_id']
    path = WORKSPACE + f'meetings/{key}/'
    try:
        for section in ('refs', 'followups'):
            request = {'append_task_reference': {'section': section, 'task_id': 170}}
            for _ in range(2):
                assert concurrent.call(path, 'PATCH', request)['ok']
        start = perf_counter()
        assert editor.call(path, 'PATCH', {
            **fields, 'agenda': [{'text': 'Synthetic agenda', 'previous': 'Synthetic agenda'}],
            'agenda_original': ['Synthetic agenda'], 'notes': 'Synthetic committed report',
            'refs_original': ['task:169'], 'refs': ['task:171'],
            'followups_original': [], 'followups': [],
        })['ok']
        save_ms = round((perf_counter() - start) * 1000)
        readback = concurrent.call(WORKSPACE + 'state/')
        row = next(item for item in readback['meetings'] if item['id'] == key)
        assert row['notes'] == 'Synthetic committed report' and row['agenda'][0]['text'] == 'Synthetic agenda'
        assert set(row['refs']) == {'task:170', 'task:171'} and row['followups'] == ['task:170']
        assert row['seriesId'] and any(series['id'] == row['seriesId'] for series in readback['meeting_series'])
        print(json.dumps({'meeting_link_preservation': True, 'same_link_retry': True,
                          'intentional_add_and_remove': True, 'agenda_report_readback': True,
                          'weekly_series_readback': True, 'http_save_ms': save_ms}))
    finally:
        if editor.call('/api/staging/release/')['revision'] != EXPECTED:
            raise RuntimeError('Staging revision changed before synthetic cleanup')
        current = editor.call(WORKSPACE + 'state/')
        assert any(row['real_id'] == identity and row['title'] == title for row in current['meetings']), 'Synthetic cleanup target changed'
        result = editor.call(f'/api/operating/meetings/{identity}/', 'DELETE')
        assert result.get('ok'), 'Synthetic cleanup declined'
        assert not any(row['real_id'] == identity for row in editor.call(WORKSPACE + 'state/')['meetings'])
        print('synthetic_meeting_removed=true')


if __name__ == '__main__':
    main()
