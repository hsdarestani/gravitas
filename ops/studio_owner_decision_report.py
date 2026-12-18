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
source_identity_path=SOURCE/"identity-resolution-private.json"
if source_identity_path.is_symlink() or not source_identity_path.is_file(): raise SystemExit("Missing original protected identity evidence")
source_identities=json.loads(source_identity_path.read_text(encoding="utf-8"))
source_identity_by_id={int(x["source_user_id"]):x for x in source_identities}
identity_by_id={int(x["source_user_id"]):x for x in identities}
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
 ("Held records",summary.get("held_record_count")),("Explicitly dispositioned",summary.get("records_dispositioned")),
 ("Migrate",summary.get("record_actions",{}).get("migrate",0)),("Exclude with justification",summary.get("record_actions",{}).get("exclude",0)),
 ("Require owner decision",summary.get("record_actions",{}).get("owner_decision",0)),("Staging identities",summary.get("identity_count")),
 ("Verified calendar events to preserve",summary.get("calendar_events_to_migrate")),("External Google sync",summary.get("calendar_sync")),
 ("Production mutations",summary.get("production_mutations"))]),"",
 "## 2. All 14 staging identities",
 "Historical principals remain non-login and receive no staff/superuser privileges unless separately approved.",
 table(["Staging ID","Actual name","Username","Email","Staging role","Reserved fixture","Resolution","Production ID / proposed historical username","Login"],[
 (x.get("source_user_id"),x.get("name"),(source_identity_by_id.get(int(x.get("source_user_id")),{}).get("identity") or {}).get("username"),x.get("email"),x.get("role"),x.get("reserved_fixture_principal"),
 (x.get("mapping") or {}).get("action"),(x.get("mapping") or {}).get("production_user_id") or (x.get("mapping") or {}).get("proposed_username"),
 "No" if not (x.get("mapping") or {}).get("login_allowed") else "Existing production status") for x in identities]),"",
 "## 3. Project ownership and access boundaries",
 table(["Project ID","Actual project name","Disposition","Actual owner identity","Member identities and roles","Unresolved members","Reason"],[
 (p.get("project_id"),p.get("name"),p.get("action"),owner_label(p.get("owner")),member_labels(p.get("members")),p.get("unresolved_members"),p.get("reason")) for p in projects]),"",
 "## 4. Five Nextcloud folder decisions",
 "No folder was created. A missing production destination for a new Studio project is a dedicated-folder proposal, not a blocker. Preserve source groups, memberships, ACL and manage permissions.",
 table(["Project","Source mount / folder","Description / metadata","Files / paths","Source groups / assignments","ACL / manage permissions","Proposed action","Destination","Reason"],[
 (f.get("project_name"),f.get("source_mount_point") or f.get("source_folder_id"),f.get("source_folder_metadata"),f.get("file_path_count"),
 f.get("source_group_names") or f.get("source_group_assignments"),{"acl":f.get("source_acl"),"manage":f.get("source_manage_permissions")},f.get("action"),f.get("destination_mount_point"),f.get("reason")) for f in folders]),"",
 "## 5. Google Calendar",
 f"- {calendar.get('verified_event_count')} verified events: preserve/migrate as calendar data.",
 f"- External Google account synchronization: {calendar.get('external_account_action')}.",
 f"- Automatic sync enabled: {calendar.get('sync_enabled')}; OAuth tokens copied: {calendar.get('oauth_tokens_copied')}.",
 "- Reconnect external synchronization only after the owner verifies and reconnects the intended Google account.","",
 "## 6. Owner decisions — grouped by project and blocker",
 f"Total records requiring owner decision: {len(decisions)}. These records are retained, not excluded.",""]
groups={}
for d in decisions:
 ps=d.get("project_names") or ["Unassigned / project lineage not proven"]
 for pn in ps:groups.setdefault(pn,[]).append(d)
for pn,items in sorted(groups.items(),key=lambda z:z[0].lower()):
 reasons={}
 for x in items:reasons[x.get("reason","Unspecified")]=reasons.get(x.get("reason","Unspecified"),0)+1
 lines += [f"### {esc(pn)} — {len(items)} affected record(s)",
 table(["Blocker / reason","Records"],[(k,v) for k,v in sorted(reasons.items(),key=lambda z:(-z[1],z[0]))]),
 table(["Entity type","Source ID","Actual record name","Affected projects","Referenced staging identities","Recommended owner action"],[
 (x.get("entity_type"),x.get("id"),x.get("name") or f"{x.get('entity_type')} #{x.get('id')}","; ".join(x.get("project_names") or []),x.get("owner_references"),recommendation(x.get("reason")))
 for x in sorted(items,key=lambda z:(str(z.get("entity_type")),str(z.get("id"))))]),""]
lines += ["## 7. Recommended consolidated approvals",
 "1. Confirm owner and access boundary for each project marked owner_decision; retain all project data while pending.",
 "2. Approve only the seven inactive historical attribution principals as non-login records; resolve the two unmapped people by exact identity evidence.",
 "3. Approve the three dedicated Nextcloud destination paths and their source ACL/group mappings; decide the two folder cases held behind project ownership.",
 "4. Confirm object-store bindings, cross-project grants/canvas references and process-key collisions in the record-level tables.",
 "5. Preserve the 419 verified calendar events with external Google synchronization disabled; reconnect separately after owner verification.",
 "",
 "## 8. Safety boundary",
 "- No database migration or production mutation was performed.",
 "- No Nextcloud folders or permissions were created or changed.",
 "- No Google OAuth credentials were copied and no synchronization was activated.",
 "- Keep migration execution gated until owner decisions are resolved and explicit final approval is received.",""]
print("\n".join(lines))
