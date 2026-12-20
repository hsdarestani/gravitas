"""Use an isolated migrated PostgreSQL test DB. All changes roll back."""

import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import psycopg

from ops.studio_release import projection as p


class TestManifest(unittest.TestCase):
    def test_exact_rehearsal(self):
        self.assertEqual(sum(p.PINS["counts"].values()), 1822)
        self.assertEqual(p.PINS["counts"]["researchproject"], 15)
        self.assertEqual(p.PINS["counts"]["operatingtask"], 83)
        self.assertEqual(p.PINS["counts"]["workspacestudiogoogleevent"], 419)
        self.assertRaises(ValueError, p.table, "workspace")
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / f"plan-{p.RUN}"
            root.mkdir()
            for name in p.PINS["sha256"]:
                (root / name).write_bytes(b"{}")
            self.assertRaisesRegex(ValueError, "changed rehearsal", p.evidence, root)


class TestRollback(unittest.TestCase):
    def test_transactional_sequence_and_receipt(self):
        self.assertEqual(os.environ.get("PGDATABASE"), "gq_offline")
        record = {
            "id": 8024,
            "password": "!",
            "is_active": False,
            "is_staff": False,
            "is_superuser": False,
            "date_joined": "2025-01-01T00:00:00Z",
            "last_login": None,
            "username": "test-inactive",
            "first_name": "",
            "last_name": "",
            "email": "inactive@example.test",
        }
        grouped = {"auth_user": [record]}
        with psycopg.connect("", autocommit=True) as db, db.cursor() as c:

            def snapshot():
                c.execute(
                    "SELECT last_value,is_called,(SELECT count(*) FROM auth_user) FROM auth_user_id_seq"
                )
                return c.fetchone()

            start = snapshot()
            for attempt in range(2):
                with db.transaction(force_rollback=True):
                    self.assertTrue(p.stage_rows(c, grouped))
                    p.insert_rows(c, grouped)
                    self.assertFalse(p.stage_rows(c, grouped))
                    self.assertEqual(snapshot(), (8025, False, start[2] + 1))
                    c.execute(
                        "SELECT is_active,is_staff,is_superuser FROM auth_user WHERE id=8024"
                    )
                    self.assertEqual(c.fetchone(), (False, False, False))
                self.assertEqual(start, snapshot())
            with db.transaction(force_rollback=True):
                c.execute(
                    "INSERT INTO auth_user SELECT * FROM jsonb_populate_record(NULL::auth_user, %s::jsonb)",
                    (json.dumps(record),),
                )
                self.assertTrue(p.stage_rows(c, grouped))
                with self.assertRaisesRegex(ValueError, "occupied native key"):
                    p.insert_rows(c, grouped)
            self.assertEqual(start, snapshot())


class TestFiles(unittest.TestCase):
    def test_exact_native_bytes_only(self):
        import hashlib
        import io
        import tarfile
        from unittest.mock import patch

        from ops.studio_release import files

        path = files.clean("__groupfolders/42/project.md")
        pending = {
            path: (
                {"id": 4, "target_project_id": 900},
                4,
                hashlib.sha256(b"good").hexdigest(),
            )
        }
        for payload in (b"good", b"diff", None):
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w") as archive:
                if payload is not None:
                    info = tarfile.TarInfo("data/" + str(path))
                    info.size = len(payload)
                    archive.addfile(info, io.BytesIO(payload))
            buf.seek(0)
            with patch.object(
                files, "SOURCE_ARCHIVE", hashlib.sha256(buf.getvalue()).hexdigest()
            ):
                if payload == b"good":
                    self.assertEqual(
                        files.inspect_archive(buf, pending)[0]["source"], 4
                    )
                else:
                    self.assertRaises(ValueError, files.inspect_archive, buf, pending)
        for path in ("/absolute", "../relative", "data/../../file"):
            self.assertRaises(ValueError, files.clean, path)
