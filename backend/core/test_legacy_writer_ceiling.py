from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings
from . import cloud, nextcloud_bridge
from .canonical_acl import desired_rules


@override_settings(NEXTCLOUD_ADMIN_USER='service-admin', NEXTCLOUD_ADMIN_PASSWORD='test-only')
class LegacyWriterCeilingTests(SimpleTestCase):
    def setUp(self):
        self.project = SimpleNamespace(pk=270)
        self.group = cloud.project_group_id(self.project)
        self.team = {'id': 42, 'group_id': self.group, 'mount_point': cloud.project_mountpoint(self.project)}
        self.roles = {'manager': 'manage', 'editor': 'edit'}
        self.members = {*self.roles, 'service-admin'}
        self.acl = desired_rules(self.group, self.roles, 'project')

    def test_mixed_roles_stay_read_only_without_native_calls(self):
        with patch('core.nextcloud_bridge.cloud.group_users') as members:
            self.assertFalse(nextcloud_bridge._sync_legacy_all_writer_ceiling(
                self.project, self.team, {'manager': 'manage', 'viewer': 'view'}))
        members.assert_not_called()

    def test_authorized_unrestricted_writers_get_no_share_ceiling(self):
        with patch('core.nextcloud_bridge.project_users', return_value=[object()]), \
             patch('core.platform_access.can_edit', return_value=True), \
             patch('core.nextcloud_bridge.Collection.objects.filter', return_value=[]), \
             patch('core.nextcloud_bridge.KnowledgeResource.objects.filter', return_value=[]), \
             patch('core.cloud.group_users', return_value=self.members), \
             patch('core.cloud.list_team_folders', return_value=[{'id': 42, 'groups': {self.group: 1}}]), \
             patch('core.canonical_acl.read_acl', return_value={'rules': self.acl}), \
             patch('core.cloud._attach_permission_ceiling') as attach:
            self.assertTrue(nextcloud_bridge._sync_legacy_all_writer_ceiling(self.project, self.team, self.roles))
        attach.assert_called_once_with(42, self.group, 15)

    def test_unknown_native_member_blocks_elevation(self):
        with patch('core.nextcloud_bridge.project_users', return_value=[object()]), \
             patch('core.platform_access.can_edit', return_value=True), \
             patch('core.nextcloud_bridge.Collection.objects.filter', return_value=[]), \
             patch('core.nextcloud_bridge.KnowledgeResource.objects.filter', return_value=[]), \
             patch('core.cloud.group_users', return_value=self.members | {'unexpected'}), \
             patch('core.cloud._attach_permission_ceiling') as attach:
            self.assertFalse(nextcloud_bridge._sync_legacy_all_writer_ceiling(self.project, self.team, self.roles))
        attach.assert_not_called()

    def test_private_policy_blocks_elevation(self):
        with patch('core.nextcloud_bridge.project_users', return_value=[object()]), \
             patch('core.platform_access.can_edit', return_value=True), \
             patch('core.nextcloud_bridge.Collection.objects.filter', return_value=[object()]), \
             patch('core.nextcloud_bridge._visibility', return_value='private'), \
             patch('core.cloud._attach_permission_ceiling') as attach:
            self.assertFalse(nextcloud_bridge._sync_legacy_all_writer_ceiling(self.project, self.team, self.roles))
        attach.assert_not_called()

    def test_changed_membership_after_grant_rolls_back_ceiling(self):
        with patch('core.nextcloud_bridge.project_users', return_value=[object()]), \
             patch('core.platform_access.can_edit', return_value=True), \
             patch('core.nextcloud_bridge.Collection.objects.filter', return_value=[]), \
             patch('core.nextcloud_bridge.KnowledgeResource.objects.filter', return_value=[]), \
             patch('core.cloud.group_users', side_effect=[self.members, self.members | {'unexpected'}]), \
             patch('core.cloud.list_team_folders', return_value=[{'id': 42, 'groups': {self.group: 1}}]), \
             patch('core.canonical_acl.read_acl', return_value={'rules': self.acl}), \
             patch('core.cloud._attach_permission_ceiling') as attach:
            with self.assertRaisesMessage(cloud.CloudError, 'legacy_writer_access_changed_during_sync'):
                nextcloud_bridge._sync_legacy_all_writer_ceiling(self.project, self.team, self.roles)
        self.assertEqual([call.args for call in attach.call_args_list], [(42, self.group, 15), (42, self.group, 1)])
