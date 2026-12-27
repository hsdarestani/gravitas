import json
import time
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from . import staging_signin as s


@override_settings(GRAVIQUEST_STAGING=True, PUBLIC_BASE_URL=s.SITE, STAGING_RP_SECRET='u'*48,
                   SESSION_COOKIE_SECURE=True, SESSION_COOKIE_DOMAIN=None,
                   MIDDLEWARE=[*settings.MIDDLEWARE,'core.staging_signin.check_session'])
class LoginTests(TestCase):
    def setUp(self):
        from .email_verification import mark_email_verified
        self.member = get_user_model().objects.create_user(username='member',email='member@example.test')
        mark_email_verified(self.member)
        self.sub = 'gravitas:700'
        self.config = override_settings(STAGING_RP_LINKS=json.dumps([[self.sub,self.member.pk]]))
        self.config.enable()
        self.addCleanup(self.config.disable)
        self.callback = urlsplit(s.CALLBACK).path

    def test_denied(self):
        for config in [dict(GRAVIQUEST_STAGING=False),dict(STAGING_RP_LINKS='[]'),
                       dict(STAGING_RP_LINKS='[["gravitas:1",1],["gravitas:2",1]]')]:
            with override_settings(**config):
                self.assertEqual(self.client.get(s.START).status_code,403)
        self.client.get(s.START)
        self.assertEqual(self.client.get(self.callback,{'state':'wrong','code':'x'}).status_code,403)
        self.assertNotIn('core_pending',self.client.session)

    def complete(self, sub=None, aud=None):
        target = urlsplit(self.client.get(s.START)['Location'])
        self.assertEqual(target.netloc,'graviquest.com')
        params = parse_qs(target.query)
        key = rsa.generate_private_key(public_exponent=65537,key_size=2048)
        jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
        now = int(time.time())
        raw = jwt.encode(dict(iss=s.ISSUER,aud=aud or s.CLIENT,sub=sub or self.sub,
                              nonce=params['nonce'][0],iat=now,exp=now+600),
                         key,algorithm='RS256',headers={'kid':'test'})
        with patch.object(s,'fetch',side_effect=[{'id_token':raw,'access_token':'test'},
                {'keys':[{**jwk,'kid':'test'}]}, {'sub':self.sub}]):
            return self.client.get(self.callback,{'state':params['state'][0],'code':'x'})

    def test_no_provisioning(self):
        count = get_user_model().objects.count()
        self.assertEqual(self.complete(sub='gravitas:701').status_code,403)
        self.assertEqual(self.complete(aud='readly-web').status_code,403)
        self.assertEqual(get_user_model().objects.count(),count)
        self.assertNotIn('_auth_user_id',self.client.session)

    def test_core_signin_resumes_existing_forum_challenge(self):
        session = self.client.session
        pending = {'sso': 'server-held-test-challenge', 'sig': 'server-held-test-signature'}
        session['forum_pending_sso'] = pending
        session.save()
        response = self.complete()
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], '/api/forum/resume/')
        self.assertEqual(self.client.session['forum_pending_sso'], pending)
        self.assertEqual(int(self.client.session['_auth_user_id']), self.member.pk)

    def test_member_and_revocation(self):
        self.assertEqual(self.complete().status_code,302)
        self.assertEqual(int(self.client.session['_auth_user_id']),self.member.pk)
        self.member.refresh_from_db()
        self.assertFalse(self.member.is_staff or self.member.is_superuser)
        with patch.object(s.time,'time',return_value=time.time()+40),patch.object(s,'active',return_value=False):
            self.client.get('/api/auth/me/')
        self.assertNotIn('_auth_user_id',self.client.session)

    def test_unverified_local_account_cannot_be_linked(self):
        self.member.groups.clear()
        self.assertEqual(self.complete().status_code,403)
        self.assertNotIn('_auth_user_id',self.client.session)

    def test_return_to_original_workspace_after_core_login(self):
        self.client.get('/api/auth/workspace/start/', {'target':'/workspace-v2#task=42'})
        response = self.complete()
        self.assertEqual(response['Location'], '/api/forum/resume/')
        resume = self.client.get(response['Location'])
        self.assertEqual(self.client.get(resume['Location'])['Location'], '/workspace-v2#task=42')

    def test_unlink(self):
        self.assertEqual(self.complete().status_code,302)
        with override_settings(STAGING_RP_LINKS='[]'):
            self.client.get('/api/auth/me/')
        self.assertNotIn('_auth_user_id',self.client.session)

    def test_expired_session(self):
        self.assertEqual(self.complete().status_code,302)
        session = self.client.session
        binding = session['core_link']
        binding[2] = int(time.time()) - 1
        session['core_link'] = binding
        session.save()
        self.client.get('/api/auth/me/')
        self.assertNotIn('_auth_user_id',self.client.session)
