"""Owner-gated Tutor repair for the single observed cms-sso HTTPS callback."""
import re
import subprocess
import sys

CALLBACK = 'https://studio.graviquest.com/complete/edx-oauth2/'
PROJECT = 'gravitas_openedx_local'


def classify(uris, base_ok, query_ok):
    if base_ok and query_ok:
        return 'already_allowed'
    if base_ok or query_ok or CALLBACK in uris.split():
        return 'validator_mismatch'
    # Never redirect a client belonging to another site or create a missing one.
    known = {CALLBACK.rstrip('/'), CALLBACK.replace('https:', 'http:'),
             CALLBACK.replace('https:', 'http:').rstrip('/')}
    if not uris.split() or not set(uris.split()) <= known:
        return 'unexpected_registration'
    return 'missing_exact_callback'


CHECK = """
from django.conf import settings
from django.db import transaction
from oauth2_provider.models import Application
from social_django.models import UserSocialAuth
import json
if settings.LMS_ROOT_URL != 'https://learn.graviquest.com' or settings.SOCIAL_AUTH_OIDC_KEY != 'graviquest-openedx':
    raise ValueError('site')
with transaction.atomic():
    app = Application.objects.select_for_update().get(client_id='cms-sso')
    if app.authorization_grant_type != 'authorization-code' or app.client_type != 'confidential':
        raise ValueError('client')
    links = UserSocialAuth.objects.filter(provider='oidc', uid='gravitas:18')
    if links.count() != 1 or not links.get().user.is_active:
        raise ValueError('identity')
    requested = CALLBACK + '?redirect_state=' + 'a' * 32
    initial = app.redirect_uris
    result = classify(initial, app.redirect_uri_allowed(CALLBACK), app.redirect_uri_allowed(requested))
    print('GQ_CHECK=' + result, flush=True)
    if result == 'missing_exact_callback':
        updated = initial + ' ' + CALLBACK
        if Application.objects.filter(pk=app.pk, redirect_uris=initial).update(redirect_uris=updated) != 1:
            raise ValueError('race')
        app.refresh_from_db()
        if app.redirect_uris != updated:
            raise ValueError('write')
    if result in ('missing_exact_callback', 'already_allowed'):
        if not (app.redirect_uri_allowed(CALLBACK) and app.redirect_uri_allowed(requested)):
            raise ValueError('rejected')
        if any(app.redirect_uri_allowed(url) for url in (
            CALLBACK.replace('studio.', 'staging.'), CALLBACK.replace('studio.', 'other.'),
            CALLBACK.replace('studio.graviquest.com', 'studio.graviquest.com.invalid'),
            CALLBACK + 'other/')):
            raise ValueError('scope')
print('GQ_RESULT=' + result)
"""


def execute(args, source=None):
    return subprocess.run(args, input=source, text=True, errors='replace', capture_output=True, timeout=90)


def main():
    lookup = execute(['docker', 'ps', '--filter', 'label=com.docker.compose.project=' + PROJECT,
                      '--filter', 'label=com.docker.compose.service=lms', '--format', '{{.ID}}'])
    cid = lookup.stdout.strip()
    if lookup.returncode or not re.fullmatch('[a-f0-9]{12,64}', cid):
        raise SystemExit('Expected one running Tutor LMS')
    logs = execute(['docker', 'logs', '--since', '6h', '--tail', '15000', cid])
    if logs.returncode:
        raise SystemExit('LMS log inspection unavailable')
    entries = (logs.stdout + logs.stderr).splitlines()
    print('Recent OAuth authorize requests:', sum('/oauth2/authorize' in row for row in entries))
    print('Recent redirect mismatches:', sum('mismatching redirect uri' in row.lower() for row in entries))
    # Ship no actual authorization code, session, state or credentials to the shell.
    import inspect
    source = 'CALLBACK = ' + repr(CALLBACK) + '\n' + inspect.getsource(classify) + '\n' + CHECK
    result = execute(['docker', 'exec', '-i', cid, './manage.py', 'lms', 'shell',
                      '-c', 'import sys;exec(sys.stdin.read(), {})'], source)
    for flag in ('already_allowed', 'missing_exact_callback', 'validator_mismatch', 'unexpected_registration'):
        if 'GQ_CHECK=' + flag in result.stdout.splitlines():
            print('Observed CMS registration:', flag)
    if result.returncode:
        raise SystemExit('LMS callback check failed. Verify the registration before retrying.')
    if 'GQ_RESULT=missing_exact_callback' in result.stdout.splitlines():
        print('Added exact HTTPS callback. Existing URIs retained. Fresh browser validation required.')
    elif 'GQ_RESULT=already_allowed' in result.stdout.splitlines():
        print('Registered callback already accepted. No change. Check browser and client routing.')
    else:
        raise SystemExit('Unrecognized callback configuration. No change.')


if __name__ == '__main__':
    try:
        main()
    except Exception:
        sys.exit('Studio check failed. Private exception output withheld.')
