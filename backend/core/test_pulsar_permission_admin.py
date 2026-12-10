from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase

from .layer_admin_api import PULSAR_PERMISSIONS
from .layer_models import ActivityEvent
from .platform_runtime_v3 import ensure_platform_workspaces


class PulsarPermissionAdminTests(TestCase):
    def setUp(self):
        users = get_user_model().objects
        self.owner = users.create_user('pulsar-owner@example.test')
        ensure_platform_workspaces(self.owner)
        self.superuser = users.create_user('pulsar-super@example.test', is_superuser=True, is_staff=True)
        self.path = f'/api/platform/admin/users/{self.owner.pk}/'

    def patch_permissions(self, values):
        return self.client.patch(self.path, {'pulsar_permissions': values}, content_type='application/json')

    def test_owner_cannot_self_grant(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.patch_permissions({PULSAR_PERMISSIONS[0]: True}).status_code, 403)

    def test_superuser_can_independently_grant_and_revoke_with_audit(self):
        self.client.force_login(self.superuser)
        first, second = PULSAR_PERMISSIONS
        self.assertEqual(self.patch_permissions({first: True, second: False}).status_code, 200)
        state = self.client.get(self.path).json()['pulsar_permissions']
        self.assertTrue(state[first]['direct'])
        self.assertFalse(state[second]['direct'])
        self.assertEqual(self.patch_permissions({first: False, second: True}).status_code, 200)
        self.assertEqual(ActivityEvent.objects.filter(action='pulsar.permissions_updated').count(), 2)
        self.assertEqual(self.patch_permissions({first: 'false'}).status_code, 400)
        self.assertEqual(self.patch_permissions({'add_user': True}).status_code, 400)

    def test_one_time_bootstrap_preserves_later_revocation(self):
        call_command('bootstrap_pulsar_permissions', user_id=self.owner.pk)
        self.client.force_login(self.superuser)
        first = PULSAR_PERMISSIONS[0]
        self.assertEqual(self.patch_permissions({first: False}).status_code, 200)
        call_command('bootstrap_pulsar_permissions', user_id=self.owner.pk)
        self.assertFalse(self.client.get(self.path).json()['pulsar_permissions'][first]['direct'])
        self.assertEqual(ActivityEvent.objects.filter(action='pulsar.permissions_bootstrapped').count(), 1)
