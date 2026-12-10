from importlib import import_module
from io import BytesIO
import json
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch


cleanup = import_module('workspace-cleanup-apply')


class CleanupManifestTests(TestCase):
    revision = 'a' * 40

    def parse(self, records, revision=None):
        raw = json.dumps({'revision': revision or self.revision, 'records': records}).encode()
        with patch.object(cleanup.sys, 'stdin', SimpleNamespace(buffer=BytesIO(raw))):
            return cleanup.manifest(self.revision)

    def test_reads_specific_staging_task(self):
        records = [{'model': 'core.operatingtask', 'pk': 135}]
        self.assertEqual(self.parse(records), records)

    def test_rejects_stale_revision_and_duplicate_identity(self):
        record = {'model': 'core.operatingtask', 'pk': 135}
        with self.assertRaises(ValueError):
            self.parse([record], 'b' * 40)
        with self.assertRaises(ValueError):
            self.parse([record, record])

    def test_audit_and_integration_models_cannot_be_targets(self):
        for label in ('core.activityevent', 'core.projectauditevent', 'core.canonicalfilerevision',
                      'core.workspacestudiogooglecalendar', 'admin.logentry'):
            with self.subTest(label=label), self.assertRaises(ValueError):
                self.parse([{'model': label, 'pk': 1}])
