"""Run as the isolated Django service user. No credentials in arguments or logs."""
import contextlib
import json
import logging
import re
import select
import sys
from datetime import timedelta

import django
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import connection, transaction
from django.utils import timezone

out = sys.stdout

class GateFailure(Exception):
    pass


def check(ok, phase):
    if not ok:
        raise GateFailure(phase)

def exercise():
    django.setup()
    from core import cloud, nextcloud_bridge
    from core.layer_access import community_profile, set_module_grant
    from core.layer_models import ModuleGrant
    from core.models import WorkspaceMembership
    from core.platform_models import WorkspaceProfile
    from core.platform_runtime_v3 import _canonical_workspace, core_access

    db = connection.settings_dict
    check(settings.GRAVIQUEST_STAGING and settings.WORKSPACE_STUDIO_ENABLED
          and settings.PUBLIC_BASE_URL == 'https://staging.graviquest.com'
          and (db['NAME'], db['HOST'], str(db['PORT'])) == ('gravitas_workspace_staging', '127.0.0.1', '15432')
          and settings.NEXTCLOUD_INTERNAL_URL == 'http://127.0.0.1:18081'
          and settings.NEXTCLOUD_PUBLIC_URL in ('https://staging.graviquest.com/nextcloud', 'https://cloud-staging.graviquest.com')
          and settings.EMAIL_BACKEND == 'django.core.mail.backends.locmem.EmailBackend', 'target')
    run = sys.argv[1]
    core = _canonical_workspace(WorkspaceProfile.Purpose.CORE)
    check(core and re.fullmatch('[0-9]{1,20}', run), 'scope')
    print('QA_INPUT', file=out, flush=True)
    passwords = json.loads(sys.stdin.readline())
    check(len(passwords) == 2 and len(set(passwords)) == 2
          and all(re.fullmatch('[a-f0-9]{64}', p) for p in passwords), 'credentials')
    users, native = [], []
    User = get_user_model()
    url = settings.NEXTCLOUD_INTERNAL_URL + '/ocs/v2.php/'
    options = dict(headers={'OCS-APIRequest': 'true', 'Accept': 'application/json'},
                   params={'format': 'json'}, allow_redirects=False)
    try:
        # Never select an existing person or change a prior credential.
        with transaction.atomic():
            for i, password in enumerate(passwords):
                email = f'workspace-staging-qa-contributor-talk-{run}-{i}@example.test'
                check(not User.objects.filter(email__iexact=email).exists(), 'collision')
                user = User.objects.create_user(username=email, email=email, password=password,
                                                first_name=f'Talk QA {run} {i}')
                check(not user.is_staff and not user.is_superuser and user.is_active, 'role')
                community_profile(user)
                WorkspaceMembership.objects.create(user=user, workspace=core, role='member')
                for module in ('lms', 'research', 'core'):
                    set_module_grant(user, module, enabled=module == 'core',
                                     source=ModuleGrant.Source.SYSTEM,
                                     expires_at=timezone.now() + timedelta(minutes=10) if module == 'core' else None)
                check(core_access(user, core), 'access')
                users.append(user)
        print('qa_members_created', file=out, flush=True)
        for user in users:
            name = 'gravitas-u-' + str(user.pk)
            # Do not let first-time provisioning re-key an orphaned native user.
            absent = cloud._request('GET', url+'cloud/users/'+name, auth=cloud._admin_auth(),
                                    expected={404}, **options)
            check(absent.json()['ocs']['meta']['status'] == 'failure', 'native_collision')
            identity = nextcloud_bridge.ensure_user(user)
            check(identity.username == name and identity.user_id == user.pk, 'mapping')
            native.append(name)
            auth = cloud._auth(identity)
            for path in ('cloud/user', 'apps/spreed/api/v4/room'):
                response = cloud._request('GET', url+path, auth=auth, expected={200}, **options)
                data = cloud._ocs_data(response)
                check(data.get('id') == name if path == 'cloud/user' else isinstance(data, list), 'native_api')
        print('two_authenticated_v4_room_requests=verified', file=out, flush=True)
        print('QA_READY', *(u.pk for u in users), file=out, flush=True)
        check(select.select([sys.stdin], [], [], 360)[0] and sys.stdin.readline().strip() == 'PASS', 'browser')
    finally:
        # Preserve conversation history, retire only this run's test identities.
        with transaction.atomic():
            for user in users:
                user.set_unusable_password()
                user.is_active = False
                user.save(update_fields=['password', 'is_active'])
        failed = False
        for name in native:
            try:
                response = cloud._request('PUT', url+'cloud/users/'+name+'/disable',
                                          auth=cloud._admin_auth(), expected={200}, **options)
                cloud._ocs_data(response)
            except Exception:
                failed = True
        check(not failed, 'retire_native')
        print('qa_access_retired', file=out, flush=True)

if __name__ == '__main__':
    logging.disable(logging.CRITICAL)
    try:
        with contextlib.redirect_stdout(open('/dev/null', 'w')):
            exercise()
    except Exception as exc:
        print('qa_failure=' + (str(exc) if isinstance(exc, GateFailure) else type(exc).__name__), file=out, flush=True)
        sys.exit(1)
