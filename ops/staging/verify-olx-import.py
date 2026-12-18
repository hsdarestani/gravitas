"""Authenticated staging acceptance: upload two original archives, never replace."""
import json
import os
import re
import sys
import time
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.request import HTTPCookieProcessor, Request, build_opener
from uuid import uuid4

from smoke import NoRedirect, ORIGIN, OLX_IMPORT, QA_COURSE

KEY = re.compile(r'course-v1:GraviQuestStaging\+Science101\+Import[a-f0-9]{32}', re.I)


def main():
    expected = os.environ['STAGE_EXPECTED_REVISION']
    if not re.fullmatch(r'[a-f0-9]{40}', expected):
        raise ValueError('The staging acceptance requires a full revision SHA')
    archive = Path(sys.argv[1]).read_bytes()
    session = build_opener(NoRedirect(), HTTPCookieProcessor(jar := CookieJar()))

    def get(path):
        with session.open(ORIGIN + path, timeout=30) as response:
            return json.load(response)

    def post(path, data, content_type='application/json'):
        csrf = next(cookie.value for cookie in jar if cookie.name == 'gravitas_staging_csrftoken')
        request = Request(ORIGIN + path, data if isinstance(data, bytes) else json.dumps(data).encode(), {
            'Origin': ORIGIN, 'Referer': ORIGIN + '/workspace/core/admin/lms/import',
            'X-CSRFToken': csrf, 'Content-Type': content_type,
        })
        with session.open(request, timeout=120) as response:
            return response.status, json.load(response)

    get('/api/auth/csrf/')
    _, result = post('/api/auth/login/', {'email': os.environ['STAGE_OWNER_EMAIL'],
                                        'password': os.environ['STAGE_OWNER_PASSWORD'], 'keep': False})
    assert result.get('ok') is True
    try:
        assert get('/api/staging/release/')['revision'] == expected
        assert any(c.name == 'gravitas_staging_sessionid' and c.secure and not c.domain_specified for c in jar)
        with session.open(ORIGIN + '/workspace/core/admin/lms/import', timeout=30) as response:
            assert response.status == 200 and 'noindex' in response.headers.get('X-Robots-Tag', '').lower()
        catalog = get(OLX_IMPORT)
        assert catalog['provisioning_available'] and QA_COURSE in {c['key'] for c in catalog['courses']}
        original = 'course-v1:GraviQuestStaging+Science101+Import487fdb1c740848a49681f8aa1376c10c'
        first = next(j for j in catalog['jobs'] if j['key'] == original)
        assert first['mode'] == 'new' and first['state'] not in {'failed', 'reconcile'}
        assert all(j['key'] == original or j['state'] in {'succeeded', 'failed'} for j in catalog['jobs']), 'Another OLX import is active'
        existing = {c['key'] for c in catalog['courses']}
        course_ids = set()
        for index in range(2):
            if index == 0:
                job = first
            else:
                boundary = uuid4().hex
                payload = (f'--{boundary}\r\nContent-Disposition: form-data; name="mode"\r\n\r\nnew\r\n'
                           f'--{boundary}\r\nContent-Disposition: form-data; name="archive"; filename="graviquest-olx-qa.tar.gz"\r\n'
                           'Content-Type: application/gzip\r\n\r\n').encode() + archive + f'\r\n--{boundary}--\r\n'.encode()
                status, result = post(OLX_IMPORT, payload, 'multipart/form-data; boundary=' + boundary)
                job = result['job']
                assert status == 202 and KEY.fullmatch(job['key']) and job['key'] not in existing
            key, job_id = job['key'], job['id']
            print(f'Independent import {index + 1} queued: {key}', flush=True)
            deadline = time.monotonic() + 360
            previous = ''
            while time.monotonic() < deadline:
                # Read durable status only. The worker drives native import.
                jobs = get(OLX_IMPORT)['jobs']
                job = next(j for j in jobs if j['id'] == job_id)
                state = job['state']
                if previous != state:
                    print(f'OLX state={state}', flush=True)
                    previous = state
                if state in {'failed', 'reconcile'}:
                    raise RuntimeError(f'Native import requires reconciliation: {job["error"]}')
                if state == 'succeeded':
                    assert type(job['course_id']) is int and job['course_id'] not in course_ids
                    assert job['studio_url'] and job['learner_url'] and not job['private_published']
                    course_ids.add(job['course_id'])
                    existing.add(key)
                    print(f'Mapped {key} to private GraviQuest course {job["course_id"]}', flush=True)
                    break
                time.sleep(8)
            else:
                raise RuntimeError('Import is unconfirmed; inspect its journal before starting another')
        assert existing <= {c['key'] for c in get(OLX_IMPORT)['courses']}
        print('Two separate private imports and associations verified. No legacy replacement submitted.')
    finally:
        post('/api/auth/logout/', {})


if __name__ == '__main__':
    main()
