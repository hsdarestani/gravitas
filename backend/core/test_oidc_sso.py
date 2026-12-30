import base64
import hashlib
import json
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse
from unittest.mock import patch

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from .oidc_models import OIDCAccessToken, OIDCAuthorizationCode

User = get_user_model()


def _b64url(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode('ascii')


def _decode_part(value):
    value += '=' * (-len(value) % 4)
    return json.loads(base64.urlsafe_b64decode(value.encode('ascii')).decode('utf-8'))


class NextcloudOIDCSSOTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = cls.private_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        cls.key_b64 = base64.b64encode(pem).decode('ascii')

    def setUp(self):
        self.user = User.objects.create_user(
            username='researcher@example.com',
            email='researcher@example.com',
            password='test-password-123',
            first_name='Researcher',
        )
        self.settings = override_settings(
            GRAVITAS_OIDC_ISSUER='https://graviquest.com/api/oidc',
            GRAVITAS_OIDC_CLIENT_ID='gravitas-nextcloud',
            GRAVITAS_OIDC_CLIENT_SECRET='test-client-secret',
            GRAVITAS_OIDC_PRIVATE_KEY_B64=self.key_b64,
            NEXTCLOUD_PUBLIC_URL='https://cloud.graviquest.com',
            NEXTCLOUD_OIDC_PROVIDER_ID='7',
        )
        self.settings.enable()
        self.addCleanup(self.settings.disable)
        self.identity_patch = patch(
            'core.oidc_provider.nextcloud_bridge.ensure_user',
            return_value=SimpleNamespace(username=f'gravitas-u-{self.user.pk}'),
        )
        self.ensure_identity = self.identity_patch.start()
        self.addCleanup(self.identity_patch.stop)

    def allow_cloud(self):
        from .email_verification import mark_email_verified
        from .layer_models import ModuleGrant
        mark_email_verified(self.user)
        ModuleGrant.objects.update_or_create(user=self.user, module='research', defaults={'enabled': True})

    def _authorization_url(self, verifier='v' * 64):
        challenge = _b64url(hashlib.sha256(verifier.encode('ascii')).digest())
        return '/api/oidc/authorize/?' + '&'.join([
            'client_id=gravitas-nextcloud',
            'redirect_uri=https%3A%2F%2Fcloud.graviquest.com%2Fapps%2Fuser_oidc%2Fcode',
            'response_type=code',
            'scope=openid%20email%20profile',
            'state=state-123',
            'nonce=nonce-123',
            f'code_challenge={challenge}',
            'code_challenge_method=S256',
        ])

    def _authorize(self, verifier='v' * 64):
        self.allow_cloud()
        self.client.force_login(self.user)
        response = self.client.get(self._authorization_url(verifier))
        self.assertEqual(response.status_code, 302)
        parsed = urlparse(response['Location'])
        query = parse_qs(parsed.query)
        self.assertEqual(query['state'], ['state-123'])
        return query['code'][0]

    def _exchange(self, code, verifier='v' * 64):
        credentials = base64.b64encode(b'gravitas-nextcloud:test-client-secret').decode('ascii')
        return self.client.post(
            '/api/oidc/token/',
            data={
                'grant_type': 'authorization_code',
                'code': code,
                'redirect_uri': 'https://cloud.graviquest.com/apps/user_oidc/code',
                'code_verifier': verifier,
            },
            HTTP_AUTHORIZATION=f'Basic {credentials}',
        )

    def test_discovery_advertises_pkce_and_rs256(self):
        response = self.client.get('/api/oidc/.well-known/openid-configuration')
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload['issuer'], 'https://graviquest.com/api/oidc')
        self.assertEqual(payload['code_challenge_methods_supported'], ['S256'])
        self.assertEqual(payload['id_token_signing_alg_values_supported'], ['RS256'])
        self.assertEqual(payload['token_endpoint_auth_methods_supported'], ['client_secret_basic', 'client_secret_post'])

    def test_anonymous_authorize_returns_to_gravitas_login(self):
        response = self.client.get(self._authorization_url())
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response['Location'].startswith('/login?oidc_next='))

    def test_password_sign_in_resumes_the_pending_client_once(self):
        self.allow_cloud()
        target = self._authorization_url()
        self.assertEqual(self.client.get(target).status_code, 302)
        self.client.force_login(self.user)
        resume = '/api/forum/resume/?next=https://untrusted.invalid'
        self.assertEqual(self.client.get(resume)['Location'], target)
        self.assertNotIn('pending_oidc', self.client.session)
        self.assertTrue(self.client.get(target)['Location'].startswith('https://cloud.graviquest.com/'))

    @override_settings(GRAVITAS_FORUM_URL='https://forum.graviquest.com')
    def test_expired_request_and_forged_queries_never_select_a_destination(self):
        session = self.client.session
        session['pending_oidc'] = [self._authorization_url(), 1]
        session.save()
        self.client.force_login(self.user)
        result = self.client.get('/api/forum/resume/?oidc_next=https://untrusted.invalid')
        self.assertEqual(result['Location'], 'https://forum.graviquest.com/session/sso')
        self.assertNotIn('pending_oidc', self.client.session)

    def test_invalid_authorization_cannot_plant_a_return_target(self):
        target = self._authorization_url().replace('cloud.graviquest.com', 'other.invalid')
        self.assertEqual(self.client.get(target).status_code, 400)
        self.assertNotIn('pending_oidc', self.client.session)

    @override_settings(GRAVIQUEST_STAGING=True, PUBLIC_BASE_URL='https://staging.graviquest.com',
                       GRAVITAS_OIDC_ISSUER='https://staging.graviquest.com/api/oidc',
                       OPENEDX_ENABLED=False, OPENEDX_CLIENT_ID='', OPENEDX_CLIENT_SECRET='',
                       OPENEDX_STAGING_FEDERATION=True, OPENEDX_OIDC_CLIENT_SECRET='m'*64,
                       OPENEDX_LMS_URL='https://learn-staging.graviquest.com',
                       OPENEDX_INTERNAL_URL='https://learn-staging.graviquest.com',
                       OPENEDX_CMS_URL='https://studio-staging.graviquest.com',
                       OPENEDX_STAGING_COURSE_KEYS={'course-v1:GraviQuestStaging+OLXAcceptance+QA20261216'})
    def test_isolated_staging_edx_grant_and_termination(self):
        from datetime import timedelta
        from django.contrib.sessions.models import Session
        from django.utils import timezone
        from . import openedx_sso, readly_access
        from .email_verification import mark_email_verified

        self.user.email = 'workspace-staging-qa-learner@example.test'
        self.user.save(update_fields=['email'])
        mark_email_verified(self.user)
        self.client.force_login(self.user)
        self.assertIsNone(openedx_sso.registration())
        self.assertIsNone(readly_access.registration())
        key = 'course-v1:GraviQuestStaging+OLXAcceptance+QA20261216'
        course = SimpleNamespace(provider='openedx', openedx_course_key=key,
            openedx_course_url='https://learn.graviquest.com/old',
            openedx_studio_url='https://studio.graviquest.com/old')
        with override_settings(OPENEDX_STAGING_QA_IDS={str(self.user.pk)}):
            client, callback, secret = openedx_sso.registration()
            self.assertEqual(client, 'graviquest-openedx-staging')
            self.assertEqual(callback, 'https://learn-staging.graviquest.com/auth/complete/oidc/')
            self.assertEqual(openedx_sso.studio_url(course, self.user),
                             'https://studio-staging.graviquest.com/course/' + key)
            launch = urlparse(openedx_sso.launch_url(course, user=self.user))
            self.assertEqual(launch.netloc, 'learn-staging.graviquest.com')
            self.assertEqual(parse_qs(launch.query)['next'], ['/courses/'+key+'/course/'])
            course.openedx_course_key = 'course-v1:Other+Private+QA'
            self.assertEqual(openedx_sso.launch_url(course, user=self.user), '')
            self.assertEqual(openedx_sso.studio_url(course, self.user), '')
            for name, value in [('OPENEDX_STAGING_FEDERATION', False), ('OPENEDX_ENABLED', True),
                                ('OPENEDX_LMS_URL', 'https://learn.graviquest.com'),
                                ('OPENEDX_INTERNAL_URL', 'http://127.0.0.1:8181'),
                                ('OPENEDX_CMS_URL', 'https://studio.graviquest.com'),
                                ('GRAVITAS_OIDC_ISSUER', 'https://graviquest.com/api/oidc'),
                                ('GRAVITAS_OIDC_CLIENT_SECRET', secret), ('STAGING_RP_SECRET', secret)]:
                with self.subTest(name=name), override_settings(**{name: value}):
                    self.assertIsNone(openedx_sso.registration())
            verifier = 'x'*64
            params = dict(client_id=client, redirect_uri=callback, response_type='code',
                          scope='openid email profile', nonce='nonce', state='state',
                          code_challenge_method='S256',
                          code_challenge=_b64url(hashlib.sha256(verifier.encode()).digest()))
            auth = '/api/oidc/authorize/'
            for override in ({'client_id':'graviquest-openedx'}, {'code_challenge':''},
                             {'redirect_uri':'https://learn.graviquest.com/auth/complete/oidc/'}):
                self.assertEqual(self.client.get(auth, {**params, **override}).status_code, 400)
            with override_settings(OPENEDX_STAGING_QA_IDS={'999999'}):
                self.assertEqual(self.client.get(auth, params).status_code, 403)
            def login():
                redirect = self.client.get(auth, params)['Location']
                self.assertTrue(redirect.startswith(callback+'?'))
                body = dict(client_id=client, client_secret=secret, grant_type='authorization_code',
                            redirect_uri=callback, code=parse_qs(urlparse(redirect).query)['code'][0],
                            code_verifier=verifier)
                with override_settings(OPENEDX_STAGING_QA_IDS={'999999'}):
                    self.assertEqual(self.client.post('/api/oidc/token/', body).status_code, 400)
                tokens = self.client.post('/api/oidc/token/', body).json()
                claims = _decode_part(tokens['id_token'].split('.')[1])
                self.assertEqual(claims['aud'], client)
                self.assertEqual(claims['iss'], 'https://staging.graviquest.com/api/oidc')
                self.assertEqual(claims['sub'], f'gravitas:{self.user.pk}')
                return tokens['access_token'], claims['sid']

            def active(session, scope='session'):
                return self.client.post('/api/oidc/openedx/', {'session':session, 'scope':scope},
                    HTTP_AUTHORIZATION='Bearer '+secret).json()['active']

            token, sid = login()
            self.assertTrue(active(sid))
            with override_settings(OPENEDX_STAGING_QA_IDS={'999999'}):
                self.assertFalse(active(sid))
                self.assertEqual(self.client.get('/api/oidc/userinfo/',
                    HTTP_AUTHORIZATION='Bearer '+token).status_code, 401)
            # Interactive reauthorization via the still-valid Core login, no password replay.
            new_token, refreshed = login()
            self.assertNotEqual(token, new_token)
            self.assertNotEqual(sid, refreshed)
            self.assertTrue(active(refreshed))
            self.assertFalse(active(refreshed, 'global_logout'))
            self.assertFalse(active(sid))
            self.client.force_login(self.user)
            _, expiring = login()
            Session.objects.filter(session_key=self.client.session.session_key).update(
                expire_date=timezone.now()-timedelta(seconds=1))
            self.assertFalse(active(expiring))
            self.ensure_identity.assert_not_called()

    @override_settings(GRAVIQUEST_STAGING=True, OPENEDX_ENABLED=False)
    def test_isolated_staging_edx_disallows_legacy_bridge(self):
        from . import openedx_bridge, openedx_sso
        with patch('core.openedx_bridge.requests.request') as transport:
            with self.assertRaises(openedx_bridge.OpenEdXError):
                openedx_bridge.course_details('course-v1:GraviQuestStaging+Test+QA')
            transport.assert_not_called()
        for email, staff, admin in [('real@example.org', False, False),
                                   ('workspace-staging-qa-admin@example.test', True, False),
                                   ('workspace-staging-qa-admin@example.test', False, True)]:
            with override_settings(OPENEDX_STAGING_QA_IDS={'1'}):
                self.assertFalse(openedx_sso.allowed_learner(
                    SimpleNamespace(pk=1, email=email, is_staff=staff, is_superuser=admin)))

    @override_settings(PUBLIC_BASE_URL='https://graviquest.com', GRAVIQUEST_STAGING=False,
                       OPENEDX_ENABLED=True, OPENEDX_LMS_URL='https://learn.graviquest.com',
                       OPENEDX_OIDC_CLIENT_SECRET='m'*48, READLY_OIDC_CLIENT_SECRET='r'*48)
    def test_openedx_pkce_verified_learner_and_client_isolation(self):
        from . import openedx_sso
        from .email_verification import mark_email_verified
        client, callback, secret = openedx_sso.registration()
        verifier = 'x'*64
        params = dict(client_id=client, response_type='code', scope='openid profile email',
                      state='test-state', nonce='test-nonce', code_challenge_method='S256',
                      code_challenge=_b64url(hashlib.sha256(verifier.encode()).digest()), redirect_uri=callback)
        self.client.force_login(self.user)
        auth = '/api/oidc/authorize/'
        self.assertEqual(self.client.get(auth, params).status_code, 403)
        mark_email_verified(self.user)
        for override in ({'redirect_uri':'https://learn-staging.graviquest.com/auth/complete/oidc/'},
                         {'state':''}, {'nonce':''}, {'code_challenge':''}, {'scope':'openid email admin'}):
            self.assertEqual(self.client.get(auth, {**params, **override}).status_code, 400)
        redirect = self.client.get(auth, params)['Location']
        self.assertTrue(redirect.startswith(callback+'?'))
        code = parse_qs(urlparse(redirect).query)['code'][0]
        body = dict(client_id=client, client_secret=secret, grant_type='authorization_code',
                    redirect_uri=callback, code=code, code_verifier=verifier)
        endpoint = '/api/oidc/token/'
        self.assertEqual(self.client.post(endpoint, {**body, 'client_secret':'r'*48}).status_code, 401)
        self.assertEqual(self.client.post(endpoint, {**body, 'code_verifier':'z'*64}).status_code, 400)
        response = self.client.post(endpoint, body).json()
        self.assertEqual(self.client.post(endpoint, body).status_code, 400)
        claims = _decode_part(response['id_token'].split('.')[1])
        self.assertEqual(claims['aud'], client)
        self.assertEqual(claims['nonce'], params['nonce'])
        self.assertEqual(claims['sub'], f'gravitas:{self.user.pk}')
        self.assertFalse({'is_staff', 'is_superuser', 'roles', 'nextcloud_uid', 'email_verified'} & claims.keys())
        self.ensure_identity.assert_not_called()
        def info():
            return self.client.get('/api/oidc/userinfo/', HTTP_AUTHORIZATION='Bearer '+response['access_token'])
        self.assertEqual(info().json(), openedx_sso.claims(self.user))
        def status(key):
            return self.client.post('/api/oidc/openedx/', {'session':claims['sid']},
                                    HTTP_AUTHORIZATION='Bearer '+key)
        self.assertEqual(status(secret).json(), {'active':True, 'sub':claims['sub']})
        self.assertEqual(status('r'*48).status_code, 401)
        self.assertEqual(self.client.get('/api/oidc/userinfo/',
                         HTTP_AUTHORIZATION='Bearer '+claims['sid']).status_code, 401)
        self.client.logout()
        self.assertEqual(info().status_code, 401)
        self.assertEqual(status(secret).json(), {'active':False})
        with override_settings(GRAVIQUEST_STAGING=True, PUBLIC_BASE_URL='https://staging.graviquest.com',
                               GRAVITAS_OIDC_ISSUER='https://staging.graviquest.com/api/oidc'):
            self.assertIsNone(openedx_sso.registration())
        with override_settings(OPENEDX_OIDC_CLIENT_SECRET='r'*48):
            self.assertIsNone(openedx_sso.registration())

    @override_settings(PUBLIC_BASE_URL='https://graviquest.com', GRAVIQUEST_STAGING=False,
                       OPENEDX_ENABLED=True, OPENEDX_LMS_URL='https://learn.graviquest.com',
                       OPENEDX_OIDC_CLIENT_SECRET='m'*48)
    def test_launch_preserves_course_path_and_existing_custom_links(self):
        from .openedx_sso import launch_url
        course = SimpleNamespace(provider='openedx', openedx_course_key='course-v1:Org+Math+2026',
                                 openedx_course_url='')
        target = urlparse(launch_url(course))
        self.assertEqual(target.netloc, 'learn.graviquest.com')
        self.assertEqual(target.path, '/auth/login/oidc/')
        self.assertEqual(parse_qs(target.query), {'auth_entry':['login'],
                         'next':['/courses/course-v1:Org+Math+2026/course/']})
        course.openedx_course_url = 'https://learn.graviquest.com/learning/special'
        self.assertEqual(launch_url(course), course.openedx_course_url)

    def test_authorization_code_exchange_maps_existing_nextcloud_user(self):
        code = self._authorize()
        self.assertEqual(OIDCAuthorizationCode.objects.count(), 1)
        response = self._exchange(code)
        self.assertEqual(response.status_code, 200, response.content)
        payload = response.json()
        self.assertEqual(payload['token_type'], 'Bearer')
        header_raw, claims_raw, signature_raw = payload['id_token'].split('.')
        header = _decode_part(header_raw)
        claims = _decode_part(claims_raw)
        self.assertEqual(header['alg'], 'RS256')
        self.assertEqual(claims['nextcloud_uid'], f'gravitas-u-{self.user.pk}')
        self.assertEqual(claims['sub'], f'gravitas:{self.user.pk}')
        self.assertEqual(claims['nonce'], 'nonce-123')
        signature_raw += '=' * (-len(signature_raw) % 4)
        signature = base64.urlsafe_b64decode(signature_raw.encode('ascii'))
        self.private_key.public_key().verify(
            signature,
            f'{header_raw}.{claims_raw}'.encode('ascii'),
            padding.PKCS1v15(),
            hashes.SHA256(),
        )
        self.ensure_identity.assert_called()

        info = self.client.get(
            '/api/oidc/userinfo/',
            HTTP_AUTHORIZATION=f"Bearer {payload['access_token']}",
        )
        self.assertEqual(info.status_code, 200)
        self.assertEqual(info.json()['nextcloud_uid'], f'gravitas-u-{self.user.pk}')

    def test_authorization_code_is_one_time(self):
        code = self._authorize()
        first = self._exchange(code)
        self.assertEqual(first.status_code, 200)
        replay = self._exchange(code)
        self.assertEqual(replay.status_code, 400)
        self.assertEqual(replay.json()['error'], 'invalid_grant')

    def test_pkce_mismatch_is_rejected_without_consuming_code(self):
        code = self._authorize('c' * 64)
        wrong = self._exchange(code, 'w' * 64)
        self.assertEqual(wrong.status_code, 400)
        self.assertEqual(wrong.json()['error'], 'invalid_grant')
        stored = OIDCAuthorizationCode.objects.get()
        self.assertIsNone(stored.used_at)
        good = self._exchange(code, 'c' * 64)
        self.assertEqual(good.status_code, 200)

    def test_sso_launch_uses_provider_and_preserves_nextcloud_path(self):
        self.allow_cloud()
        self.client.force_login(self.user)
        response = self.client.get(
            '/api/platform/nextcloud/sso/',
            {'next': 'https://cloud.graviquest.com/index.php/apps/notes/?note=12'},
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response['Location'].startswith('https://cloud.graviquest.com/index.php/apps/user_oidc/login/7?'))
        params = parse_qs(urlparse(response['Location']).query)
        self.assertEqual(params['redirectUrl'], ['/index.php/apps/notes/?note=12'])

    def test_sso_launch_rejects_external_redirect(self):
        self.allow_cloud()
        self.client.force_login(self.user)
        response = self.client.get('/api/platform/nextcloud/sso/', {'next': 'https://evil.example/phish'})
        self.assertEqual(response.status_code, 302)
        params = parse_qs(urlparse(response['Location']).query)
        self.assertEqual(params['redirectUrl'], ['/index.php/apps/files/files'])

    @override_settings(GRAVIQUEST_STAGING=True, READLY_OIDC_CLIENT_SECRET='r'*48)
    def test_readly_rejects_reused_lms_secret(self):
        from .readly_access import registration
        with override_settings(GRAVIQUEST_STAGING=False, PUBLIC_BASE_URL='https://graviquest.com',
                               OPENEDX_OIDC_CLIENT_SECRET='r'*48):
            self.assertIsNone(registration())

    @override_settings(GRAVIQUEST_STAGING=True, READLY_OIDC_CLIENT_SECRET='r'*48)
    def test_readly_never_registers_on_staging(self):
        from .readly_access import registration
        self.assertIsNone(registration())
        with override_settings(PUBLIC_BASE_URL='https://staging.graviquest.com',
                           GRAVITAS_OIDC_ISSUER='https://staging.graviquest.com/api/oidc'):
            self.assertIsNone(registration())

    @override_settings(PUBLIC_BASE_URL='https://graviquest.com', GRAVIQUEST_STAGING=False,
                       READLY_OIDC_CLIENT_SECRET='r'*48)
    def test_readly_scoped_session_and_logout(self):
        import hashlib
        from urllib.parse import urlparse, parse_qs
        self.client.force_login(self.user)
        verifier = 'x'*64
        query = dict(client_id='readly-web', response_type='code', scope='openid', state='state', nonce='nonce',
                     code_challenge_method='S256', code_challenge=_b64url(hashlib.sha256(verifier.encode()).digest()),
                     redirect_uri='https://readly.graviquest.com/login/oidc/callback')
        authorize = '/api/oidc/authorize/'
        for change in ({'code_challenge':''}, {'nonce':''}, {'redirect_uri':'https://readly-staging.graviquest.com/login/oidc/callback'}):
            self.assertEqual(self.client.get(authorize, {**query,**change}).status_code,400)
        from .email_verification import mark_email_verified
        self.assertEqual(self.client.get(authorize,query).status_code,403)
        mark_email_verified(self.user)
        with override_settings(READLY_ALLOWED_CORE_IDS=frozenset()):
            self.assertEqual(self.client.get(authorize,query).status_code,403)
        allow = override_settings(READLY_ALLOWED_CORE_IDS={str(self.user.pk)})
        allow.enable()
        self.addCleanup(allow.disable)
        url = self.client.get(authorize,query)['Location']
        code = parse_qs(urlparse(url).query)['code'][0]
        body = dict(client_id=query['client_id'], client_secret='r'*48, redirect_uri=query['redirect_uri'],
                    grant_type='authorization_code',code=code,code_verifier=verifier)
        with override_settings(READLY_ALLOWED_CORE_IDS=frozenset()):
            self.assertEqual(self.client.post('/api/oidc/token/',body).status_code,400)
        token = self.client.post('/api/oidc/token/',body)
        self.assertEqual(token.status_code,200)
        self.assertEqual(self.client.post('/api/oidc/token/',body).status_code,400)
        claims = _decode_part(token.json()['id_token'].split('.')[1])
        self.assertEqual(claims['sub'],f'gravitas:{self.user.pk}')
        self.assertNotIn('nextcloud_uid',claims)
        endpoint = '/api/oidc/readly/'
        data = {'session':claims['sid']}
        self.assertEqual(self.client.post(endpoint,data).status_code,401)
        def status():
            return self.client.post(endpoint,data,HTTP_AUTHORIZATION='Bearer '+'r'*48).json()
        self.assertTrue(status()['active'])
        with override_settings(READLY_ALLOWED_CORE_IDS=frozenset()):
            self.assertFalse(status()['active'])
        self.client.logout()
        self.assertFalse(status()['active'])

    @override_settings(WORKSPACE_STUDIO_ENABLED=True)
    def test_readly_projects_require_current_core_and_project_access(self):
        from .models import ProjectMembership, ResearchProject, WorkspaceMembership
        from .operating_models import OperatingTask, WorkStatus
        from .platform_runtime_v3 import ensure_platform_workspaces
        from .readly_access import studio_scope

        spaces = ensure_platform_workspaces(self.user)
        peer = User.objects.create_user(username='readly-peer@example.test')
        core = spaces['core']
        from .operating_models import OperatingProcess
        from .test_workspace_studio import bind_project
        project = ResearchProject.objects.create(workspace=spaces['research'], owner=self.user, title='Reading')
        self.assertEqual(studio_scope(self.user), [])
        bind_project(project, OperatingProcess.objects.create(workspace=core, key='qa', name='QA'))
        task = OperatingTask.objects.create(workspace=core, project=project, owner=self.user,
                                            title='Read', status=WorkStatus.READY, definition_of_done='Discuss')
        ResearchProject.objects.create(workspace=spaces['research'], owner=peer, title='Unrelated')
        self.assertEqual(studio_scope(peer), [])
        scope = studio_scope(self.user)
        self.assertEqual([p['id'] for p in scope], [project.pk])
        self.assertEqual(scope[0]['tasks'], [{'id': task.pk, 'title': task.title}])
        self.assertEqual(scope[0]['role'], 'owner')
        membership = WorkspaceMembership.objects.create(workspace=core, user=peer)
        grant = ProjectMembership.objects.create(project=project, user=peer, role='viewer')
        self.assertEqual([p['role'] for p in studio_scope(peer) if p['id']==project.pk], ['viewer'])
        grant.delete()
        self.assertNotIn(project.pk, [p['id'] for p in studio_scope(peer)])
        membership.delete()
        self.assertEqual(studio_scope(peer), [])

    @override_settings(PUBLIC_BASE_URL='https://graviquest.com', GRAVIQUEST_STAGING=False,
                       STAGING_RP_SECRET='s'*48, READLY_OIDC_CLIENT_SECRET='r'*48)
    def test_staging_rp(self):
        from . import staging_client as rp
        from .email_verification import mark_email_verified
        self.client.force_login(self.user)
        verifier = 'x'*64
        query = dict(client_id=rp.CLIENT, response_type='code', scope='openid', state='state', nonce='nonce',
                     code_challenge_method='S256', code_challenge=_b64url(hashlib.sha256(verifier.encode()).digest()),
                     redirect_uri=rp.CALLBACK)
        url = '/api/oidc/authorize/'
        self.assertEqual(self.client.get(url, query).status_code, 403)
        mark_email_verified(self.user)
        with override_settings(GRAVIQUEST_STAGING=True):
            self.assertIsNone(rp.registration())
        for change in ({'scope':'openid email'}, {'nonce':''}, {'redirect_uri':'https://graviquest.com/'}):
            self.assertEqual(self.client.get(url, {**query, **change}).status_code, 400)
        code = parse_qs(urlparse(self.client.get(url, query)['Location']).query)['code'][0]
        body = dict(client_id=rp.CLIENT, redirect_uri=rp.CALLBACK, grant_type='authorization_code',
                    code=code, code_verifier=verifier, client_secret='s'*48)
        endpoint = '/api/oidc/token/'
        self.assertEqual(self.client.post(endpoint, {**body,'client_secret':'r'*48}).status_code, 401)
        token = self.client.post(endpoint,body).json()
        self.assertEqual(self.client.post(endpoint,body).status_code, 400)
        self.assertEqual(set(_decode_part(token['id_token'].split('.')[1])),
                         {'iss','sub','aud','exp','iat','auth_time','nonce'})
        def info():
            return self.client.get('/api/oidc/userinfo/', HTTP_AUTHORIZATION='Bearer '+token['access_token'])
        self.assertEqual(info().json(), {'sub':f'gravitas:{self.user.pk}'})
        self.client.logout()
        self.assertEqual(info().status_code,401)

    def test_guest_launch_preserves_folder_and_rechecks_entitlements(self):
        target = '/api/platform/nextcloud/sso/?next=%2Fapps%2Ffiles%2Ffiles%3Fdir%3D%252FResearch'
        self.assertEqual(self.client.get(target)['Location'], '/login?oidc_next=resume')
        self.ensure_identity.assert_not_called()
        self.client.force_login(self.user)
        self.assertEqual(self.client.get('/api/forum/resume/')['Location'], target)
        self.assertEqual(self.client.get(target).status_code, 403)
        self.ensure_identity.assert_not_called()
        self.allow_cloud()
        url = self.client.get(target)['Location']
        self.assertEqual(parse_qs(urlparse(url).query)['redirectUrl'], ['/apps/files/files?dir=%2FResearch'])

    @override_settings(GRAVIQUEST_STAGING=True, PUBLIC_BASE_URL='https://staging.graviquest.com',
                       GRAVITAS_OIDC_ISSUER='https://staging.graviquest.com/api/oidc',
                       GRAVITAS_OIDC_CLIENT_ID='gravitas-nextcloud-staging',
                       NEXTCLOUD_PUBLIC_URL='https://staging.graviquest.com/nextcloud')
    def test_cloud_subpath_and_environment_boundary(self):
        self.allow_cloud()
        self.client.force_login(self.user)
        launch = '/api/platform/nextcloud/sso/'
        for target, expected in [
            ('', '/nextcloud/index.php/apps/files/files'),
            ('/f/708', '/nextcloud/f/708'),
            ('/nextcloud/apps/notes/?note=3', '/nextcloud/apps/notes/?note=3'),
            ('https://staging.graviquest.com/nextcloud/apps/files/?dir=%2Fdocs#row',
             '/nextcloud/apps/files/?dir=%2Fdocs#row'),
            ('https://cloud.graviquest.com/f/9', '/nextcloud/index.php/apps/files/files'),
            ('/nextcloud/%2e%2e/admin', '/nextcloud/index.php/apps/files/files'),
            ('//other.invalid/path', '/nextcloud/index.php/apps/files/files'),
        ]:
            with self.subTest(target=target):
                url = self.client.get(launch, {'next':target})['Location']
                self.assertEqual(urlparse(url).path, '/nextcloud/index.php/apps/user_oidc/login/7')
                self.assertEqual(parse_qs(urlparse(url).query)['redirectUrl'], [expected])
        self.assertEqual(self.client.get(self._authorization_url()).status_code, 400)
        with override_settings(NEXTCLOUD_PUBLIC_URL='https://cloud.graviquest.com'):
            self.assertEqual(self.client.get(launch).status_code, 503)

    def test_workspace_return_is_local_and_one_use(self):
        start = '/api/auth/workspace/start/'
        for target in ['//external.invalid', '/workspace/../admin', '/workspace/%2e%2e/admin',
                       '/workspace\\external.invalid', 'https://staging.graviquest.com/workspace']:
            self.assertEqual(self.client.get(start, {'target':target}).status_code, 400)
        self.assertNotIn('pending_oidc', self.client.session)
        target = '/api/workspace-v2/studio/?view=board#task=42'
        self.assertEqual(self.client.get(start, {'target':target}).status_code, 302)
        self.client.force_login(self.user)
        first = self.client.get('/api/forum/resume/')
        self.assertEqual(self.client.get(first['Location'])['Location'], target)
        self.assertNotIn('pending_oidc', self.client.session)

    def test_logout_invalidates_pending_code_and_access_token(self):
        self.allow_cloud()
        self.client.force_login(self.user)
        def authorize():
            url = self.client.get(self._authorization_url())['Location']
            return parse_qs(urlparse(url).query)['code'][0]
        access = self._exchange(authorize()).json()['access_token']
        pending = authorize()
        self.client.post('/api/auth/logout/')
        self.assertEqual(self._exchange(pending).status_code, 400)
        self.assertEqual(self.client.get('/api/oidc/userinfo/', HTTP_AUTHORIZATION='Bearer '+access).status_code, 401)

    def test_ambiguous_request_and_invalid_verifier_are_rejected(self):
        url = self._authorization_url()
        for bad in (url+'&state=x', url.replace('nonce-123',''), url.replace('state-123','')):
            self.assertEqual(self.client.get(bad).status_code, 400)
        self.assertNotIn('pending_oidc', self.client.session)
        code = self._authorize()
        self.assertEqual(self._exchange(code, 'v'*64+'é').status_code, 400)
        with override_settings(NEXTCLOUD_PUBLIC_URL='https://staging.graviquest.com/nextcloud'):
            self.assertNotEqual(self._exchange(code).status_code, 200)
        self.assertEqual(self._exchange(code).status_code, 200)

    def test_parent_expiry_and_role_removal(self):
        from django.contrib.sessions.models import Session
        from django.utils import timezone
        from .layer_models import ModuleGrant
        code = self._authorize()
        grant = ModuleGrant.objects.get(user=self.user, module='research')
        grant.enabled = False
        grant.save()
        self.assertEqual(self._exchange(code).status_code, 400)
        grant.enabled = True
        grant.save()
        access = self._exchange(code).json()['access_token']
        Session.objects.filter(pk=self.client.session.session_key).update(expire_date=timezone.now())
        self.assertEqual(self.client.get('/api/oidc/userinfo/', HTTP_AUTHORIZATION='Bearer '+access).status_code, 401)

    @override_settings(READLY_OIDC_CLIENT_SECRET='r'*48, OPENEDX_OIDC_CLIENT_SECRET='m'*48,
                       OPENEDX_ENABLED=True, OPENEDX_LMS_URL='https://learn.graviquest.com')
    def test_app_logout_only_ends_originating_core_login(self):
        from django.test import Client
        from . import openedx_sso, readly_access
        from .email_verification import mark_email_verified
        mark_email_verified(self.user)
        other = Client()
        other.force_login(self.user)
        verifier = 'x'*64
        def issue(client, scope):
            cid, callback, secret = client
            response = self.client.get('/api/oidc/authorize/', dict(
                client_id=cid, redirect_uri=callback, response_type='code', scope=scope,
                nonce='nonce', state='state', code_challenge_method='S256',
                code_challenge=_b64url(hashlib.sha256(verifier.encode()).digest())))
            code = parse_qs(urlparse(response['Location']).query)['code'][0]
            payload = self.client.post('/api/oidc/token/', dict(client_id=cid, redirect_uri=callback,
                client_secret=secret, grant_type='authorization_code', code=code, code_verifier=verifier)).json()
            return _decode_part(payload['id_token'].split('.')[1])['sid']

        with override_settings(READLY_ALLOWED_CORE_IDS={str(self.user.pk)}):
            for source, scope in [('readly','logout'), ('openedx','global_logout')]:
                self.client.force_login(self.user)
                sessions = {'readly': issue(readly_access.registration(),'openid'),
                            'openedx': issue(openedx_sso.registration(),'openid email profile')}
                def status(app, action):
                    return other.post('/api/oidc/'+app+'/', {'session': sessions[app], 'scope': action},
                                      HTTP_AUTHORIZATION='Bearer '+('r' if app=='readly' else 'm')*48).json()
                self.assertTrue(status(source,'session')['active'])
                self.assertFalse(status(source,scope)['active'])
                self.assertFalse(self.client.get('/api/auth/me/').json()['authenticated'])
                self.assertTrue(other.get('/api/auth/me/').json()['authenticated'])
                for app in sessions:
                    self.assertFalse(status(app,'session')['active'])


@override_settings(
    GRAVIQUEST_STAGING=False,
    PUBLIC_BASE_URL='https://graviquest.com',
    GRAVITAS_OIDC_ISSUER='https://graviquest.com/api/oidc',
    GRAVITAS_OIDC_CLIENT_ID='gravitas-nextcloud',
    GRAVITAS_OIDC_CLIENT_SECRET='test-cloud-client',
    NEXTCLOUD_PUBLIC_URL='https://cloud.graviquest.com',
    NEXTCLOUD_OIDC_PROVIDER_ID='7',
    NEXTCLOUD_OIDC_LOGOUT_ENABLED=True,
    GRAVITAS_FORUM_URL='',
)
class NextcloudLogoutTests(TestCase):
    issuer = 'https://graviquest.com/api/oidc'
    origin = 'https://cloud.graviquest.com'
    end = '/api/oidc/end-session/'
    client_id = 'gravitas-nextcloud'

    def setUp(self):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption())
        config = override_settings(GRAVITAS_OIDC_PRIVATE_KEY_B64=base64.b64encode(pem).decode())
        config.enable()
        self.addCleanup(config.disable)
        self.user = User.objects.create_user(username='researcher', email='researcher@example.com')
        from .email_verification import mark_email_verified
        from .layer_models import ModuleGrant
        mark_email_verified(self.user)
        ModuleGrant.objects.update_or_create(user=self.user, module='research', defaults={'enabled': True})
        identity = patch('core.oidc_provider.nextcloud_bridge.ensure_user',
                         return_value=SimpleNamespace(username='existing-nextcloud-user'))
        identity.start()
        self.addCleanup(identity.stop)
        self.client.force_login(self.user)

    def issue_hint(self, browser):
        callback = self.origin + '/apps/user_oidc/code'
        response = browser.get('/api/oidc/authorize/', {
            'client_id': self.client_id, 'redirect_uri': callback, 'response_type': 'code',
            'scope': 'openid', 'nonce': 'nextcloud-nonce', 'state': 'nextcloud-state',
        })
        self.assertEqual(response.status_code, 302)
        code = parse_qs(urlparse(response['Location']).query)['code'][0]
        response = browser.post('/api/oidc/token/', {
            'client_id': self.client_id, 'client_secret': 'test-cloud-client',
            'redirect_uri': callback, 'grant_type': 'authorization_code', 'code': code,
        })
        self.assertEqual(response.status_code, 200)
        return response.json()['id_token']

    def test_core_logout_targets_only_the_issuing_nextcloud_session(self):
        from django.test import Client
        from .nextcloud_oidc_logout import EVENT, retry_pending

        other = Client()
        other.force_login(self.user)
        hint = self.issue_hint(self.client)
        other_hint = self.issue_hint(other)
        sid = _decode_part(hint.split('.')[1])['sid']
        self.assertNotEqual(sid, _decode_part(other_hint.split('.')[1])['sid'])
        with patch('core.nextcloud_oidc_logout.requests.post',
                   side_effect=[SimpleNamespace(status_code=503), SimpleNamespace(status_code=200)]) as post:
            with self.captureOnCommitCallbacks(execute=True):
                self.client.post('/api/auth/logout/')
            retry_pending()
            self.assertEqual(post.call_count, 2)
        url = post.call_args.args[0]
        self.assertEqual(url, self.origin + '/index.php/apps/user_oidc/backchannel-logout/gravitas')
        self.assertFalse(post.call_args.kwargs['allow_redirects'])
        claims = _decode_part(post.call_args.kwargs['data']['logout_token'].split('.')[1])
        self.assertEqual((claims['aud'], claims['iss'], claims['sid'], claims['events']),
                         (self.client_id, self.issuer, sid, {EVENT: {}}))
        self.assertNotIn('nonce', claims)
        self.assertTrue(other.get('/api/auth/me/').json()['authenticated'])

    def test_nextcloud_hint_only_ends_its_bound_core_login(self):
        from django.test import Client

        external = Client()
        external.force_login(self.user)
        hint = self.issue_hint(self.client)
        params = {'client_id': self.client_id, 'id_token_hint': hint,
                  'post_logout_redirect_uri': self.origin + '/'}
        discovery = self.client.get('/api/oidc/.well-known/openid-configuration').json()
        self.assertEqual(discovery['end_session_endpoint'], self.issuer + '/end-session/')
        self.assertEqual(external.get(self.end, params).status_code, 303)
        self.assertTrue(external.get('/api/auth/me/').json()['authenticated'])
        self.assertEqual(self.client.get(self.end, {**params, 'post_logout_redirect_uri':
                                                   'https://staging.graviquest.com/nextcloud/'}).status_code, 400)
        with patch('core.nextcloud_oidc_logout.requests.post', return_value=SimpleNamespace(status_code=200)):
            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(self.client.get(self.end, params).status_code, 303)
        self.assertFalse(self.client.get('/api/auth/me/').json()['authenticated'])
        self.assertTrue(external.get('/api/auth/me/').json()['authenticated'])
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(self.end, params).status_code, 303)
        self.assertTrue(self.client.get('/api/auth/me/').json()['authenticated'])

    def test_explicit_flag_and_production_issuer_are_required(self):
        for overrides in (
            {'GRAVIQUEST_STAGING': True},
            {'NEXTCLOUD_OIDC_PROVIDER_ID': ''},
            {'NEXTCLOUD_PUBLIC_URL': 'https://staging.graviquest.com/nextcloud'},
            {'GRAVITAS_OIDC_CLIENT_ID': 'gravitas-nextcloud-staging'},
            {'NEXTCLOUD_OIDC_LOGOUT_ENABLED': False},
            {'GRAVITAS_OIDC_ISSUER': 'https://staging.graviquest.com/api/oidc'},
        ):
            with self.subTest(**overrides), override_settings(**overrides):
                discovery = self.client.get('/api/oidc/.well-known/openid-configuration').json()
                self.assertNotIn('end_session_endpoint', discovery)
                self.assertEqual(self.client.get(self.end).status_code, 404)

    def test_retry_attempts_other_pending_sessions_after_a_failure(self):
        from .nextcloud_oidc_logout import PENDING, retry_pending

        self.issue_hint(self.client)
        self.issue_hint(self.client)
        self.client.post('/api/auth/logout/')
        with patch('core.nextcloud_oidc_logout.requests.post',
                   side_effect=[SimpleNamespace(status_code=503), SimpleNamespace(status_code=200)]) as post:
            retry_pending()
        self.assertEqual(post.call_count, 2)
        self.assertEqual(OIDCAccessToken.objects.filter(scope=PENDING).count(), 1)

    def test_hint_is_not_a_bearer_or_a_cross_user_logout(self):
        from django.test import Client

        hint = self.issue_hint(self.client)
        response = self.client.get('/api/oidc/userinfo/', HTTP_AUTHORIZATION='Bearer ' + hint)
        self.assertEqual(response.status_code, 401)
        other = Client()
        other.force_login(User.objects.create_user(username='other'))
        params = {'client_id': self.client_id, 'id_token_hint': hint,
                  'post_logout_redirect_uri': self.origin + '/'}
        self.assertEqual(other.get(self.end, params).status_code, 303)
        self.assertTrue(other.get('/api/auth/me/').json()['authenticated'])
        self.assertTrue(self.client.get('/api/auth/me/').json()['authenticated'])
        params['client_id'] = [self.client_id, self.client_id]
        self.assertEqual(self.client.get(self.end, params).status_code, 400)

    def test_existing_logout_job_retries_only_relevant_session(self):
        from django.core.management import call_command
        from .nextcloud_oidc_logout import PENDING

        self.issue_hint(self.client)
        self.client.post('/api/auth/logout/')
        with patch('core.nextcloud_oidc_logout.requests.post', return_value=SimpleNamespace(status_code=200)) as send:
            with override_settings(GRAVIQUEST_STAGING=True):
                call_command('process_forum_logouts')
            send.assert_not_called()
            call_command('process_forum_logouts')
            send.assert_called_once()
            self.assertFalse(OIDCAccessToken.objects.filter(scope=PENDING).exists())

    def test_expired_cloud_parent_without_logout_is_recovered(self):
        from datetime import timedelta
        from django.contrib.sessions.models import Session
        from django.test import Client
        from django.utils import timezone
        from .nextcloud_oidc_logout import retry_pending

        sibling = Client()
        sibling.force_login(self.user)
        hint = self.issue_hint(self.client)
        self.issue_hint(sibling)
        expired = timezone.now() - timedelta(seconds=10)
        Session.objects.filter(session_key=self.client.session.session_key).update(expire_date=expired)
        OIDCAccessToken.objects.filter(token_hash=hashlib.sha256(hint.encode()).hexdigest()).update(
            expires_at=expired + timedelta(days=1))
        with patch('core.nextcloud_oidc_logout.requests.post', return_value=SimpleNamespace(status_code=200)) as send:
            with override_settings(GRAVIQUEST_STAGING=True):
                retry_pending()
            send.assert_not_called()
            retry_pending()
            retry_pending()
            send.assert_called_once()
            claims = _decode_part(send.call_args.kwargs['data']['logout_token'].split('.')[1])
            self.assertEqual(claims['sid'], _decode_part(hint.split('.')[1])['sid'])
        self.assertTrue(sibling.get('/api/auth/me/').json()['authenticated'])

    def test_deleted_cloud_parent_is_recovered_without_ending_live_sibling(self):
        from django.contrib.sessions.models import Session
        from django.test import Client

        stale, sibling = Client(), Client()
        for browser in (stale, sibling):
            browser.force_login(self.user)
        old = self.issue_hint(stale)
        self.issue_hint(sibling)
        current = self.issue_hint(self.client)
        Session.objects.filter(session_key=stale.session.session_key).delete()
        with patch('core.nextcloud_oidc_logout.requests.post', return_value=SimpleNamespace(status_code=200)) as send:
            with self.captureOnCommitCallbacks(execute=True):
                self.client.post('/api/auth/logout/')
            sids = [_decode_part(call.kwargs['data']['logout_token'].split('.')[1])['sid']
                    for call in send.call_args_list]
            self.assertEqual(sids, [_decode_part(token.split('.')[1])['sid'] for token in (current, old)])
        self.assertTrue(sibling.get('/api/auth/me/').json()['authenticated'])

    def test_timer_moves_past_renewed_parent_to_expired_login(self):
        from datetime import timedelta
        from django.contrib.sessions.models import Session
        from django.test import Client
        from django.utils import timezone
        from .nextcloud_oidc_logout import SESSION, retry_pending

        expired = Client()
        expired.force_login(self.user)
        self.issue_hint(self.client)
        old = self.issue_hint(expired)
        now = timezone.now()
        Session.objects.filter(session_key=expired.session.session_key).delete()
        # The first parent was renewed after its hint was recorded.
        OIDCAccessToken.objects.filter(scope=SESSION).update(expires_at=now + timedelta(hours=23))
        with patch('core.nextcloud_oidc_logout.requests.post', return_value=SimpleNamespace(status_code=200)) as send:
            retry_pending(limit=1)
            send.assert_not_called()
            retry_pending(limit=1)
            retry_pending(limit=1)
            send.assert_called_once()
            claims = _decode_part(send.call_args.kwargs['data']['logout_token'].split('.')[1])
            self.assertEqual(claims['sid'], _decode_part(old.split('.')[1])['sid'])
        self.assertTrue(self.client.get('/api/auth/me/').json()['authenticated'])

    def test_timer_revisits_failed_delivery_after_next_batch(self):
        from django.contrib.sessions.models import Session
        from .nextcloud_oidc_logout import PENDING, SESSION, retry_pending

        hints = [self.issue_hint(self.client) for _ in range(2)]
        Session.objects.filter(session_key=self.client.session.session_key).delete()
        OIDCAccessToken.objects.filter(scope=SESSION).update(scope=PENDING)
        responses = [SimpleNamespace(status_code=status) for status in (503, 200, 200)]
        with patch('core.nextcloud_oidc_logout.requests.post', side_effect=responses) as send:
            for count in range(1, 4):
                retry_pending(limit=1)
                self.assertEqual(send.call_count, count)
            sent = [_decode_part(call.kwargs['data']['logout_token'].split('.')[1])['sid']
                    for call in send.call_args_list]
            self.assertEqual(sent, [_decode_part(hint.split('.')[1])['sid'] for hint in hints + hints[:1]])
        self.assertFalse(OIDCAccessToken.objects.filter(scope=PENDING).exists())

    def test_timer_recovers_deleted_parent_before_recorded_expiry(self):
        from django.contrib.sessions.models import Session
        from django.test import Client
        from .nextcloud_oidc_logout import retry_pending

        active = Client()
        active.force_login(self.user)
        self.issue_hint(active)
        gone = self.issue_hint(self.client)
        Session.objects.filter(session_key=self.client.session.session_key).delete()
        with patch('core.nextcloud_oidc_logout.requests.post', return_value=SimpleNamespace(status_code=200)) as send:
            for _ in range(3):
                retry_pending(limit=1)
            send.assert_called_once()
            claims = _decode_part(send.call_args.kwargs['data']['logout_token'].split('.')[1])
            self.assertEqual(claims['sid'], _decode_part(gone.split('.')[1])['sid'])
        self.assertTrue(active.get('/api/auth/me/').json()['authenticated'])

    @override_settings(GRAVIQUEST_STAGING=True, PUBLIC_BASE_URL='https://staging.graviquest.com',
                       GRAVITAS_OIDC_ISSUER='https://staging.graviquest.com/api/oidc',
                       GRAVITAS_OIDC_CLIENT_ID='gravitas-nextcloud-staging',
                       NEXTCLOUD_PUBLIC_URL='https://staging.graviquest.com/nextcloud')
    def test_isolated_staging_expiry_only_targets_bound_login(self):
        from datetime import timedelta
        from django.contrib.sessions.models import Session
        from django.core.management import call_command
        from django.test import Client
        from django.utils import timezone
        from .nextcloud_oidc_logout import enabled
        self.origin = 'https://staging.graviquest.com/nextcloud'
        self.client_id = 'gravitas-nextcloud-staging'
        self.assertTrue(enabled())
        for wrong in ({'NEXTCLOUD_PUBLIC_URL': 'https://cloud.graviquest.com'},
                      {'NEXTCLOUD_OIDC_LOGOUT_ENABLED': False}, {'GRAVIQUEST_STAGING': False},
                      {'GRAVITAS_OIDC_CLIENT_ID': 'gravitas-nextcloud'},
                      {'GRAVITAS_OIDC_ISSUER': 'https://graviquest.com/api/oidc'}):
            with override_settings(**wrong):
                self.assertFalse(enabled())
        sibling = Client()
        sibling.force_login(self.user)
        self.issue_hint(sibling)
        hint = self.issue_hint(self.client)
        params = dict(client_id=self.client_id, post_logout_redirect_uri='https://cloud.graviquest.com/')
        self.assertEqual(self.client.get(self.end, params).status_code, 400)
        Session.objects.filter(session_key=self.client.session.session_key).update(
            expire_date=timezone.now() - timedelta(seconds=1))
        with patch('core.nextcloud_oidc_logout.requests.post', return_value=SimpleNamespace(status_code=200)) as send:
            call_command('process_nextcloud_logouts')
            call_command('process_nextcloud_logouts')
            send.assert_called_once()
            self.assertEqual(send.call_args.args[0], self.origin + '/index.php/apps/user_oidc/backchannel-logout/gravitas-staging')
            claims = _decode_part(send.call_args.kwargs['data']['logout_token'].split('.')[1])
            self.assertEqual(claims['sid'], _decode_part(hint.split('.')[1])['sid'])
        self.assertTrue(sibling.get('/api/auth/me/').json()['authenticated'])
