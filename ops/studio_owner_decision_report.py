#!/usr/bin/env python3
"""Read-only owner report renderer for existing protected Studio resolution outputs."""
import json
from pathlib import Path
BASE=Path("/var/backups/gravitas-studio-rehearsal-50332849420/diagnostic-50347252480/resolution")
SOURCE=BASE.parent
def load(name):
 p=BASE/name
 if p.is_symlink() or not p.is_file(): raise SystemExit("Missing protected resolution output: "+name)
 return json.loads(p.read_text(encoding="utf-8"))
summary=load("resolution-summary-private.json")
records=load("held-record-dispositions-private.json")
decisions=load("owner-decisions-private.json")
identities=load("identity-resolution-plan-private.json")
projects=load("project-resolution-plan-private.json")
folders=load("nextcloud-destination-plan-private.json")
calendar=load("google-calendar-disposition-private.json")
source_held_path=SOURCE/"held-record-disposition.json"
if source_held_path.is_symlink() or not source_held_path.is_file(): raise SystemExit("Missing original protected held-record evidence")
source_held=json.loads(source_held_path.read_text(encoding="utf-8"))
source_held_by_key={(x.get("entity_type"),x.get("id")):x for x in source_held}
record_by_key={(x.get("entity_type"),x.get("id")):x for x in records}
def safe_context(value):
 sensitive=("token","secret","credential","password","authorization","cookie","private_key","oauth")
 if isinstance(value,dict):
  return {str(k):safe_context(v) for k,v in value.items() if not any(w in str(k).lower() for w in sensitive)}
 if isinstance(value,list): return [safe_context(v) for v in value]
 if isinstance(value,(str,int,float,bool)) or value is None: return value
 return str(value)
def project_labels(project_ids):
 return "; ".join(f"#{pid} {next((p.get('name') for p in projects if p.get('project_id')==pid), 'project not in ownership sample')}" for pid in project_ids) or "No project lineage proven in diagnostic evidence"
CONTEXT_KEYS={"id","name","title","slug","project_id","source_project_id","workspace_id","task_id","initiative_id","canvas_id","process_id","parent_id","target_id","target_type","object_id","object_type","model","model_id","object_key","storage_key","storage_path","source_path","file_path","file_name","mime_type","content_hash","checksum","description","purpose","objective","goal","summary","owner_id","user_id","author_id","creator_id","created_by_id","updated_by_id","assignee_id","reviewer_id","actor_id","status","kind","type","relationship"}
def record_context(value):
 if not isinstance(value,dict): return {}
 selected={}
 for key,item in value.items():
  key_s=str(key)
  if key_s.lower() in CONTEXT_KEYS or key_s.lower().endswith("_id") or key_s.lower().endswith("_ids"):
   selected[key_s]=safe_context(item)
 return selected
source_identity_path=SOURCE/"identity-resolution-private.json"
if source_identity_path.is_symlink() or not source_identity_path.is_file(): raise SystemExit("Missing original protected identity evidence")
source_identities=json.loads(source_identity_path.read_text(encoding="utf-8"))
source_identity_by_id={int(x["source_user_id"]):x for x in source_identities}
identity_by_id={int(x["source_user_id"]):x for x in identities}
overrides=load("migration-resolution-overrides-private.json")
REHEARSAL_BASE=Path("/var/backups/gravitas-studio-rehearsal-50332849420")
REHEARSAL_SCOPE_PATH=REHEARSAL_BASE/"plan-50360441579"/"approved-qa-scope-exclusions.json"
rehearsal_scope={}
if REHEARSAL_SCOPE_PATH.is_file() and not REHEARSAL_SCOPE_PATH.is_symlink():
 rehearsal_scope=json.loads(REHEARSAL_SCOPE_PATH.read_text(encoding="utf-8"))
def identity_label(uid):
 try:
  x=identity_by_id[int(uid)]
  return f"{x.get('name')} (staging #{uid}; {(source_identity_by_id[int(uid)].get('identity') or {}).get('username') or 'no username'})"
 except (KeyError,ValueError,TypeError):
  return f"unresolved staging identity #{uid}"
def owner_label(owner):
 if not isinstance(owner,dict): return owner
 uid=((owner.get("source") or {}).get("id"))
 if uid is not None: return identity_label(uid)
 return owner
def member_labels(members):
 out=[]
 for m in members or []:
  ident=m.get("identity") or {}
  uid=((ident.get("source") or {}).get("id"))
  membership=m.get("membership") or {}
  out.append(f"{identity_label(uid) if uid is not None else ident}; role={membership.get('role') or membership.get('name') or membership}")
 return "; ".join(out) if out else "—"
# Project roots are derived from existing protected held-record and identity snapshots.
held_project_roots=[]
for raw in source_held:
 if raw.get("entity_type")!="researchproject": continue
 key=("researchproject",raw.get("id")); resolved=record_by_key.get(key,{})
 if resolved.get("action")!="owner_decision": continue
 ctx=raw.get("source_record") or {}; pid=int(raw.get("id"))
 owner_id=ctx.get("owner_id")
 src_identity=source_identity_by_id.get(int(owner_id),{}).get("identity") or {} if owner_id is not None else {}
 mapped_identity=identity_by_id.get(int(owner_id),{}) if owner_id is not None else {}
 title=ctx.get("title") or raw.get("display_name") or f"Project #{pid}"
 description=next((ctx.get(k) for k in ("purpose","description","objective","goal","summary") if ctx.get(k)),None)
 linked=[]
 for item in records:
  roots=item.get("root_causes") or []
  if pid in (item.get("project_ids") or []) or any(len(root)>1 and root[0]=="researchproject" and int(root[1])==pid for root in roots):
   linked.append(item)
 owner_email=src_identity.get("email") or src_identity.get("username") or "unresolved"
 owner_name=" ".join(x for x in (src_identity.get("first_name"),src_identity.get("last_name")) if x).strip() or owner_email
 is_fixture=bool(mapped_identity.get("reserved_fixture_principal")) or owner_email.endswith(".example.test")
 synthetic=bool(re.search(r"qa|staging|snapshot|nested|test|benchmark|performance",str(title),re.I)) and (is_fixture or not src_identity.get("is_active",False))
 held_project_roots.append({
  "project_id":pid,"name":title,"owner_id":owner_id,"owner_name":owner_name,"owner_email":owner_email,
  "owner_active":src_identity.get("is_active"),"owner_mapping":(mapped_identity.get("mapping") or {}).get("action"),
  "workspace_id":ctx.get("workspace_id"),"workspace_mapping":overrides.get("workspace_id_map",{}).get(str(ctx.get("workspace_id"))),
  "purpose":description or "Not separately described; inferred from the project title.",
  "held_linked_record_count":len(linked),"dependent_held_record_count":max(0,len(linked)-1),
  "classification":"synthetic QA/staging" if synthetic else "not conclusively classified"
 })
held_project_roots.sort(key=lambda x:x["project_id"])
qa_candidate_rows=[]
approved_qa_ids=set(overrides.get("exclude_project_ids") or [])
for item in records:
 roots=item.get("root_causes") or []
 qa_roots=sorted({int(root[1]) for root in roots if len(root)>1 and root[0]=="researchproject" and int(root[1]) in approved_qa_ids})
 if qa_roots and item.get("action")=="owner_decision":
  qa_candidate_rows.append({"entity_type":item.get("entity_type"),"id":item.get("id"),"qa_roots":qa_roots})
def esc(v): return str(v if v is not None else "—").replace("|","\\|").replace("\n"," ").replace("\r"," ")
def cell(v):
 if v is None:return "—"
 if isinstance(v,(dict,list)):v=json.dumps(v,ensure_ascii=False,sort_keys=True)
 return esc(v)
def table(headers,rows):
 out=["| "+" | ".join(headers)+" |","| "+" | ".join("---" for _ in headers)+" |"]
 out += ["| "+" | ".join(cell(v) for v in row)+" |" for row in rows]
 return "\n".join(out)
def recommendation(reason):
 r=(reason or "").lower()
 if any(k in r for k in ("project ownership","organization","member identity")):return "Confirm named project owner and member access boundary; migrate valid project data after approval."
 if any(k in r for k in ("identity","unmapped")):return "Confirm exact staging-to-production person mapping; preserve historical attribution and grant no login/elevated role until verified."
 if any(k in r for k in ("binary content","object-store","storage")):return "Verify source object key, checksum and intended production storage destination; retain the record and content."
 if any(k in r for k in ("grant targets","outside studio")):return "Verify target existence and approve exact read/write scope; do not broaden permissions."
 if "process-key" in r or "process key" in r:return "Identify intended production process; reuse only an exact semantic match or approve a collision-free key."
 if "canvas" in r:return "Confirm whether the cross-project canvas link is intentional and name receiving project/roles."
 if "workspace" in r:return "Confirm Core Workspace mapping and owning Studio project; retain the record while held."
 if "task" in r:return "Confirm parent Studio project and task lineage; retain the task and dependent data."
 if "lineage" in r:return "Identify owning Studio project and accountable owner; do not delete or orphan the record."
 return "Confirm record owner, project lineage and least-privilege access; preserve pending approval."
lines=["# Workspace Studio — owner decision report","",
 f"Source: protected diagnostic #{summary.get('source_diagnostic_run')} and its existing resolution outputs.",
 "Read-only report. No diagnostics rerun, database access, Google/Nextcloud connection, or production mutation.",
 "",
 "## 1. Resolution status",
 table(["Measure","Result"],[
 ("Original held records",summary.get("original_held_record_count",summary.get("held_record_count"))),
 ("Remaining held records requiring owner decision",summary.get("remaining_held_record_count",summary.get("owner_decision_count"))),
 ("Deterministically migratable held records",summary.get("migratable_held_record_count")),
 ("Excluded held records",summary.get("excluded_held_record_count")),
 ("Total records dispositioned",summary.get("records_dispositioned")),
 ("Exclusive QA dependencies excluded",summary.get("excluded_dependency_count")),
 ("Verified calendar events",summary.get("calendar_events_verified",summary.get("calendar_events_to_migrate"))),
 ("Calendar events eligible to migrate",summary.get("calendar_events_to_migrate")),
 ("Calendar events excluded with QA projects",summary.get("calendar_events_excluded")),
 ("External Google sync",summary.get("calendar_sync")),
 ("Production mutations",summary.get("production_mutations"))]),"",
 "## 2. All 14 staging identities",
 "Historical principals remain non-login and receive no staff/superuser privileges unless separately approved.",
 table(["Staging ID","Actual name","Username","Email","Staging role","Reserved fixture","Resolution","Production ID / proposed historical username","Login"],[
 (x.get("source_user_id"),x.get("name"),(source_identity_by_id.get(int(x.get("source_user_id")),{}).get("identity") or {}).get("username"),x.get("email"),x.get("role"),x.get("reserved_fixture_principal"),
 (x.get("mapping") or {}).get("action"),(x.get("mapping") or {}).get("production_user_id") or (x.get("mapping") or {}).get("proposed_username"),
 "No" if not (x.get("mapping") or {}).get("login_allowed") else "Existing production status") for x in identities if (x.get("mapping") or {}).get("action")!="not_needed_excluded_scope"]),"",
 "## 3. Project ownership and access boundaries",
 table(["Project ID","Actual project name","Disposition","Reason"],[
 (p.get("project_id"),p.get("name"),p.get("action"),p.get("reason")) for p in projects]),"",
 "### 3A. Held project roots and dependency counts",
 "Counts below are held rows linked by the existing diagnostic lineage, including the project root. They are not a count of every live row in staging. All 13 titles and their owner identities indicate synthetic QA/staging fixtures; this classification is evidence-based, not authorization to delete or exclude them.",
 table(["Project","Owner identity","Owner status / historical mapping","Workspace","Purpose / evidence","Dependent held records","Classification"],[
 (f"#{x['project_id']} {x['name']}",f"{x['owner_name']} ({x['owner_email']}; staging user #{x['owner_id']})",
  f"{'active' if x['owner_active'] else 'inactive'} / {x['owner_mapping']}",f"#{x['workspace_id']} → {x['workspace_mapping'] or 'unmapped'}",
  x['purpose'],x['dependent_held_record_count'],x['classification']) for x in held_project_roots]),"",
 "The reserved staging owners are retained only as inactive historical identities. Workspace IDs not explicitly mapped by verified evidence remain unmapped; do not assume workspace #3 or #12 is Core Workspace #75.",
 "## 4. Nextcloud snapshots",
 "The following details are from the existing protected Nextcloud snapshot evidence. No folder, ACL, group membership or file was created or modified.",
 table(["Snapshot","Project","Source folder / path","Source owners","Groups and permissions","Files","Existing/proposed production destination","Disposition / safe recommendation"],[
 (f"#{x.get('snapshot_id')}",f"#{x.get('project_id')} {x.get('project_name')}",
  f"folder #{x.get('source_folder_id')} / {x.get('source_mount_point')}",
  x.get("source_users"),
  {"groups":x.get("source_group_names"),"assignments":x.get("source_group_assignments"),"memberships":x.get("source_group_memberships"),"ACL":x.get("source_acl"),"manage":x.get("source_manage_permissions")},
  x.get("file_path_count"),
  x.get("destination_mount_point") or x.get("proposed_production_mount_point"),
  (x.get("reason") or "") + (" If confirmed as real Studio data: create a dedicated folder beneath the Workspace Studio production root and preserve source ACL/group mappings; do not reuse an ambiguous folder." if x.get("action")=="owner_decision" else "")) for x in folders]),"",
 "For snapshots #39 and #58, do not create a destination until project ownership is confirmed. A missing matching production folder is not itself a blocker; use a dedicated Studio destination for a confirmed real project.",
 "## 4A. Reconciliation of 265 versus 212 held records",
 f"Original owner-resolution snapshot: {summary.get('remaining_held_record_count')} held records; final isolated rehearsal: 212 held records. The difference is {int(summary.get('remaining_held_record_count') or 0)-212} records released by the approved QA dependency closure.",
 f"Final rehearsal exclusion evidence: {sum((rehearsal_scope.get('excluded_record_counts') or {}).values())} excluded records across {len(rehearsal_scope.get('excluded_record_counts') or {})} entity types; the file records per-entity counts, not individual IDs. The owner report contains {len(qa_candidate_rows)} held records with direct root-cause lineage to the four approved QA projects. Their IDs are listed below as candidates; the saved rehearsal artifact does not persist which exact 53 were removed versus which shared dependencies were retained.",
 table(["Entity type","Source IDs","QA project roots"],[
  (typ,", ".join(str(x['id']) for x in qa_candidate_rows if x['entity_type']==typ),
   ", ".join(str(pid) for pid in sorted({p for x in qa_candidate_rows if x['entity_type']==typ for p in x['qa_roots']})))
  for typ in sorted({x['entity_type'] for x in qa_candidate_rows})]),"",
 "## 5. Google Calendar",
 f"- {calendar.get('verified_event_count')} verified events total; {calendar.get('event_count_to_migrate')} eligible to migrate and {calendar.get('excluded_event_count')} excluded with the QA projects.",
 f"- External Google account synchronization: {calendar.get('external_account_action')}.",
 f"- Automatic sync enabled: {calendar.get('sync_enabled')}; OAuth tokens copied: {calendar.get('oauth_tokens_copied')}.",
 "- Reconnect external synchronization only after the owner verifies and reconnects the intended Google account.","",
 "## 6. Owner decisions — grouped by project and blocker",
 f"Total records requiring owner decision: {len(decisions)}. These records are retained, not excluded.",""]
groups={}
for d in decisions:
 key=(d.get("entity_type"),d.get("id"))
 row=record_by_key.get(key,{})
 pids=row.get("project_ids") or d.get("project_ids") or []
 names=[p.get("name") for p in projects if p.get("project_id") in pids]
 pn="; ".join(f"#{pid} {name}" for pid,name in zip(pids,names)) if pids and names else "Unassigned — diagnostic contains no proven project lineage"
 groups.setdefault(pn,[]).append((d,row,source_held_by_key.get(key,{})))
for pn,items in sorted(groups.items(),key=lambda z:z[0].lower()):
 reasons={}
 for x,row,raw in items:
  reason=x.get("reason","Unspecified")
  reasons[reason]=reasons.get(reason,0)+1
 lines += [f"### {esc(pn)} — {len(items)} affected record(s)",
 table(["Resolution blocker","Records"],[(k,v) for k,v in sorted(reasons.items(),key=lambda z:(-z[1],z[0]))]),
 table(["Entity type","Source ID","Actual record name","Project IDs","Root dependencies / hold reasons","Record context (sensitive keys redacted)","Referenced staging identities","Recommended owner action"],[
 (x.get("entity_type"),x.get("id"),x.get("name") or f"{x.get('entity_type')} #{x.get('id')}",project_labels(row.get("project_ids") or x.get("project_ids") or []),
 {"root_causes":row.get("root_causes"),"hold_reasons":raw.get("hold_reasons")},
 record_context(raw.get("source_record") or {}),
 {"unresolved_user_ids":x.get("unresolved_user_ids"),"owner_references":x.get("owner_references")},
 recommendation(x.get("reason")))
 for x,row,raw in sorted(items,key=lambda z:(str(z[0].get("entity_type")),str(z[0].get("id"))))]),""]
lines += ["## 7. Recommended consolidated approvals",
 "1. Decide whether to exclude the 13 additional synthetic QA/staging roots listed in section 3A. Until approved, preserve their source data and keep them held.",
 "2. Confirm project #14 (snapshot #58, named test) is a real Studio project or a QA/test project; if real, approve a dedicated Workspace Studio folder and its exact ACL/group mapping.",
 "3. Confirm project #30 (snapshot #39, QA staging acceptance) is QA-only; recommended exclusion, with source staging data left untouched.",
 "4. Reconcile the 53-record delta by exact IDs before production release; the saved rehearsal evidence provides counts but not the exact 53 IDs. Do not claim those IDs are resolved.",
 "5. Preserve the 419 verified calendar events with external Google synchronization disabled; reconnect separately after owner verification.",
 "",
 "## 8. Safety boundary",
 "- No database migration or production mutation was performed.",
 "- No Nextcloud folders or permissions were created or changed.",
 "- No Google OAuth credentials were copied and no synchronization was activated.",
 "- Keep migration execution gated until owner decisions are resolved and explicit final approval is received.",""]
print("\n".join(lines))
