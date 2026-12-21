from types import SimpleNamespace
from unittest.mock import Mock

from django.test import SimpleTestCase

from .annotation_forum_worker import SyncError, _native_like, _set_native_like


class NativeLikeDelivery(SimpleTestCase):
    target = SimpleNamespace(discourse_post_id=42, discourse_topic_id=7)
    plain = dict(id=42, topic_id=7, post_type=1, actions_summary=[{'id': 2, 'can_act': True}])
    liked = dict(plain, actions_summary=[{'id': 2, 'acted': True}])

    def test_write_and_read_back_as_same_member(self):
        for before, after, desired, method in [(self.plain, self.liked, True, 'POST'),
                                               (self.liked, self.plain, False, 'DELETE')]:
            forum = Mock()
            forum.request.side_effect = [before, {}, after]
            _set_native_like(forum, self.target, 'member', desired)
            calls = forum.request.call_args_list
            self.assertEqual([call.args[0] for call in calls], ['GET', method, 'GET'])
            self.assertTrue(all(call.kwargs['actor'] == 'member' for call in calls))

    def test_delayed_confirmation_does_not_duplicate_like(self):
        forum = Mock()
        forum.request.side_effect = [self.plain, {}, self.plain, self.liked]
        with self.assertRaisesRegex(SyncError, 'forum_reaction_unconfirmed'):
            _set_native_like(forum, self.target, 'member', True)
        _set_native_like(forum, self.target, 'member', True)
        self.assertEqual([c.args[0] for c in forum.request.call_args_list], ['GET', 'POST', 'GET', 'GET'])

    def test_uncertain_state_cannot_erase_a_local_like(self):
        for fields in [dict(id=43), dict(topic_id=8), dict(hidden=True), dict(actions_summary=None),
                       dict(actions_summary=[]), dict(actions_summary=[{'id': 2, 'acted': 'false'}])]:
            forum = Mock()
            forum.request.return_value = dict(self.plain, **fields)
            with self.assertRaises(SyncError):
                _native_like(forum, self.target, 'member')
            forum.request.assert_called_once()
