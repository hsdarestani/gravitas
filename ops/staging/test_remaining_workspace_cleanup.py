"""Regression tests for the staging cleanup manifest's primary-key boundary."""

from contextlib import redirect_stdout
from decimal import Decimal
import importlib.util
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from uuid import UUID


script = Path(__file__).with_name('remaining-workspace-cleanup.py')
spec = importlib.util.spec_from_file_location('remaining_workspace_cleanup', script)
cleanup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cleanup)


class ManifestSerializationTests(unittest.TestCase):
    def test_stringifies_non_native_keys_in_both_manifest_sections(self):
        fixture_uuid = UUID('00000000-0000-4000-8000-000000000001')
        keys = [fixture_uuid, Decimal('2.5'), 17, 'fixture-key']
        records = [
            {'model': 'core.fixture', 'pk': pk, 'sha256': 'fingerprint', 'evidence': 'fixture'}
            for pk in keys
        ]
        exclusions = {('core.ambiguous', pk): 'needs_review' for pk in keys}

        with self.assertRaisesRegex(TypeError, 'Object of type UUID is not JSON serializable'):
            json.dumps({'records': records})

        manifest = json.loads(cleanup.serialize_manifest('staging-revision', records, exclusions))
        expected = [str(fixture_uuid), '2.5', 17, 'fixture-key']
        self.assertEqual([row['pk'] for row in manifest['records']], expected)
        self.assertEqual([row['pk'] for row in manifest['private_findings']], expected)
        self.assertEqual(manifest['remaining'], {'core.ambiguous:needs_review': 4})
        self.assertEqual(manifest['records'][0]['sha256'], 'fingerprint')
        self.assertIs(records[0]['pk'], fixture_uuid)
        self.assertIn(('core.ambiguous', fixture_uuid), exclusions)

    def test_reports_json_type_without_private_traceback_content(self):
        with TemporaryDirectory() as directory:
            log = Path(directory) / 'selector.log'
            log.write_text('Traceback (most recent call last):\n'
                           '  File "<stdin>", line 353, in main\n'
                           '    private record data\n'
                           'TypeError: Object of type UUID is not JSON serializable\n')
            output = io.StringIO()
            with redirect_stdout(output):
                cleanup.report_failure('previous_selection', log)
        summary = json.loads(output.getvalue())
        self.assertEqual(summary['cause'], 'manifest_value_not_json_serializable')
        self.assertEqual(summary['json_rejected_type'], 'UUID')
        self.assertEqual(summary['source_line'], 353)
        self.assertNotIn('private record data', output.getvalue())


if __name__ == '__main__':
    unittest.main()
