from copy import deepcopy
from importlib import import_module
from unittest import TestCase
from unittest.mock import patch


performance = import_module('workspace-performance-452')


class WorkspaceFixtureCleanupTests(TestCase):
    revision = 'a' * 40
    task_title = 'QA-Workspace-api-123-1-aaaaaaa-1'
    note_body = 'QA-Workspace-note-123-1-aaaaaaa-1'

    def setUp(self):
        self.state = {
            'actor': {'id': 42}, 'meetings': [],
            'areas': [{'id': 9, 'owner_id': 42, 'name': 'QA #452 · Managed staging (42)'}],
            'projects': [{'id': 27, 'owner_id': 42, 'process_id': 9, 'can_edit': True, 'archived': False,
                          'title': 'QA #452 · Managed performance (42)',
                          'notes': [{'id': '81', 'body': self.note_body, 'parentId': None, 'actor': '42'}]}],
            'tasks': [{'id': 73, 'title': self.task_title, 'project_id': 27}],
        }
        self.task = {'task': {'project_id': 27, 'title': self.task_title, 'owner': {'id': 42},
                              'description': 'Persisted synthetic edit', 'definition_of_done': 'Fixture persists',
                              'status': 'ready',
                              'source_metadata': {'studio_create_actor': 42,
                                                  'studio_create_key': performance.fixture_client_id(self.task_title)}},
                     'hierarchy': {'children': []}, 'can_delete': True}
        self.note = {'item': {'project_id': 27, 'body': self.note_body, 'kind': 'note', 'has_download': False,
                              'permissions': {'can_edit': True},
                              'metadata': {'studio_note': True, 'studio_client_id': performance.fixture_client_id(self.note_body)}}}

    def test_recovers_both_fixture_types_and_checks_their_absence(self):
        replies = [self.state, self.task, self.note,
                   {'environment': 'staging', 'revision': self.revision}, {'ok': True}, {'error': 'task_not_found'},
                   {'environment': 'staging', 'revision': self.revision}, {'ok': True}, {'error': 'not_found'}]
        with patch.object(performance, 'call', side_effect=replies) as call:
            performance.cleanup_fixtures(self.revision)
        call.assert_any_call('/api/operating/task-board/73/', method='DELETE')
        call.assert_any_call('/api/platform/resources/81/', method='DELETE')
        call.assert_any_call('/api/platform/resources/81/', expected=404)

    def test_preserves_task_with_matching_title_and_different_create_id(self):
        task = deepcopy(self.task)
        task['task']['source_metadata']['studio_create_key'] = 'ordinary-browser-write'
        with patch.object(performance, 'call', side_effect=[self.state, task]) as call:
            with self.assertRaisesRegex(RuntimeError, 'could not be verified'):
                performance.cleanup_fixtures(self.revision)
        self.assertEqual(call.call_count, 2)

    def test_preserves_test_note_with_a_regular_reply(self):
        self.state['projects'][0]['notes'].append({'id': '82', 'body': 'Team discussion', 'parentId': '81', 'actor': '43'})
        with patch.object(performance, 'call', return_value=self.state) as call:
            with self.assertRaisesRegex(RuntimeError, 'reply outside the test'):
                performance.cleanup_fixtures(self.revision)
        call.assert_called_once_with(performance.STATE)

    def test_preserves_fixture_task_with_team_content(self):
        task = deepcopy(self.task)
        task['task']['description'] = 'Team decision from QA'
        with patch.object(performance, 'call', side_effect=[self.state, task]) as call:
            with self.assertRaisesRegex(RuntimeError, 'could not be verified'):
                performance.cleanup_fixtures(self.revision)
        self.assertEqual(call.call_count, 2)
