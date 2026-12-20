"""Negative archive tests for the recovery tool, no production/secret access."""
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest

spec = importlib.util.spec_from_file_location("restore_drill", Path(__file__).with_name("restore-drill.py"))
restore = importlib.util.module_from_spec(spec)
spec.loader.exec_module(restore)


def add(t, name, payload):
    obj = tarfile.TarInfo(name)
    obj.size = len(payload)
    t.addfile(obj, io.BytesIO(payload))


def fixture(path, malicious=False):
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:") as doc:
        add(doc, "documents/sample.md" if not malicious else "documents/../escape.md", b"# Synthetic")
    files = {name: b"fixture" for name in restore.FILES - {"manifest.json"}}
    files["documents.tar"] = data.getvalue()
    files["manifest.json"] = json.dumps({
        "format": "readly-backup-v1",
        "files": {n: hashlib.sha256(v).hexdigest() for n, v in files.items()},
    }).encode()
    with tarfile.open(path, "w") as t:
        for name, value in files.items():
            add(t, name, value)


class RecoveryVerifierTest(unittest.TestCase):
    def test_require_complete_team_schema_after_pilot(self):
        self.assertIsNone(restore.check_teams(lambda _: [], False))
        for tables in ([], ["reading_libraries"]):
            with self.assertRaises(ValueError):
                restore.check_teams(lambda _: tables, True)

    def test_no_dangling_replies_or_exposed_private_notes(self):
        for errors in (0, 1):
            def query(sql):
                if sql == restore.TEAM_CHECKS:
                    return [json.dumps([1, 7, 0, 0, 0, errors])]
                return restore.TEAM_TABLES
            if errors:
                with self.assertRaises(ValueError):
                    restore.check_teams(query, True)
            else:
                self.assertEqual(restore.check_teams(query, True), [1, 7])

    def test_restore_file_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "fixture.tar"
            fixture(source)
            dest = root / "unpack"
            dest.mkdir()
            restore.unpack(source, dest)
            self.assertEqual((dest / "restored/documents/sample.md").read_text(), "# Synthetic")

    def test_traversal_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "fixture.tar"
            fixture(source, True)
            dest = root / "unpack"
            dest.mkdir()
            with self.assertRaises(ValueError):
                restore.unpack(source, dest)
            self.assertFalse((dest / "restored/escape.md").exists())


if __name__ == "__main__":
    unittest.main()
