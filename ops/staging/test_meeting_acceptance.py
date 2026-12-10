from copy import deepcopy
from importlib import import_module
from unittest import TestCase
from unittest.mock import Mock, patch


acceptance = import_module('meeting-acceptance-481')


class MeetingCleanupTests(TestCase):
    def setUp(self):
        self.title = 'QA #481 · Synthetic meeting · Actions 123/1'
        self.meeting = {
            'id': 'weekly:10:2026-12-10', 'real_id': 30, 'seriesId': '10', 'title': self.title,
            'owner': {'id': 42}, 'google': None, 'participant_ids': [],
        }
        self.state = {
            'actor': {'id': 42}, 'meetings': [self.meeting],
            'meeting_series': [{'id': '10', 'firstId': self.meeting['id'], 'title': self.title}],
        }
        self.session = Mock()

    def test_rerun_reclaims_current_and_earlier_attempts_from_the_same_run(self):
        with patch.dict(acceptance.os.environ, {
            'GITHUB_REPOSITORY': 'hsdarestani/gravitas', 'GITHUB_RUN_ID': '123', 'GITHUB_RUN_ATTEMPT': '2',
        }):
            titles = acceptance.run_titles()
        self.assertEqual(titles, [self.title, self.title[:-1] + '2'])
        unrelated = {**self.meeting, 'real_id': 31, 'title': self.title + ' different'}
        self.state['meetings'].append(unrelated)
        after = {**self.state, 'meetings': [unrelated], 'meeting_series': []}
        self.session.call.side_effect = [self.state, {'ok': True}, after]
        acceptance.cleanup(self.session, titles)
        self.session.call.assert_any_call('/api/operating/meetings/30/', 'DELETE')
        self.assertEqual(self.session.call.call_count, 3)

    def test_refuses_to_delete_a_series_with_another_occurrence(self):
        additional = deepcopy(self.meeting)
        additional.update({'id': 'weekly:10:2026-12-17', 'real_id': 31, 'title': 'A changed meeting'})
        self.state['meetings'].append(additional)
        self.session.call.return_value = self.state
        with self.assertRaisesRegex(RuntimeError, 'series was changed'):
            acceptance.cleanup(self.session, [self.title])
        self.session.call.assert_called_once_with(acceptance.WORKSPACE + 'state/')
