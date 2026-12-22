import os
from pathlib import Path
import tempfile
import unittest

from qa_window import prepare


class ReleaseWindowTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.marker = self.root / 'qa-release'

    def renew(self):
        prepare(self.root, 'a'*40, 'b'*40, '123', os.getuid())

    def test_create_and_prevent_replay(self):
        self.renew()
        self.assertEqual(self.marker.read_text(), 'a'*40 + '\n')
        self.assertEqual(self.marker.stat().st_mode & 0o777, 0o600)
        self.marker.unlink()
        with self.assertRaises(FileExistsError):
            self.renew()
        self.assertFalse(self.marker.exists())

    def test_keep_existing(self):
        self.marker.write_text('a'*40)
        self.marker.chmod(0o600)
        before = self.marker.stat().st_ino
        self.renew()
        self.assertEqual(self.marker.stat().st_ino, before)

    def test_reject_unsafe_and_mismatched(self):
        self.marker.write_text('b'*40)
        self.marker.chmod(0o600)
        with self.assertRaises(SystemExit):
            self.renew()
        self.marker.write_text('a'*40)
        self.marker.chmod(0o644)
        with self.assertRaises(SystemExit):
            self.renew()
        self.marker.unlink()
        self.marker.symlink_to(self.root / 'missing')
        with self.assertRaises(SystemExit):
            self.renew()

    def test_hold(self):
        (self.root / 'qa-hold').touch()
        with self.assertRaises(SystemExit):
            self.renew()
        self.assertFalse(self.marker.exists())
