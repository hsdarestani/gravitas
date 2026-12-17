import hashlib
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase

from . import topic_essay_stage_upload as intake


class StageIntakeTests(SimpleTestCase):
    def test_exact_package_only_and_no_overwrite(self):
        raw = b'test-private-package'
        def upload(content):
            return SimpleUploadedFile('ignored.zip', content)
        with tempfile.TemporaryDirectory() as folder:
            spool = Path(folder)
            with patch.object(intake, 'BUNDLE_SIZE', len(raw)), patch.object(
                    intake, 'BUNDLE_SHA', hashlib.sha256(raw).hexdigest()):
                self.assertTrue(intake._verified_spool(spool))
                self.assertFalse(intake._receive(upload(b'x' * len(raw)), spool))
                self.assertEqual(list(spool.iterdir()), [])
                self.assertTrue(intake._receive(upload(raw), spool))
                self.assertFalse(intake._receive(upload(raw), spool))
                self.assertEqual((spool / 'bundle.zip').read_bytes(), raw)
                self.assertEqual(len(list(spool.iterdir())), 1)
