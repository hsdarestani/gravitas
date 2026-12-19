#!/usr/bin/env python3
"""Targeted, read-only reconciliation of Studio rehearsal blockers from immutable backups."""
import hashlib
import json
import os
import re
import secrets
import subprocess as sp
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

BASE = Path("/var/backups/gravitas-studio-rehearsal-50332849420")
RES = BASE / "diagnostic-50347252480" / "resolution"
PLAN = BASE / "plan-50382581830"
CHECKS = {
    "stage.dump": "e84162b9b5b4b76dfc606945dfd1d586067945f014911e38aac9138f5ee7bc37",
    "prod.dump": "15ef46516cecdc9484b9f048485f577ce7bce136a027ccc594ac3455ae67150b",
}
EXCLUDED_PROJECTS = {1,2,3,4,5,6,7,8,9,10,11,14,20,22,26,27,29,30}
EXCLUDED_WORKSPACES = {12}
STUDIO_SCOPE = set("""researchproject researchprojectprofile projectmembership operatingprocess operatingtask operatingtaskpredecessor operatingtask_studio_contributors operatingtaskcomment operatingtaskcomment_mentions operatingtaskattachment operatingtaskchecklistitem operatingtaskworkflow operatingtaskexternallink operatingmilestone operatingmilestone_studio_linked_tasks operatingmeeting strategicobjective keyresult keyresultmilestone initiative objectpolicy accessgrant studiobankthread studiomaterial tasknotificationpreference""".split())

def read_json(path):
    if path.is_symlink() or not path.is_file():
        raise SystemExit("Missing or unsafe protected evidence: " + str(path.name))
    return json.loads(path.read_text(encoding="utf-8"))

def run(command, **kw):
    kw.setdefault("stderr", sp.PIPE)
    return sp.run(command, check=True, timeout=900, **kw)

def get(command):
    return run(command, stdout=sp.PIPE).stdout.decode().strip()

def query(dbs, env, sql):
    cli, db = dbs[env]
    wrapped = ("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY; "
               "SET LOCAL statement_timeout='45s'; SET LOCAL lock_timeout='3s';\n"
               + sql + "\nROLLBACK;\n")
    result = run(cli + ["psql","-X","-qAt","-v","ON_ERROR_STOP=1","-d",db],
                 input=wrapped.encode(), stdout=sp.PIPE)
    return [json.loads(line) for line in result.stdout.splitlines()]

def table_name(app, model):
    if not re.fullmatch(r"[a-z0-9_]+", app) or not re.fullmatch(r"[a-z0-9_]+", model):
        raise SystemExit("Unsafe content type identifier")
    return ("core_" if app == "core" else app + "_") + model

def all_tables(dbs, env):
    return {x for x in query(dbs, env,
        "SELECT to_json(tablename) FROM pg_tables WHERE schemaname='public';")}

def rows_for(dbs, env, table, available):
    if table not in available:
        return []
    if not re.fullmatch(r"[a-z0-9_]+", table):
        raise SystemExit("Unsafe table name")
    return query(dbs, env, f"SELECT to_jsonb(q) FROM {table} q;")

def restore(container, db, path, dbs):
    cli = ["docker","exec","-i","-u","postgres",container]
    run(cli + ["createdb", db])
    with path.open("rb") as source, \
         sp.Popen(cli + ["pg_restore","-O","-x","--exit-on-error","-f","-"],
                  stdin=source, stdout=sp.PIPE, stderr=sp.DEVNULL) as reader, \
         sp.Popen(cli + ["psql","-Xq","-v","ON_ERROR_STOP=1","-d",db],
                  stdin=sp.PIPE, stdout=sp.DEVNULL, stderr=sp.DEVNULL) as writer:
        fields = None
        found_calendar = False
        for line in reader.stdout:
            if fields is None:
                if line.startswith(b"COPY "):
                    match = re.fullmatch(rb"COPY (\S+) \((.+)\) FROM stdin;\n", line)
                    assert match
                    table = match[1].lower()
                    fields = match[2].lower().replace(b'"', b'').split(b", ")
                    masked = [i for i,k in enumerate(fields)
                              if re.search(rb"(access|refresh|oauth|id)_?token(?!_expires|_expiry)|credentials_json", k)
                              and not re.search(rb"expir|_at$|_type$", k)]
                    if table.endswith(b"core_googlecalendarconnection"):
                        assert masked
                        found_calendar = True
            elif line == b"\\.\n":
                fields = None
            elif masked:
                values = line[:-1].split(b"\t")
                assert len(values) == len(fields)
                for i in masked:
                    if values[i] != b"\\N":
                        values[i] = b"{}" if fields[i].endswith(b"json") else b""
                line = b"\t".join(values) + b"\n"
            writer.stdin.write(line)
        writer.stdin.close()
        assert reader.wait(timeout=60) == writer.wait(timeout=120) == 0
        assert fields is None and found_calendar
    dbs[db] = (cli, db)

def disposition(action):
    if action in ("migrate","remap","reuse"):
        return "migrate"
    if action == "exclude":
        return "safely exclude"
    return "genuine blocker"

def main():
    if os.geteuid() != 0:
        raise SystemExit("Protected read-only analysis must run as root")
    os.umask(0o077)
    assert BASE.resolve() == BASE and BASE.stat().st_uid == 0 and BASE.stat().st_mode & 0o077 == 0
    for name, expected in CHECKS.items():
        path = BASE / name
        assert path.is_file() and not path.is_symlink()
        actual = get(["sha256sum", str(path)]).split()[0]
        assert actual == expected, "Immutable backup checksum mismatch: " + name

    recon = read_json(PLAN / "held-count-reconciliation-private.json")
    rehearsal = read_json(PLAN / "decisions.json")
    baseline = read_json(RES / "pre-owner-decision-held-record-dispositions-private.json")
    current = read_json(RES / "held-record-dispositions-private.json")
    source_held = read_json(BASE / "diagnostic-50347252480" / "held-record-disposition.json")
    overrides = read_json(RES / "migration-resolution-overrides-private.json")
    source_identities = read_json(BASE / "diagnostic-50347252480" / "identity-resolution-private.json")
    baseline_by_key = {(x["entity_type"], x["id"]): x for x in baseline if x.get("action") == "owner_decision"}
    current_by_key = {(x["entity_type"], x["id"]): x for x in current}
    source_by_key = {(x.get("entity_type"), x.get("id")): x for x in source_held}
    owner_only = [(x["entity_type"], x["id"]) for x in recon.get("owner_resolution_only_records", [])]
    rehearsal_only = [(x["entity_type"], int(x["id"])) for x in recon.get("prior_rehearsal_only_records", [])]
    # The reconciliation compares the original owner report to the earlier
    # 212 holds. Only the current 113 holds drive the downstream analysis.
    prior = read_json(BASE / "plan-50360441579" / "decisions.json")
    prior_hold_keys = {(x[0], int(x[1])) for x in prior["holds"]}
    assert len({(x[0], int(x[1])) for x in rehearsal["holds"]}) == 113
    assert len(owner_only) == 58 and len(rehearsal_only) == 5
    assert len(baseline_by_key) == 265 and len(prior_hold_keys) == 212
    assert set(owner_only) == set(baseline_by_key) - prior_hold_keys
    assert set(rehearsal_only) == prior_hold_keys - set(baseline_by_key)

    reconciliation_rows = []
    for key in sorted(set(owner_only) | set(rehearsal_only), key=lambda x:(x[0],str(x[1]))):
        cur = current_by_key.get(key, {})
        raw = source_by_key.get(key, {})
        base = baseline_by_key.get(key, {})
        reconciliation_rows.append({
            "entity_type": key[0], "id": key[1],
            "set": "owner-only" if key in set(owner_only) else "rehearsal-only",
            "current_action": cur.get("action"),
            "verified_disposition": disposition(cur.get("action")),
            "current_reason": cur.get("reason"),
            "baseline_reason": base.get("reason"),
            "project_ids": cur.get("project_ids") or base.get("project_ids") or [],
            "root_causes": cur.get("root_causes") or raw.get("root_causes") or [],
            "source_record": raw.get("source_record") or {},
        })

    image = get(["docker","inspect","--format","{{.Image}}","gravitas-workspace-staging-postgres"])
    assert re.fullmatch(r"sha256:[a-f0-9]{64}", image)
    cid = get(["docker","run","--rm","--detach","--network","none","--cpus","1",
               "--memory","1g","--pids-limit","128","--pull","never",
               "-e","POSTGRES_PASSWORD="+secrets.token_hex(24),image,
               "postgres","-c","listen_addresses="])
    assert re.fullmatch(r"[a-f0-9]{64}", cid)
    dbs = {}
    try:
        for _ in range(90):
            if sp.run(["docker","exec",cid,"sh","-c",
                       'test "$(cat /proc/1/comm)" = postgres && pg_isready -U postgres'],
                      capture_output=True).returncode == 0:
                break
            time.sleep(1)
        else:
            raise RuntimeError("Isolated analysis database did not become ready")
        restore(cid, "stage", BASE/"stage.dump", dbs)
        restore(cid, "prod", BASE/"prod.dump", dbs)

        stage_tables = all_tables(dbs, "stage")
        prod_tables = all_tables(dbs, "prod")
        wanted = {
            "django_content_type","core_objectpolicy","core_operatingtask",
            "core_researchproject","core_workspacestudioproject","core_workspace",
            "core_workspacestudiotrash","core_workspacestudiocanvas",
            "core_workspacestudiocontextnote","core_workspacestudiocontextattachment",
            "auth_user",
        }
        data = {t: rows_for(dbs,"stage",t,stage_tables) for t in wanted}
        prod_users = rows_for(dbs,"prod","auth_user",prod_tables)
        ct_by_id = {int(x["id"]):x for x in data["django_content_type"]}
        task_by_id = {int(x["id"]):x for x in data["core_operatingtask"]}
        project_by_id = {int(x["id"]):x for x in data["core_researchproject"]}
        studio_project_ids = {int(x["project_id"]) for x in data["core_workspacestudioproject"]}
        real_project_ids = studio_project_ids - EXCLUDED_PROJECTS
        real_workspace_ids = {int(project_by_id[x]["workspace_id"]) for x in real_project_ids if x in project_by_id}
        objectpolicy_by_id = {int(x["id"]):x for x in data["core_objectpolicy"]}
        prod_task_by_id = {int(x["id"]):x for x in rows_for(dbs,"prod","core_operatingtask",prod_tables)}
        stage_kr_by_id = {int(x["id"]):x for x in rows_for(dbs,"stage","core_knowledgeresource",stage_tables)}
        prod_kr_by_id = {int(x["id"]):x for x in rows_for(dbs,"prod","core_knowledgeresource",prod_tables)}
        prod_policy_rows = rows_for(dbs,"prod","core_objectpolicy",prod_tables)
        prod_policy_matches = Counter(
            (int(x["content_type_id"]), str(x.get("object_id")), x.get("created_by_id"))
            for x in prod_policy_rows)
        reserved_user_ids = {int(x["source_user_id"]) for x in source_identities
                             if x.get("reserved_or_fixture_principal")}
        trash_by_object = defaultdict(list)
        for tr in data["core_workspacestudiotrash"].values():
            if str(tr.get("object_id")).isdigit():
                trash_by_object[int(tr["object_id"])].append(
                    {"id": int(tr["id"]), "kind": tr.get("kind")})
        def project_classification(pid):
            if pid is None: return None
            pid = int(pid)
            if pid in EXCLUDED_PROJECTS: return "excluded_qa"
            if pid in real_project_ids: return "real_studio"
            return "other"
        all_scope = STUDIO_SCOPE | {t.removeprefix("core_") for t in stage_tables if t.startswith("core_workspacestudio")}
        outside = [x for x in current if x.get("entity_type")=="objectpolicy" and
                   x.get("reason")=="grant targets a model outside Studio scope; verify target and intended access"]
        grant_rows = []
        for item in outside:
            rid = int(item["id"])
            policy = objectpolicy_by_id.get(rid)
            if not policy:
                grant_rows.append({"id":rid,"classification":"genuine blocker","reason":"objectpolicy row absent from immutable staging snapshot"})
                continue
            ct = ct_by_id.get(int(policy["content_type_id"]))
            if not ct:
                grant_rows.append({"id":rid,"content_type_id":policy["content_type_id"],
                    "object_id":policy["object_id"],"classification":"genuine blocker",
                    "reason":"content type is absent from immutable staging snapshot"})
                continue
            app, model = ct["app_label"], ct["model"]
            target_table = table_name(app, model)
            target_rows = rows_for(dbs,"stage",target_table,stage_tables)
            target = next((x for x in target_rows if str(x.get("id"))==str(policy["object_id"])),None)
            project_refs = set()
            workspace_refs = set()
            if model == "researchproject":
                try: project_refs.add(int(policy["object_id"]))
                except (ValueError,TypeError): pass
            if target:
                for k,v in target.items():
                    if v is None: continue
                    if k in ("project_id","source_project_id","research_project_id"):
                        try: project_refs.add(int(v))
                        except (ValueError,TypeError): pass
                    if k in ("workspace_id","source_workspace_id"):
                        try: workspace_refs.add(int(v))
                        except (ValueError,TypeError): pass
            real_link = bool(project_refs & real_project_ids) or bool(workspace_refs & real_workspace_ids)
            excluded_link = bool(project_refs & EXCLUDED_PROJECTS) or bool(workspace_refs & EXCLUDED_WORKSPACES)
            in_scope = app=="core" and model in all_scope
            if not target:
                classification = "genuine blocker"
                reason = "missing target; verify orphan status before exclusion"
            elif excluded_link and real_link:
                classification = "genuine blocker"
                reason = "excluded project in shared workspace; verify independent links"
            elif in_scope or real_link:
                classification = "preserve and migrate"
                reason = "target is a Studio-scope model or has a verified real-project/workspace relationship"
            elif excluded_link and not real_link:
                classification = "safely exclude"
                reason = "target is exclusively linked to owner-approved excluded QA scope"
            elif app!="core" or model not in all_scope:
                classification = "safely exclude"
                reason = "target is outside Studio schema and has no verified relationship to any real Studio project"
            else:
                classification = "genuine blocker"
                reason = "target is in Core but project/workspace lineage is ambiguous"
            grant_rows.append({
                "id":rid,"content_type_id":policy["content_type_id"],"app_label":app,
                "model":model,"object_id":policy["object_id"],"target_exists":bool(target),
                "target_project_ids":sorted(project_refs),"target_workspace_ids":sorted(workspace_refs),
                "real_project_link":real_link,"excluded_scope_link":excluded_link,
                "classification":classification,"reason":reason,
            })

        task_items = [x for x in current if x.get("reason")=="task dependency has no verified Studio project lineage"]
        task_rows = []
        task_sources = set()
        # Generic policies store the task in object_id, not a task_id column.
        def policy_target(key):
            row = objectpolicy_by_id.get(key[1]) if key[0] == "objectpolicy" else None
            if not row:
                return None, None
            ct = ct_by_id.get(row["content_type_id"], {})
            return ct.get("model") if ct.get("app_label") == "core" else None, row.get("object_id")

        for item in task_items:
            raw = source_by_key.get((item.get("entity_type"),item.get("id")),{})
            src = raw.get("source_record") or {}
            roots = raw.get("root_causes") or item.get("root_causes") or []
            ids = {int(z[1]) for z in roots if len(z)>1 and z[0]=="operatingtask" and str(z[1]).isdigit()}
            for field,value in src.items():
                if ("task" in field.lower() and field.lower().endswith("_id") and str(value).isdigit()):
                    ids.add(int(value))
            key = (item["entity_type"], int(item["id"]))
            task_sources.add(key)
            model, target_id = policy_target(key)
            if model == "operatingtask" and str(target_id).isdigit():
                ids.add(int(target_id))
            if not ids:
                task_rows.append({"record_type":key[0],"record_id":key[1],
                    "task_id":None,"classification":"genuine blocker",
                    "target_model":model,"reason":"no verified task reference"})
            for tid in sorted(ids):
                task = task_by_id.get(tid)
                prod_task = prod_task_by_id.get(tid)
                pid = int(task["project_id"]) if task and task.get("project_id") is not None else None
                if task and pid in real_project_ids:
                    status = "preserve and remap"
                    reason = "task exists and its project_id is one of the 15 real Studio projects"
                elif task and pid in EXCLUDED_PROJECTS:
                    status = "safely exclude"
                    reason = "task belongs exclusively to an owner-approved excluded QA project"
                elif task and pid is not None:
                    status = "genuine blocker"
                    reason = "task exists but its project is not in the approved real or excluded Studio sets"
                elif task:
                    status = "genuine blocker"
                    reason = "task exists without a verified project relationship"
                else:
                    status = "genuine blocker"
                    reason = "referenced task ID is absent from the immutable staging task table"
                task_rows.append({
                    "record_type":item.get("entity_type"),"record_id":item.get("id"),
                    "task_id":tid,"task_exists":bool(task),"project_id":pid,
                    "production_task_exists":bool(prod_task),
                    "stage_trash_refs":trash_by_object.get(tid,[])[:5],
                    "classification":status,"reason":reason,
                })

        identity_plan = overrides.get("identity_plan",{})
        prod_email = {str(x.get("email","")).strip().casefold() for x in prod_users}
        prod_usernames = {str(x.get("username","")).strip().casefold() for x in prod_users}
        identity_rows = []
        for entry in source_identities:
            uid = int(entry["source_user_id"])
            plan = identity_plan.get(str(uid),{})
            if plan.get("action") != "create_inactive_historical_identity":
                continue
            proposed = str(plan.get("proposed_username","")).casefold()
            email = str(plan.get("email","")).casefold()
            duplicate_email = bool(email and email in prod_email)
            duplicate_username = bool(proposed and proposed in prod_usernames)
            identity_rows.append({
                "source_user_id":uid,"action":plan.get("action"),
                "proposed_username":plan.get("proposed_username"),
                "email_collision":duplicate_email,"username_collision":duplicate_username,
                "is_active":plan.get("is_active"),"is_staff":plan.get("is_staff"),
                "is_superuser":plan.get("is_superuser"),"login_allowed":plan.get("login_allowed"),
                "classification":"migrate as inactive historical identity" if not duplicate_email and not duplicate_username
                    and plan.get("is_active") is False and plan.get("is_staff") is False
                    and plan.get("is_superuser") is False and plan.get("login_allowed") is False
                    else "genuine blocker",
            })

        holds = {(x[0],int(x[1])) for x in rehearsal.get("holds",[])}
        # Use the current plan's edges, not historical root cause lists.
        edges = {(t,int(i)):{(m,int(n)) for m,n in refs}
                 for t,i,refs in rehearsal["links"]}
        reasons = {(t,int(i)):sorted(rs) for t,i,rs in rehearsal["holds"]}
        excluded = {(t,int(i)) for t,i in rehearsal["excluded_keys"]}
        assert not holds & excluded
        mapped = rehearsal["ids"]
        def state(key):
            t,i = key
            if key in holds: return "held"
            if key in excluded: return "excluded"
            if str(i) in mapped.get(t,{}): return "mapped"
            return "unverified"
        # Project only numeric relationships for held and historical rows.
        # Do not export task content, account names, tokens or file paths.
        metadata = {}
        raw_rows = {}
        wanted_keys = holds | set(owner_only) | set(rehearsal_only)
        for entity in sorted({t for t,i in wanted_keys}):
            table = table_name("core",entity)
            for record in rows_for(dbs,"stage",table,stage_tables):
                key = (entity, record.get("id"))
                if key not in wanted_keys:
                    continue
                fields = {k:v for k,v in record.items()
                          if k.endswith("_id") and type(v) is int}
                if entity == "workspacestudiotrash":
                    fields["kind"] = record.get("kind")
                    if str(record.get("object_id")).isdigit():
                        fields["object_id"] = int(record["object_id"])
                metadata[key] = fields
                raw_rows[key] = record
        for row in reconciliation_rows:
            row["source_refs"] = metadata.get((row["entity_type"],int(row["id"])),{})
            row["latest_state"] = state((row["entity_type"],int(row["id"])))
        identity_fields = re.compile(
            r"(user|owner|author|actor|created_by|granted_by|assignee|reviewer|participant|member|contributor|requested_by|updated_by)_id$")
        mapped_tasks = {int(x) for x in mapped.get("operatingtask", {})}
        def task_reference_evidence(value):
            tid = int(value)
            stage_task = task_by_id.get(tid)
            prod_task = prod_task_by_id.get(tid)
            evidence = {"task_id": tid, "stage_exists": bool(stage_task),
                        "production_exists": bool(prod_task),
                        "mapped_in_rehearsal": tid in mapped_tasks}
            if stage_task:
                evidence["stage_project_id"] = stage_task.get("project_id")
                evidence["stage_project_class"] = project_classification(stage_task.get("project_id"))
            if tid in trash_by_object:
                evidence["stage_trash_refs"] = trash_by_object[tid][:5]
            return evidence
        def unmapped_task_candidates(record, entity):
            if entity == "objectpolicy":
                return []
            found = set()
            def walk(value):
                if isinstance(value, dict):
                    kind = value.get("type")
                    if isinstance(kind, str) and kind.lower() in ("task", "operatingtask"):
                        oid = value.get("id")
                        if str(oid).isdigit() and int(oid) not in mapped_tasks:
                            found.add(int(oid))
                    for k, v in value.items():
                        label = re.sub(r"[^a-z]", "", str(k).lower())
                        entity_match = re.sub(r"ids?$", "", label)
                        if entity_match in ("task", "predecessor", "parenttask") and isinstance(v, (int, str)) and str(v).isdigit():
                            if int(v) not in mapped_tasks:
                                found.add(int(v))
                        if isinstance(v, str):
                            match = re.fullmatch(r"task:(\d+)", v.strip())
                            if match and int(match.group(1)) not in mapped_tasks:
                                found.add(int(match.group(1)))
                        walk(v)
                elif isinstance(value, list):
                    for item in value:
                        walk(item)
            walk(record)
            return [task_reference_evidence(i) for i in sorted(found)]
        def target_evidence(model, target_id):
            if model not in ("knowledgeresource", "operatingtask") or target_id is None:
                return {}
            tid = int(target_id)
            evidence = {"model": model, "target_id": tid}
            if model == "knowledgeresource":
                for label, mapping in (("stage", stage_kr_by_id), ("production", prod_kr_by_id)):
                    target = mapping.get(tid)
                    evidence[label + "_exists"] = bool(target)
                    if target:
                        for field in ("project_id", "workspace_id", "owner_id", "kind"):
                            if field in target: evidence[label + "_" + field] = target[field]
                        if label == "stage":
                            evidence["stage_project_class"] = project_classification(target.get("project_id"))
            elif model == "operatingtask":
                for label, mapping in (("stage", task_by_id), ("production", prod_task_by_id)):
                    target = mapping.get(tid)
                    evidence[label + "_exists"] = bool(target)
                    if target:
                        for field in ("project_id", "workspace_id"):
                            if field in target: evidence[label + "_" + field] = target[field]
                        if label == "stage":
                            evidence["stage_project_class"] = project_classification(target.get("project_id"))
                if tid in trash_by_object:
                    evidence["stage_trash_refs"] = trash_by_object[tid][:5]
            return evidence
        dependent_rows, ledger = [], []
        for key in sorted(holds):
            t,i = key
            model, target_id = policy_target(key)
            fields = metadata.get(key,{})
            if t == "workspacestudiotrash" and fields.get("kind") == "task":
                model, target_id = "operatingtask", fields.get("object_id")
            refs = sorted((edges.get(key,set()) & holds) - {key})
            excluded_refs = sorted((edges.get(key,set()) & excluded) - {key})
            raw_causes = (current_by_key.get(key) or source_by_key.get(key) or {}).get("root_causes") or []
            root_causes = [[z[0], z[1], z[2] if len(z) > 2 else None]
                           for z in raw_causes if isinstance(z, list) and len(z) > 1]
            reserved_refs = sorted({k for k,v in fields.items()
                if k != "id" and v in reserved_user_ids and identity_fields.search(k)})
            row = {"entity_type":t,"id":i,"reasons":reasons[key],
                   "source_refs":fields,"held_dependencies":refs,
                   "excluded_dependencies":excluded_refs,"root_causes":root_causes,
                   "reserved_user_refs":reserved_refs,"target_model":model,
                   "target_id":int(target_id) if str(target_id).isdigit() else None}
            if model == "operatingtask" and row["target_id"] is not None:
                row["task_project_id"] = task_by_id.get(row["target_id"],{}).get("project_id")
                row["task_state"] = state((model,row["target_id"]))
            if t == "objectpolicy":
                row["principal_refs"] = {k:v for k,v in objectpolicy_by_id.get(i,{}).items()
                    if k in ("owner_id","user_id","created_by_id","updated_by_id","workspace_id","team_id") and type(v) is int}
                policy = objectpolicy_by_id.get(i, {})
                if policy:
                    row["production_policy_match_count"] = prod_policy_matches[
                        (int(policy["content_type_id"]), str(policy.get("object_id")), policy.get("created_by_id"))]
            evidence = target_evidence(model, row["target_id"])
            if evidence: row["target_evidence"] = evidence
            candidates = unmapped_task_candidates(raw_rows.get(key,{}), t)
            if candidates: row["unmapped_task_candidates"] = candidates
            if refs:
                dependent_rows.append(row)
            ledger.append(row)
        assert len(ledger) == 113
        assert len(task_sources) == len(task_items)
        result = {
            "source":"immutable staging and production backups from rehearsal 50332849420",
            "prior_rehearsal_run":50360441579,
            "current_rehearsal_run":50382581830,
            "reconciliation":{
                "owner_report":265,"prior_rehearsal":212,"overlap":207,
                "owner_only":len(owner_only),"rehearsal_only":len(rehearsal_only),
                "net_difference":len(owner_only)-len(rehearsal_only),
                "records":reconciliation_rows,
            },
            "outside_studio_grants":{
                "count":len(grant_rows),"classification_counts":dict(Counter(x["classification"] for x in grant_rows)),
                "records":grant_rows,
            },
            "task_dependencies":{
                "owner_resolution_records":len(task_items),
                "referenced_task_count":len({x["task_id"] for x in task_rows if x["task_id"] is not None}),
                "classification_counts":dict(Counter(x["classification"] for x in task_rows)),
                "records":task_rows,
            },
            "reserved_principals":{
                "historical_identity_count":len(identity_rows),
                "classification_counts":dict(Counter(x["classification"] for x in identity_rows)),
                "records":identity_rows,
            },
            "current_holds":ledger,
            "dependent_records":{
                "count":len(dependent_rows),"records":dependent_rows,
            },
            "safety":{
                "network":"disabled for isolated analysis container",
                "database_access":"read-only repeatable-read transactions",
                "production_mutations":0,"login_or_privilege_changes":0,
                "backup_checksums_verified":True,
            },
        }
        print(json.dumps(result,ensure_ascii=False,sort_keys=True))
    finally:
        sp.run(["docker","rm","-f","-v",cid],stdout=sp.DEVNULL,stderr=sp.DEVNULL)

if __name__ == "__main__":
    main()
