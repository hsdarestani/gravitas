import os
import runpy
from unittest.mock import patch

from django.core.exceptions import ImproperlyConfigured
from django.test import SimpleTestCase


class WorkspaceStagingSettingsTests(SimpleTestCase):
    def settings_for(self, **overrides):
        env = {
            'GQ_STAGING_DB_PASSWORD': 'test-database-password',
            'GQ_STAGING_DB_HOST': 'postgres-staging',
            'GQ_STAGING_SECRET_KEY': 'test-django-key',
            'GQ_STAGING_NEXTCLOUD_INTERNAL_URL': 'http://nextcloud-staging:80',
            'GQ_STAGING_NEXTCLOUD_PUBLIC_URL': 'https://staging.graviquest.com/nextcloud',
            'GQ_STAGING_NEXTCLOUD_ADMIN_USER': 'test-staging-admin',
            'GQ_STAGING_NEXTCLOUD_ADMIN_PASSWORD': 'test-nextcloud-password',
            'GQ_STAGING_NEXTCLOUD_OIDC_PROVIDER_ID': '1',
            'GQ_STAGING_OIDC_CLIENT_SECRET': 'test-oidc-secret',
            'GQ_STAGING_OIDC_PRIVATE_KEY_B64': 'dGVzdA==',
            'WORKSPACE_STUDIO_ENABLED': '1',
            'DJANGO_DB_NAME': 'gravitas',
            'NEXTCLOUD_PUBLIC_URL': 'https://cloud.graviquest.com',
            'DJANGO_ALLOWED_HOSTS': 'graviquest.com',
        }
        with patch.dict(os.environ, {**env, **overrides}, clear=True):
            return runpy.run_module('gravitas_backend.workspace_staging_settings')

    def test_staging_uses_its_own_sessions_data_and_origin(self):
        config = self.settings_for()
        self.assertTrue(config['WORKSPACE_STUDIO_ENABLED'])
        self.assertFalse(config['DEBUG'])
        self.assertEqual(config['ALLOWED_HOSTS'], ['staging.graviquest.com'])
        self.assertEqual(config['SESSION_COOKIE_NAME'], 'gravitas_staging_sessionid')
        self.assertEqual(config['CSRF_COOKIE_NAME'], 'gravitas_staging_csrftoken')
        self.assertEqual(config['DATABASES']['default']['NAME'], 'gravitas_workspace_staging')
        self.assertEqual(config['NEXTCLOUD_PUBLIC_URL'], 'https://staging.graviquest.com/nextcloud')
        self.assertEqual(config['CORE_UPLOAD_ROOT'].parent, config['STAGING_STATE'])

    def test_rejects_missing_staging_settings_and_production_nextcloud(self):
        with self.assertRaisesMessage(ImproperlyConfigured, 'GQ_STAGING_DB_PASSWORD'):
            self.settings_for(GQ_STAGING_DB_PASSWORD='')
        for url in ('https://cloud.graviquest.com', 'http://127.0.0.1:8081'):
            with self.subTest(url=url), self.assertRaises(ImproperlyConfigured):
                self.settings_for(GQ_STAGING_NEXTCLOUD_INTERNAL_URL=url)
        with self.assertRaises(ImproperlyConfigured):
            self.settings_for(GQ_STAGING_NEXTCLOUD_PUBLIC_URL='https://cloud.graviquest.com')

    def test_shared_openedx_uses_only_staging_credentials_and_approved_keys(self):
        config = self.settings_for(
            OPENEDX_ENABLED='1',
            OPENEDX_CLIENT_ID='production-client',
            OPENEDX_CLIENT_SECRET='production-secret',
            OPENEDX_INTERNAL_URL='http://127.0.0.1:8181',
        )
        self.assertFalse(config['OPENEDX_ENABLED'])
        self.assertEqual(config['OPENEDX_CLIENT_ID'], '')
        self.assertEqual(config['OPENEDX_CLIENT_SECRET'], '')
        self.assertEqual(config['OPENEDX_INTERNAL_URL'], 'https://learn.graviquest.com')
        self.assertEqual(config['OPENEDX_CMS_URL'], 'https://studio.graviquest.com')

        with self.assertRaisesMessage(ImproperlyConfigured, 'GQ_STAGING_OPENEDX_CLIENT_ID'):
            self.settings_for(GQ_STAGING_OPENEDX_ENABLED='1')
        credentials = {
            'GQ_STAGING_OPENEDX_ENABLED': '1',
            'GQ_STAGING_OPENEDX_CLIENT_ID': 'stage-client',
            'GQ_STAGING_OPENEDX_CLIENT_SECRET': 'stage-secret',
        }
        with self.assertRaisesMessage(ImproperlyConfigured, 'GQ_STAGING_OPENEDX_COURSE_KEYS'):
            self.settings_for(**credentials, GQ_STAGING_OPENEDX_COURSE_KEYS='course-v1:GraviQuest+Live+2026')
        key = 'course-v1:GraviQuestStaging+Test+2026'
        config = self.settings_for(**credentials, GQ_STAGING_OPENEDX_COURSE_KEYS=key)
        self.assertEqual(config['OPENEDX_STAGING_COURSE_KEYS'], {key})
        self.assertTrue(config['OPENEDX_ENABLED'])
        self.assertEqual(config['OPENEDX_CLIENT_ID'], 'stage-client')
        self.assertEqual(config['OPENEDX_CLIENT_SECRET'], 'stage-secret')

    def test_readly_never_inherits_a_production_or_nextcloud_secret(self):
        self.assertEqual(self.settings_for(READLY_OIDC_CLIENT_SECRET='p'*48)['READLY_OIDC_CLIENT_SECRET'], '')
        self.assertEqual(self.settings_for(GQ_STAGING_READLY_OIDC_CLIENT_SECRET='r'*48)['READLY_OIDC_CLIENT_SECRET'], 'r'*48)
        for secret in ['short', 'p'*48, 's'*48]:
            with self.assertRaises(ImproperlyConfigured):
                self.settings_for(GQ_STAGING_READLY_OIDC_CLIENT_SECRET=secret,
                                  GQ_STAGING_OIDC_CLIENT_SECRET='s'*48, READLY_OIDC_CLIENT_SECRET='p'*48)
