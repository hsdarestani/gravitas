"""Transactional native half of Studio promotion. The caller owns the outer transaction.

Accept only the private plan whose digests were published by the successful
rehearsal. A fresh, isolated production restore supplies the reference cursor.
No writes to source, no updates to previous data, no implicit upserts.
"""

import json
import re
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path

from psycopg import sql

PINS = json.loads(Path(__file__).with_name("rehearsal.json").read_text())
RUN = PINS["run"]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def evidence(root):
    require(
        root.resolve() == root and root.name == f"plan-{RUN}",
        "unexpected evidence root",
    )
    data = {}
    for filename, digest in PINS["sha256"].items():
        path = root / filename
        require(path.is_file() and not path.is_symlink(), "invalid evidence file")
        raw = path.read_bytes()
        require(sha256(raw).hexdigest() == digest, "changed rehearsal evidence")
        data[filename] = json.loads(raw)
    return data


def prepare(data):
    decisions = data["decisions.json"]
    ids = decisions["ids"]
    require(ids["workspace"] == {"2": 75, "3": 75}, "wrong Core mapping")
    require(
        decisions["eligible_record_counts"] == PINS["counts"], "changed model totals"
    )
    held = data["final-dispositions.json"]["records"]
    require(
        Counter(r["action"] for r in held) == {"migrate": 2, "exclude": 111},
        "held count",
    )
    require(
        {(r["model"], r["id"]) for r in held if r["action"] == "migrate"}
        == {("objectpolicy", 59), ("objectpolicy", 60)},
        "changed exclusions",
    )
    grouped = defaultdict(list)
    for model, source, row in data["verified-projection-input.json"]:
        require(isinstance(row.get("id"), int) and row["id"] > 0, "missing native key")
        grouped[model].append(row)
    require(
        {k: len(v) for k, v in grouped.items()} == PINS["counts"],
        "changed input counts",
    )
    for model, rows in grouped.items():
        require(len({r["id"] for r in rows}) == len(rows), "duplicate destination")
        require(
            all(r.get("workspace_id", 75) in (None, 75) for r in rows),
            "unexpected workspace",
        )
    (historical,) = grouped["auth_user"]
    require(
        historical["email"].strip().casefold() == "info@graviquest.com"
        and historical["username"] == "historic-studio-2-4"
        and historical["password"] == "!"
        and all(
            historical[k] is False for k in ("is_active", "is_staff", "is_superuser")
        )
        and historical["last_login"] is None,
        "unsafe historical identity",
    )
    for model in ("accessgrant", "projectmembership"):
        require(
            not any(r["user_id"] == historical["id"] for r in grouped[model]),
            "inactive grant",
        )
    require(
        not any(r["pending_push"] for r in grouped["workspacestudiogoogleevent"]),
        "calendar writes",
    )
    (cal,) = grouped["workspacestudiogooglecalendar"]
    require(
        not any(cal[k] for k in ("sync_token", "watch_token_digest", "watch_channel")),
        "live calendar",
    )
    files = data["protected-studio-files.json"]
    require(
        len(files) == 140
        and len({f["id"] for f in files}) == 140
        and all(
            ids["researchproject"][str(f["project_id"])] == f["target_project_id"]
            for f in files
        ),
        "file scope",
    )
    return dict(grouped)


def table(model):
    require(model in PINS["counts"], "unreviewed table")
    return sql.Identifier("public", model if model == "auth_user" else "core_" + model)


def compare_reference(cursor, original, ids):
    # The reference is the immutable production input to the rehearsal. Prevent
    # an account replacement, disabled user, new policy or retyped object from
    # turning an approved reference into a new privilege.
    require(
        cursor.connection is not original.connection, "independent reference required"
    )
    users = [pk for k, pk in ids["auth_user"].items() if k != "4"]
    for statement, args in (
        (
            "SELECT id, username, email, date_joined, is_active FROM auth_user WHERE id=ANY(%s) ORDER BY id",
            (users,),
        ),
        ("SELECT id, owner_id, organization_id FROM core_workspace WHERE id=75", ()),
        (
            "SELECT workspace_id FROM core_workspaceprofile WHERE purpose='core' ORDER BY 1",
            (),
        ),
        (
            "SELECT id, app_label, model FROM django_content_type WHERE id=ANY(%s) ORDER BY id",
            (list(ids["django_content_type"].values()),),
        ),
        (
            "SELECT id,user_id,google_email,calendar_id FROM core_googlecalendarconnection WHERE id=ANY(%s) ORDER BY id",
            (list(ids["googlecalendarconnection"].values()),),
        ),
    ):
        original.execute(statement, args)
        before = original.fetchall()
        cursor.execute(statement, args)
        require(
            before == cursor.fetchall() and before,
            "external identity or Core reference drift",
        )
    cursor.execute(
        "SELECT workspace_id FROM core_workspaceprofile WHERE purpose='core'"
    )
    require(cursor.fetchall() == [(75,)], "Core changed")


def stage_rows(cur, grouped):
    # Run inside an explicit transaction. All receipts, row writes and sequence
    # restarts are transactional. Never use setval, which survives a rollback.
    cur.execute("SET LOCAL lock_timeout = '4s'")
    cur.execute("SET LOCAL statement_timeout = '60s'")
    cur.execute("SET LOCAL search_path = pg_catalog, public")
    cur.execute("SELECT pg_advisory_xact_lock(%s)", (RUN,))
    cur.execute("SET CONSTRAINTS ALL DEFERRED")
    cur.execute(
        "LOCK TABLE core_workspace, core_workspaceprofile, django_content_type, "
        "core_googlecalendarconnection, core_tasknotificationpreference, core_sharelink, "
        "core_accessrequest, core_entitylink IN SHARE ROW EXCLUSIVE MODE"
    )
    for model in sorted(grouped):
        cur.execute(
            sql.SQL("LOCK TABLE {} IN SHARE ROW EXCLUSIVE MODE").format(table(model))
        )
    cur.execute("""CREATE TABLE IF NOT EXISTS public.studio_import_receipt
                   (run bigint PRIMARY KEY, digest text NOT NULL, applied_at timestamptz NOT NULL DEFAULT now())""")
    cur.execute("SELECT digest FROM public.studio_import_receipt WHERE run=%s", (RUN,))
    receipt = cur.fetchone()
    digest = PINS["sha256"]["verified-projection-input.json"]
    if receipt:
        require(receipt == (digest,), "conflicting migration receipt")
        return False
    return True


def insert_rows(cur, grouped):
    for model, rows in sorted(grouped.items()):
        name = table(model)
        tmp = sql.Identifier("input_" + model)
        cur.execute(sql.SQL("SELECT * FROM {} LIMIT 0").format(name))
        columns = {c.name for c in cur.description}
        require(all(set(row) == columns for row in rows), "schema mismatch in " + model)
        cur.execute(
            sql.SQL(
                "CREATE TEMP TABLE {} ON COMMIT DROP AS SELECT * FROM "
                "jsonb_populate_recordset(NULL::{}, %s::jsonb)"
            ).format(tmp, name),
            (json.dumps(rows, allow_nan=False),),
        )
        cur.execute(
            sql.SQL("SELECT 1 FROM {} JOIN {} USING(id) LIMIT 1").format(tmp, name)
        )
        require(not cur.fetchone(), "occupied native key in " + model)
        for link, prefix in (
            ("objectpolicy", ""),
            ("accessgrant", ""),
            ("sharelink", ""),
            ("accessrequest", ""),
            ("entitylink", "source_"),
            ("entitylink", "target_"),
        ):
            cur.execute(
                sql.SQL(
                    "SELECT 1 FROM {} a JOIN django_content_type ct ON ct.id=a.{} "
                    "JOIN {} i ON i.id=a.{} WHERE ct.model=%s AND ct.app_label=%s LIMIT 1"
                ).format(
                    sql.Identifier("core_" + link),
                    sql.Identifier(prefix + "content_type_id"),
                    tmp,
                    sql.Identifier(prefix + "object_id"),
                ),
                (
                    "user" if model == "auth_user" else model,
                    "auth" if model == "auth_user" else "core",
                ),
            )
            require(not cur.fetchone(), "reserved generic reference in " + model)
    for model in sorted(grouped, key=lambda x: (x != "auth_user", x)):
        name = table(model)
        tmp = sql.Identifier("input_" + model)
        cur.execute(
            sql.SQL("INSERT INTO {} OVERRIDING SYSTEM VALUE SELECT * FROM {}").format(
                name, tmp
            )
        )
        require(cur.rowcount == len(grouped[model]), "incomplete insert")
        cur.execute(
            sql.SQL(
                "SELECT to_jsonb(i) FROM {} i EXCEPT SELECT to_jsonb(a) FROM {} a JOIN {} i USING(id)"
            ).format(tmp, name, tmp)
        )
        require(not cur.fetchone(), "row mismatch")
        cur.execute(
            "SELECT n.nspname, c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
            "WHERE c.oid=pg_get_serial_sequence(%s, 'id')::regclass",
            (name.as_string(cur),),
        )
        namespace, sequence = cur.fetchone()
        require(
            namespace == "public" and re.fullmatch(r"[a-z0-9_]+", sequence),
            "unexpected sequence",
        )
        seq = sql.Identifier(namespace, sequence)
        cur.execute(
            sql.SQL(
                "SELECT greatest((SELECT max(id) FROM {}),last_value)+1 FROM {}"
            ).format(name, seq)
        )
        cur.execute(
            sql.SQL("ALTER SEQUENCE {} RESTART WITH {}").format(
                seq, sql.Literal(cur.fetchone()[0])
            )
        )
    cur.execute("SET CONSTRAINTS ALL IMMEDIATE")
    cur.execute(
        "INSERT INTO public.studio_import_receipt(run,digest) VALUES(%s,%s)",
        (RUN, PINS["sha256"]["verified-projection-input.json"]),
    )


def project(destination, reference, root, *, verify_native_files):
    """Call from a protected release transaction with workers and writers stopped.

    A raised exception rolls back rows, receipt and sequence changes. The outer
    release transaction must also roll back if subsequent acceptance fails.
    """
    data = evidence(root)
    rows = prepare(data)
    with (
        destination.transaction(),
        destination.cursor() as cur,
        reference.cursor() as old,
    ):
        if not stage_rows(cur, rows):
            return "already applied"
        compare_reference(cur, old, data["decisions.json"]["ids"])
        cur.execute(
            "SELECT 1 FROM auth_user WHERE lower(trim(email))='info@graviquest.com' LIMIT 1"
        )
        require(not cur.fetchone(), "historical identity conflict")
        insert_rows(cur, rows)
        require(
            verify_native_files(cur, data) is True,
            "file readback or ACL reconciliation incomplete",
        )
    return "verified"
