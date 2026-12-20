"""Offline, isolated Readly restore rehearsal. Never connects to production."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
import uuid

FILES = {"postgres.dump", "documents.tar", "web.env", "db.env",
         "release.json", "release-SHA256SUMS", "postgres-image", "manifest.json"}


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def run(*args, **kw):
    return subprocess.run(args, check=True, timeout=600, **kw)


def unpack(path, root):
    with tarfile.open(path, "r:") as t:
        members = t.getmembers()
        if len(members) != len(FILES) or {m.name for m in members} != FILES or not all(m.isfile() for m in members):
            raise ValueError("unexpected backup archive")
        for member in members:
            with t.extractfile(member) as incoming, (root / member.name).open("xb") as outgoing:
                shutil.copyfileobj(incoming, outgoing)
    manifest = json.loads((root / "manifest.json").read_text())
    if manifest["format"] != "readly-backup-v1" or set(manifest["files"]) != FILES-{"manifest.json"}:
        raise ValueError("invalid backup manifest")
    for name, expected in manifest["files"].items():
        if sha(root / name) != expected:
            raise ValueError("backup file checksum mismatch")
    with tarfile.open(root / "documents.tar", "r:") as t:
        seen = set()
        for member in t.getmembers():
            parts = PurePosixPath(member.name).parts
            if (not parts or parts[0] != "documents" or ".." in parts or
                    not (member.isfile() or member.isdir()) or member.name in seen):
                raise ValueError("unsafe document archive")
            seen.add(member.name)
        # Restore into a newly-created directory; Python 3.12+ data filter
        # independently prevents traversal and special file types.
        t.extractall(root / "restored", filter="data")



TEAM_TABLES = {"reading_libraries", "reading_members", "reading_invitations", "reading_records"}
# Query only counts. Do not copy document text or authentication data out of the drill.
TEAM_CHECKS = """
SELECT json_build_array(
  (SELECT count(*) FROM reading_libraries),
  (SELECT count(*) FROM reading_records),
  (SELECT count(*) FROM reading_libraries l
    WHERE l.version < 1 OR (l.project='' AND
      (SELECT count(*) FROM reading_members m WHERE m.library=l.id AND m.role='owner')<>1)
       OR (l.project='' AND l.task<>'')),
  (SELECT count(*) FROM reading_members m LEFT JOIN reading_libraries l ON m.library=l.id
    WHERE l.id IS NULL OR l.project<>'' OR m.role NOT IN ('owner','editor','commenter','viewer')),
  (SELECT count(*) FROM reading_invitations i LEFT JOIN reading_libraries l ON i.library=l.id
    WHERE l.id IS NULL OR l.project<>'' OR i.role NOT IN ('editor','commenter','viewer')
       OR EXISTS (SELECT 1 FROM reading_members m WHERE m.library=i.library AND m.subject=i.subject)),
  (SELECT count(*) FROM reading_records r LEFT JOIN reading_libraries l ON l.id=r.library
    LEFT JOIN reading_records d ON d.library=r.library AND d.id=r.payload->>'document' AND d.kind='share'
    LEFT JOIN reading_records p ON p.library=r.library AND p.id=r.payload->>'parent'
    LEFT JOIN reading_records c ON c.library=r.library AND c.id=r.payload->>'collection'
    WHERE l.id IS NULL OR (r.kind='private' AND (r.audience='' OR r.audience<>r.author))
       OR (r.kind='notice' AND r.audience='')
       OR (r.kind NOT IN ('private','notice') AND r.audience<>'')
       OR (r.kind IN ('assign','progress','note','reply','private') AND d.id IS NULL)
       OR (r.kind='reply' AND (p.id IS NULL OR p.kind NOT IN ('note','reply')
          OR p.payload->>'document' IS DISTINCT FROM r.payload->>'document'))
       OR (r.kind='share' AND coalesce(r.payload->>'collection','')<>'' AND
           (c.id IS NULL OR c.kind<>'collection')))
)
"""


def check_teams(query, required):
    present = set(query("SELECT tablename FROM pg_tables WHERE schemaname='public'")) & TEAM_TABLES
    if not present and not required:
        return None
    if present != TEAM_TABLES:
        raise ValueError("incomplete collaboration schema")
    totals = json.loads(query(TEAM_CHECKS)[0])
    if len(totals) != 6 or any(type(n) is not int or n < 0 for n in totals) or any(totals[2:]):
        raise ValueError("collaboration integrity failed")
    return totals[:2]


def drill(args):
    if not re.fullmatch(r"[0-9a-f]{64}", args.sha256) or sha(args.archive) != args.sha256:
        raise ValueError("delivered archive checksum mismatch")
    if os.environ.get("DOCKER_HOST") or os.environ.get("DOCKER_CONTEXT"):
        raise ValueError("remote Docker context forbidden")
    context = run("docker", "context", "inspect", stdout=subprocess.PIPE, text=True)
    if not json.loads(context.stdout)[0]["Endpoints"]["docker"]["Host"].startswith(("unix://", "npipe://")):
        raise ValueError("local Docker is required")
    with tempfile.TemporaryDirectory(prefix="readly-restore-", dir=args.scratch) as tmp:
        root = Path(tmp)
        raw = root / "decrypted.tar"
        run("age", "-d", "-i", str(args.identity), "-o", str(raw), str(args.archive),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        unpack(raw, root)
        image = (root / "postgres-image").read_text().strip()
        if not re.fullmatch(r"postgres@sha256:[0-9a-f]{64}", image):
            raise ValueError("invalid PostgreSQL image")
        # The exact compatible official image must be present on the trusted
        # recovery computer before the drill. No network or published ports.
        run("docker", "image", "inspect", image, stdout=subprocess.DEVNULL)
        name = "readly-restore-" + uuid.uuid4().hex
        try:
            run("docker", "run", "-d", "--network", "none", "--name", name,
                "--memory", "512m", "--cpus", "1", "--pids-limit", "128",
                "-e", "POSTGRES_HOST_AUTH_METHOD=trust", "-e", "POSTGRES_DB=readly",
                image, stdout=subprocess.DEVNULL)
            for _ in range(60):
                check = subprocess.run(["docker", "exec", name, "pg_isready", "-h", "127.0.0.1", "-U", "postgres", "-d", "readly"],
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if check.returncode == 0:
                    break
                time.sleep(2)
            else:
                raise RuntimeError("disposable PostgreSQL not ready")
            with (root / "postgres.dump").open("rb") as dump:
                run("docker", "exec", "-i", name, "pg_restore", "--exit-on-error", "--no-owner",
                    "--no-privileges", "-U", "postgres", "-d", "readly",
                    stdin=dump, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            # Validate catalog rows refer to restored regular documents and
            # avoid displaying document names/content, credentials or account rows.
            sql = "SELECT namespace,import_id,relative_path FROM library_documents"
            records = run("docker", "exec", name, "psql", "-XqAt", "-U", "postgres",
                          "-d", "readly", "-c", "SELECT row_to_json(x) FROM (" + sql + ") x",
                          stdout=subprocess.PIPE, text=True).stdout.splitlines()
            def query(sql):
                return run("docker", "exec", name, "psql", "-XqAt", "-U", "postgres",
                           "-d", "readly", "-v", "ON_ERROR_STOP=1", "-c", sql,
                           stdout=subprocess.PIPE, text=True).stdout.splitlines()
            release = json.loads((root / "release.json").read_text())
            totals = check_teams(query, release.get("tag") != "readly-web-v0.3.1")
            if totals is not None:
                print("restored_team_libraries=%d restored_team_records=%d" % tuple(totals))
            documents = root / "restored" / "documents"
            for record in records:
                r = json.loads(record)
                if not re.fullmatch(r"[0-9a-f]{64}", r["namespace"]) or not re.fullmatch(r"[0-9a-f]{32}", r["import_id"]):
                    raise ValueError("invalid restored catalog namespace")
                base = documents / "libraries" / r["namespace"] / "imports" / r["import_id"]
                file = base / r["relative_path"]
                if file.resolve() != file or not file.is_file() or not file.is_relative_to(base):
                    raise ValueError("restored catalog and document storage mismatch")
            print("READLY_ENCRYPTED_RESTORE_REHEARSAL_OK")
            print("archive_sha256=" + args.sha256)
            print("restored_documents=" + str(len(records)))
        finally:
            subprocess.run(["docker", "rm", "-v", "-f", name], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=60)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--archive", type=Path, required=True)
    p.add_argument("--sha256", required=True)
    p.add_argument("--identity", type=Path, required=True)
    p.add_argument("--scratch", type=Path, required=True, help="Trusted encrypted local scratch directory")
    args = p.parse_args()
    os.umask(0o077)
    try:
        drill(args)
    except Exception as e:
        print("READLY_RESTORE_FAILED:" + type(e).__name__)
        raise SystemExit(1)
