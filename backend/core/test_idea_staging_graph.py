"""Regression for the deployed QA migration names and the new additive work."""
from django.db.migrations import AddField
from django.db.migrations.loader import MigrationLoader
from django.test import SimpleTestCase, override_settings


class StagingGraphTests(SimpleTestCase):
    @override_settings(MIGRATION_MODULES={'core': 'core.staging_migrations'})
    def test_qa_replacements_keep_the_prior_history_and_require_real_new_tables(self):
        loader = MigrationLoader(None)
        graph = loader.graph
        sync = ('core', '0154_idea_bank_bidirectional_sync')
        end = ('core', '0155_studio_shared_calendars')
        self.assertEqual(graph.leaf_nodes('core'), [end])
        plan = graph.forwards_plan(end)
        self.assertEqual(loader.disk_migrations[end].dependencies, [sync])
        self.assertEqual(plan, graph.forwards_plan(sync) + [end])
        for old, new in [
            ('0133_pulsar_observation', '0114_pulsar_observation'),
            ('0135_pulsar_feedback', '0115_pulsar_feedback'),
            ('0144_topic_essay_event_sync', '0117_topic_essay_event_sync'),
            ('0144_annotation_forum_sync', '0150_annotation_forum_sync'),
            ('0145_annotation_forum_publication_recovery', '0151_annotation_forum_publication_recovery'),
            ('0146_annotation_forum_votes', '0152_annotation_forum_votes'),
        ]:
            key = ('core', new)
            self.assertIn(key, plan)
            self.assertEqual(loader.replacements[key].replaces, [('core', old)])
        self.assertNotIn(('core', '0116_pulsar_production_budget'),
                         graph.forwards_plan(('core', '0149_essay_cover_snapshot')))
        for name in ('0116_pulsar_production_budget', '0153_studio_note_source', sync[1], end[1]):
            self.assertIn(('core', name), plan)
            self.assertNotIn(('core', name), loader.replacements)

        # This step must only add independent empty collections to existing profiles.
        operation, = loader.disk_migrations[end].operations
        self.assertIsInstance(operation, AddField)
        self.assertEqual((operation.model_name, operation.name), ('workspaceprofile', 'studio_calendars'))
        self.assertEqual(operation.field.get_internal_type(), 'JSONField')
        self.assertEqual(operation.field.get_default(), [])
        self.assertIsNot(operation.field.get_default(), operation.field.get_default())
