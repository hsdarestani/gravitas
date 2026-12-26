"""Probe the staging origin and optionally verify an HTTPS Core owner session."""
from http.cookiejar import CookieJar
import io
import json
import os
import sys
import tarfile
import time
from urllib.error import HTTPError
from uuid import uuid4
from urllib.request import (
    HTTPCookieProcessor, HTTPRedirectHandler, Request, build_opener,
)

ORIGIN = 'https://staging.graviquest.com'
QA_COURSE = 'course-v1:GraviQuestStaging+OLXAcceptance+QA20261216'
OLX_IMPORT = '/api/platform/admin/lms/openedx/import/'


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def health():
    client = build_opener(NoRedirect())
    for path, keys in (
        ('/api/health/', {'status': 'ok', 'database': 'ok'}),
        ('/nextcloud/status.php', {'installed': True, 'maintenance': False}),
    ):
        with client.open(ORIGIN + path, timeout=20) as response:
            data = json.load(response)
            if any(data.get(k) != v for k, v in keys.items()):
                raise RuntimeError(f'{path} unhealthy')
            if 'noindex' not in response.headers.get('X-Robots-Tag', '').lower():
                raise RuntimeError(f'{path} noindex missing')
    print('Staging health and Nextcloud verified')


def platform_routes():
    client = build_opener(NoRedirect())
    for path in ('/', '/site', '/lab', '/education', '/topics', '/forum', '/prelaunch-feedback'):
        try:
            response = client.open(ORIGIN + path, timeout=20)
        except HTTPError as error:
            # Native forum traffic intentionally leaves the website at this
            # exact staging-only boundary. Keep rejecting every other
            # redirect, including forum.html and production forum hosts.
            if path == '/forum' and error.code in {301, 302, 307, 308} and                     error.headers.get('Location') == 'https://forum-staging.graviquest.com/':
                print('Staging native forum redirect verified')
                continue
            raise
        with response:
            if response.status != 200 or 'noindex' not in response.headers.get('X-Robots-Tag', '').lower():
                raise RuntimeError(f'{path} is unavailable or indexable')
            page = response.read().decode()
            if 'aria-label="Environment"' not in page:
                raise RuntimeError(f'{path} lacks staging identification')
            if path == '/forum' and 'https://forum.graviquest.com' in page:
                raise RuntimeError('staging forum routes to production')
    with client.open(ORIGIN + '/robots.txt', timeout=20) as response:
        if b'Disallow: /' not in response.read():
            raise RuntimeError('robots.txt does not disallow indexing')
    for path in ('/api/staging/release/', '/api/platform/team/'):
        try:
            with client.open(ORIGIN + path, timeout=20):
                raise RuntimeError(f'{path} is open without authentication')
        except HTTPError as error:
            if error.code != 401:
                raise
    print('Staging public routes, banner, noindex and authenticated access boundaries verified')


def qa_archive():
    files = {
        'course.xml': '<course org="GraviQuestStaging" course="OLXAcceptance" url_name="QA20261216"/>',
        'course/QA20261216.xml': '<course display_name="GraviQuest OLX acceptance" start="2026-01-01T00:00:00Z"><chapter url_name="proof"/></course>',
        'chapter/proof.xml': '<chapter display_name="Acceptance"><sequential url_name="proof"/></chapter>',
        'sequential/proof.xml': '<sequential display_name="Acceptance"><vertical url_name="proof"/></sequential>',
        'vertical/proof.xml': '<vertical display_name="Acceptance unit"><html url_name="proof"/></vertical>',
        'html/proof.xml': '<html display_name="OLX acceptance" filename="proof"/>',
        'html/proof.html': '<p>GraviQuest OLX acceptance unit.</p>',
        'static/olx-proof.txt': 'Synthetic GraviQuest staging fixture.',
    }
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode='w:gz') as archive:
        for name, value in files.items():
            body = value.encode()
            entry = tarfile.TarInfo(f'course/{name}')
            entry.size = len(body)
            archive.addfile(entry, io.BytesIO(body))
    return output.getvalue()


def verify_openedx_import(get, post):
    with get(OLX_IMPORT) as response:
        if {course['key'] for course in json.load(response)['courses']} != {QA_COURSE}:
            raise RuntimeError('The LMS Admin import picker does not match the reserved QA course')
    boundary = uuid4().hex
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="course_key"\r\n\r\n{QA_COURSE}\r\n'.encode(),
        f'--{boundary}\r\nContent-Disposition: form-data; name="replace"\r\n\r\nyes\r\n'.encode(),
        f'--{boundary}\r\nContent-Disposition: form-data; name="archive"; filename="qa-acceptance.tar.gz"\r\n'.encode(),
        b'Content-Type: application/gzip\r\n\r\n',
        qa_archive(),
        f'\r\n--{boundary}--\r\n'.encode(),
    ]
    with post(OLX_IMPORT, b''.join(parts), f'multipart/form-data; boundary={boundary}') as response:
        receipt = json.load(response).get('receipt')
        if response.status != 202 or not isinstance(receipt, str):
            raise RuntimeError('Studio did not accept the QA archive')
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        time.sleep(3)
        with post(OLX_IMPORT, {'receipt': receipt}) as response:
            result = json.load(response)
        if result.get('state') == 'succeeded' and type(result.get('course_id')) is int:
            print(f'LMS Admin OLX import succeeded for {QA_COURSE}; GraviQuest course ID {result["course_id"]}.')
            return
        if result.get('state') != 'pending':
            raise RuntimeError('Studio did not complete the QA import successfully')
    raise RuntimeError('Studio did not finish the QA import within the verification window')


def owner_access(*, verify_openedx=False):
    cookies = CookieJar()
    session = build_opener(NoRedirect(), HTTPCookieProcessor(cookies))

    def get(path):
        return session.open(ORIGIN + path, timeout=20)

    def post(path, data, content_type='application/json'):
        csrf = next(cookie.value for cookie in cookies if cookie.name == 'gravitas_staging_csrftoken')
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        request = Request(ORIGIN + path, body, {
            'Origin': ORIGIN, 'Referer': ORIGIN + '/login', 'X-CSRFToken': csrf,
            'Content-Type': content_type,
        })
        return session.open(request, timeout=20)

    with get('/api/auth/csrf/'):
        pass
    with post('/api/auth/login/', {
        'email': os.environ['STAGE_OWNER_EMAIL'],
        'password': os.environ['STAGE_OWNER_PASSWORD'],
        'keep': False,
    }) as response:
        if not json.load(response).get('ok'):
            raise RuntimeError('staging sign-in failed')
    if not any(c.name == 'gravitas_staging_sessionid' and c.secure and not c.domain_specified for c in cookies):
        raise RuntimeError('staging session cookie is not isolated')
    with get('/api/platform/team/'):
        pass
    if revision := os.getenv('STAGE_EXPECTED_REVISION'):
        with get('/api/staging/release/') as response:
            if json.load(response).get('revision') != revision:
                raise RuntimeError('authenticated release metadata does not match the selected revision')
    try:
        if verify_openedx:
            if not revision:
                raise RuntimeError('Open edX verification requires an exact staging revision')
            verify_openedx_import(get, post)
    finally:
        with post('/api/auth/logout/', {}):
            pass
    print('Named staging owner sign-in, session scope and Team access verified')


if __name__ == '__main__':
    try:
        health()
        if '--platform' in sys.argv:
            platform_routes()
        if '--owner' in sys.argv:
            owner_access(verify_openedx='--verify-openedx' in sys.argv)
    except HTTPError as exc:
        raise SystemExit(f'Staging probe returned HTTP {exc.code}') from None
