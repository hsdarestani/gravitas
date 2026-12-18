#!/usr/bin/env python3
"""Resolve an existing protected Studio diagnostic report set; report-only, no DB/network."""
import hashlib,json,re
from collections import Counter,defaultdict
from pathlib import Path
BASE=Path("/var/backups/gravitas-studio-rehearsal-50332849420/diagnostic-50347252480")
OUT=BASE/"resolution"
EXCLUDED_PROJECT_IDS=frozenset({1,2,3,4,5,6,7,8,9,10,11,14,20,22,26,27,29,30})
EXCLUDED_WORKSPACE_IDS=frozenset({3,12})
EXPECTED_CALENDAR_EVENT_COUNT=419
OUT.mkdir(mode=0o700,exist_ok=True)
if OUT.stat().st_uid!=0 or OUT.stat().st_mode&0o077: raise SystemExit("unsafe protected output permissions")
FILES={"held":"held-record-disposition.json","projects":"project-ownership-and-access.json","identities":"identity-resolution-private.json","folders":"nextcloud-folder-paths-permissions-and-destinations.json","calendar":"google-calendar-account-identity-evidence.json","summary":"summary-private.json","decisions":"decisions.json"}
def load(k):
 p=BASE/FILES[k]
 if p.is_symlink() or not p.is_file(): raise SystemExit("missing protected report "+k)
 return json.loads(p.read_text(encoding="utf-8"))
held,projects,identities,folders,calendar,source_summary,decision_graph=[load(k) for k in ("held","projects","identities","folders","calendar","summary","decisions")]
# Preserve the prior 265-record owner-decision snapshot before replacing resolution outputs.
baseline_path=OUT/"pre-owner-decision-held-record-dispositions-private.json"
current_held_path=OUT/"held-record-dispositions-private.json"
if not baseline_path.exists():
 if current_held_path.is_symlink() or not current_held_path.is_file(): raise SystemExit("missing prior held-record evidence; refusing to overwrite resolution state")
 previous_held=json.loads(current_held_path.read_text(encoding="utf-8"))
 previous_count=sum(1 for x in previous_held if x.get("action")=="owner_decision")
 if previous_count!=265: raise SystemExit(f"expected prior 265-record owner-decision baseline; found {previous_count}")
 baseline_path.write_text(json.dumps(previous_held,ensure_ascii=False,sort_keys=True,indent=2),encoding="utf-8")
 baseline_path.chmod(0o600)
else:
 if baseline_path.is_symlink() or not baseline_path.is_file(): raise SystemExit("unsafe prior held-record baseline")
 previous_held=json.loads(baseline_path.read_text(encoding="utf-8"))
 if sum(1 for x in previous_held if x.get("action")=="owner_decision")!=265: raise SystemExit("preserved prior held-record baseline is not the expected 265-record snapshot")
def scrub(x):
 if isinstance(x,dict): return {k:("[REDACTED]" if re.search(r"(token|secret|credential|password|authorization|cookie|private.?key)",str(k),re.I) else scrub(v)) for k,v in x.items()}
 if isinstance(x,list): return [scrub(v) for v in x]
 return x
def iname(e):
 u=e.get("identity") or {}
 return " ".join(v for v in (u.get("first_name"),u.get("last_name")) if v).strip() or u.get("username") or ("staging user "+str(e.get("source_user_id")))
def role(e):
 u=e.get("identity") or {}
 return "superuser" if u.get("is_superuser") else "staff" if u.get("is_staff") else "active user" if u.get("is_active") else "inactive user"
iby={int(x["source_user_id"]):x for x in identities}
ip={}
for uid,e in iby.items():
 m=e.get("resolved_mapping") or {}; kind=m.get("mapping_kind","unmapped")
 if kind=="mapped": ip[uid]={"action":"reuse","production_user_id":m.get("mapped_production_id"),"login_allowed":bool((m.get("production_identity") or {}).get("is_active")),"reason":"exact verified identity match"}
 elif kind=="new_historical_identity": ip[uid]={"action":"reuse","production_user_id":m.get("mapped_production_id"),"login_allowed":False,"reason":"existing disabled historical identity"}
 elif e.get("reserved_or_fixture_principal"):
  u=e.get("identity") or {}; h=hashlib.sha256((str(uid)+"|"+str(u.get("email"))).encode()).hexdigest()[:8]
  ip[uid]={"action":"create_inactive_historical_identity","proposed_username":f"historic-studio-{uid}-{h}","email":u.get("email"),"first_name":u.get("first_name",""),"last_name":u.get("last_name",""),"password":"!","is_active":False,"is_staff":False,"is_superuser":False,"last_login":None,"login_allowed":False,"reason":"reserved fixture principal; retain attribution without login or privileges"}
 else: ip[uid]={"action":"owner_decision","login_allowed":False,"reason":"no verified production identity mapping"}
def iok(uid):
 try:return ip[int(uid)]["action"] in ("reuse","create_inactive_historical_identity")
 except (TypeError,ValueError,KeyError):return False
pp={}
for ps,p in projects.items():
 pid=int(ps)
 if pid in EXCLUDED_PROJECT_IDS:
  pp[pid]={"action":"exclude","reason":"explicit owner-approved exclusion from production migration; staging data remains untouched","unresolved_members":[]}
  continue
 owner=p.get("owner") or {}; src=(owner.get("source") or {}); oid=src.get("id")
 unresolved=[]
 for m in p.get("memberships") or []:
  ident=m.get("identity") or {}; su=(ident.get("source") or {}).get("id")
  if su is not None and not iok(su): unresolved.append({"user_id":su,"name":iname(iby[int(su)]) if int(su) in iby else "unknown"})
 if p.get("same_organization_as_core") and iok(oid) and not unresolved:
  pp[pid]={"action":"migrate","reason":"same organization; owner and memberships resolvable; preserve original team ownership and ACLs","unresolved_members":[]}
 else: pp[pid]={"action":"owner_decision","reason":"organization, project owner or member identity is not fully verified","unresolved_members":unresolved}
# Build project lineage and workspace ownership from the existing diagnostic.
pl=defaultdict(set)
workspace_projects=defaultdict(set)
for ps,p in projects.items():
 pid=int(ps)
 workspace=p.get("workspace") or {}
 wid=workspace.get("id") if isinstance(workspace,dict) else None
 if wid is not None:
  workspace_projects[int(wid)].add(pid)
  if int(wid) in EXCLUDED_WORKSPACE_IDS and pid not in EXCLUDED_PROJECT_IDS:
   raise SystemExit(f"excluded synthetic workspace {wid} unexpectedly contains non-excluded project {pid}")
 for d in p.get("dependencies",[]): pl[(d.get("entity_type"),d.get("id"))].add(pid)
def pids(r):
 out=set(pl.get((r.get("entity_type"),r.get("id")),set()))
 if r.get("entity_type")=="researchproject" and r.get("id") is not None: out.add(int(r["id"]))
 for v in (r.get("source_project_id"),(r.get("source_record") or {}).get("project_id"),(r.get("source_record") or {}).get("source_project_id")):
  if v is not None:
   try:out.add(int(v))
   except (ValueError,TypeError):pass
 return out
def users(r):
 out={int(x["id"]) for x in r.get("owner_references",[]) if x.get("id") is not None}
 for k,v in (r.get("source_record") or {}).items():
  if k.endswith("_id") and any(z in k for z in ("user","owner","author","actor","creator","assignee","reviewer","member","participant")) and isinstance(v,int):out.add(v)
 return out
def row_workspace_ids(r):
 out=set()
 for source in (r,r.get("source_record") or {}):
  value=source.get("workspace_id")
  if value is not None:
   try:out.add(int(value))
   except (TypeError,ValueError):pass
 return out
# Compute exclusive dependency closure for approved excluded projects and workspaces.
excluded_dependency_links=defaultdict(set)
for ps,p in projects.items():
 pid=int(ps)
 if pid not in EXCLUDED_PROJECT_IDS: continue
 for dep in p.get("dependencies",[]):
  key=(dep.get("entity_type"),dep.get("id"))
  linked=set(dep.get("linked_project_ids") or []) | set(pl.get(key,set()))
  linked.add(pid)
  excluded_dependency_links[key].update(linked)
excluded_dependency_keys={key for key,linked in excluded_dependency_links.items()
                          if linked and linked.issubset(EXCLUDED_PROJECT_IDS)}
excluded_workspace_dependency_keys=set()
for r in held:
 for wid in row_workspace_ids(r)&EXCLUDED_WORKSPACE_IDS:
  key=(r.get("entity_type"),r.get("id"))
  linked=set(pl.get(key,set())) | pids(r) | set(workspace_projects.get(wid,set()))
  if not any(pid not in EXCLUDED_PROJECT_IDS for pid in linked):
   excluded_workspace_dependency_keys.add(key)
excluded_dependency_keys.update(excluded_workspace_dependency_keys)
disp={}
for r in held:
 key=(r.get("entity_type"),r.get("id")); ps=pids(r); us=users(r)
 linked_project_scope=set(excluded_dependency_links.get(key,set())) | set(pl.get(key,set())) | ps
 row_workspaces=row_workspace_ids(r)
 for wid in row_workspaces: linked_project_scope.update(workspace_projects.get(wid,set()))
 shared_with_real_project=any(x not in EXCLUDED_PROJECT_IDS for x in linked_project_scope)
 exclusively_excluded=(not shared_with_real_project) and ((bool(ps) and ps.issubset(EXCLUDED_PROJECT_IDS)) or key in excluded_dependency_keys or bool(row_workspaces&EXCLUDED_WORKSPACE_IDS))
 reasons=set(r.get("hold_reasons") or [])|{x[2] for x in r.get("root_causes",[]) if len(x)>2}
 unresolved=sorted(x for x in us if not iok(x))
 if exclusively_excluded: action,why="exclude","exclusively owned by owner-approved excluded QA project(s) #20, #22, #26 or #29"
 elif any(pp.get(x,{}).get("action")=="owner_decision" for x in ps): action,why="owner_decision","project ownership or access boundary requires owner confirmation"
 elif unresolved: action,why="owner_decision","unmapped non-fixture identity reference"
 elif reasons & {"attachment object store binding","content binding"}: action,why="owner_decision","binary content/object-store source and destination must be verified"
 elif "outside Studio grants" in reasons: action,why="owner_decision","grant targets a model outside Studio scope; verify target and intended access"
 elif "unmapped auth_user" in reasons: action,why="owner_decision","identity has no exact production mapping"
 elif "unmapped workspace" in reasons:
  row_ws=row_workspace_ids(r)
  if row_ws&EXCLUDED_WORKSPACE_IDS: action,why="exclude","belongs exclusively to owner-approved synthetic workspace #3 or #12"
  else:
   approved_ws={((projects.get(str(pid),{}).get("workspace") or {}).get("id")) for pid in ps if pp.get(pid,{}).get("action")=="migrate"}
   if len(ps)==1 and len(row_ws)==1 and next(iter(row_ws)) in approved_ws and all(pp.get(pid,{}).get("action")=="migrate" for pid in ps): action,why="remap","map the verified project workspace into existing Core Workspace #75"
   else: action,why="owner_decision","workspace reference cannot be proven to be the approved Core/research workspace"
 elif "unmapped operatingtask" in reasons:
  task_roots=[int(z[1]) for z in r.get("root_causes",[]) if len(z)>=2 and z[0]=="operatingtask" and str(z[1]).isdigit()]
  task_projects=[pl.get(("operatingtask",tid),set()) for tid in task_roots]
  if task_roots and all(tps and all(pp.get(pid,{}).get("action")=="migrate" for pid in tps) for tps in task_projects): action,why="remap","remap verified task dependency within approved Studio project ownership boundary"
  else: action,why="owner_decision","task dependency has no verified Studio project lineage"
 elif "existing process key" in reasons: action,why="owner_decision","production process-key collision is not a verified reusable system process"
 elif "foreign project canvas endpoint" in reasons: action,why="owner_decision","canvas crosses project access boundary"
 elif "non Studio project" in reasons: action,why="exclude","not attached to a Workspace Studio project"
 elif "slug conflict" in reasons: action,why="remap","use deterministic unique project slug suffix"
 elif "native transition pending" in reasons: action,why="remap","bind snapshot to dedicated folder for approved Studio project; retain source ACL metadata"
 elif reasons=={"related held row"}: action,why="owner_decision","dependent record waits for its root dependency disposition"
 elif ps and all(pp.get(x,{}).get("action")=="migrate" for x in ps): action,why="migrate","project ownership verified; preserve original owner, memberships and historical attribution"
 else: action,why="owner_decision","dependency lineage or intended access cannot be established"
 disp[key]={"action":action,"reason":why,"project_ids":sorted(ps),"unresolved_user_ids":unresolved,"record":r}
# Resolve cascaded holds after roots. Never release a row whose root is undecided.
for _ in range(len(held)+1):
 changed=False
 for key,x in disp.items():
  if x["action"]!="owner_decision" or set(x["record"].get("hold_reasons") or [])!={"related held row"}:continue
  roots={(z[0],z[1]) for z in x["record"].get("root_causes",[]) if len(z)>=2}
  rs=[disp.get(k) for k in roots]
  if roots and all(y and y["action"] in ("migrate","remap","reuse") for y in rs):
   x["action"]="migrate";x["reason"]="released after all root dependencies received deterministic migrate/remap/reuse dispositions";changed=True
  elif roots and all(y and y["action"]=="exclude" for y in rs):
   x["action"]="exclude";x["reason"]="exclusively dependent on records explicitly excluded";changed=True
 if not changed:break
# Folder plans: absent match -> new dedicated destination, not a blocker.
fp=[]
for f in folders:
 pid=int(f["source_project_id"])
 if pid in EXCLUDED_PROJECT_IDS:
  fp.append({"snapshot_id":f.get("trash_snapshot_id"),"project_id":pid,"project_name":f.get("source_project_name"),
   "source_folder_id":f.get("source_folder_id"),"action":"exclude","destination_mount_point":None,
   "reason":"owner-approved project exclusion; no Nextcloud destination work required"})
  continue
 elif pp.get(pid,{}).get("action")!="migrate":act,why,dest="owner_decision","project ownership/access must be resolved first",None
 elif f.get("production_destination_count")==1:act,why,dest="reuse","one exact existing production destination",f.get("proposed_production_mount_point")
 elif f.get("production_destination_count",0)==0:act,why,dest="create_dedicated_destination","Studio project is new to production; create a dedicated folder",f.get("proposed_production_mount_point")
 else:act,why,dest="owner_decision","multiple production destinations; do not choose automatically",None
 fp.append({"snapshot_id":f.get("trash_snapshot_id"),"project_id":pid,"project_name":f.get("source_project_name"),"source_folder_id":f.get("source_folder_id"),"source_mount_point":f.get("source_mount_point"),"proposed_production_mount_point":f.get("proposed_production_mount_point"),"snapshot":scrub(f.get("snapshot")),"source_folder_metadata":scrub(f.get("source_folder_metadata")),"source_users":scrub(f.get("source_users")),"source_file_paths_and_metadata":scrub(f.get("source_file_paths_and_metadata")),"source_group_names":scrub(f.get("source_group_names")),"source_group_assignments":scrub(f.get("source_group_assignments")),"source_group_memberships":scrub(f.get("source_group_memberships")),"source_acl":scrub(f.get("source_acl")),"source_manage_permissions":scrub(f.get("source_manage_permissions")),"file_path_count":f.get("file_path_count"),"action":act,"destination_mount_point":dest,"permission_policy":"preserve source group assignments, memberships, ACL and manage permissions; resolve exact production group/user mapping before provisioning","reason":why})
calendar_event_ids={str(k) for k in (decision_graph.get("ids") or {}).get("workspacestudiogoogleevent",{})}
if len(calendar_event_ids)!=EXPECTED_CALENDAR_EVENT_COUNT:
 raise SystemExit(f"expected {EXPECTED_CALENDAR_EVENT_COUNT} verified calendar events; found {len(calendar_event_ids)}")
excluded_calendar_event_ids={str(rid) for typ,rid in excluded_dependency_keys if typ=="workspacestudiogoogleevent"}
eligible_calendar_event_ids=calendar_event_ids-excluded_calendar_event_ids
calplan={"verified_event_count":len(calendar_event_ids),"event_count_to_migrate":len(eligible_calendar_event_ids),
 "excluded_event_count":len(excluded_calendar_event_ids),"excluded_event_ids":sorted(excluded_calendar_event_ids),
 "event_action":"migrate eligible events only; exclude events exclusively owned by projects #20, #22, #26 and #29",
 "external_account_action":"keep_disconnected","sync_enabled":False,"oauth_tokens_copied":False,
 "reason":"event records migrate independently of external OAuth synchronization; project-owned events are filtered by dependency ownership; reconnect external account only after owner verification",
 "account_evidence":scrub(calendar)}
rows=[]
owner=[]
for (t,rid),x in sorted(disp.items(),key=lambda z:(z[0][0],str(z[0][1]))):
 r=x["record"]; rows.append({"entity_type":t,"id":rid,"name":r.get("display_name"),"project_ids":x["project_ids"],"action":x["action"],"reason":x["reason"],"unresolved_user_ids":x["unresolved_user_ids"],"root_causes":r.get("root_causes"),"owner_references":scrub(r.get("owner_references",[]))})
 if x["action"]=="owner_decision":
  owner.append({"entity_type":t,"id":rid,"name":r.get("display_name"),"project_ids":x["project_ids"],"project_names":[projects[str(pid)].get("display_name") for pid in x["project_ids"] if str(pid) in projects],"reason":x["reason"],"unresolved_user_ids":x["unresolved_user_ids"],"owner_references":scrub(r.get("owner_references",[])),"recommended_action":"Confirm ownership, access scope or storage binding; do not discard"})
identity_rows=[{"source_user_id":uid,"name":iname(e),"role":role(e),"email":(e.get("identity") or {}).get("email"),"email_domain":((e.get("identity") or {}).get("email") or "").split("@")[-1],"reserved_fixture_principal":bool(e.get("reserved_or_fixture_principal")),"mapping":ip[uid]} for uid,e in sorted(iby.items())]
project_rows=[{"project_id":pid,"name":projects[str(pid)].get("display_name"),"action":pp[pid]["action"],"reason":pp[pid]["reason"]} for pid in sorted(pp)]
counts=Counter(x["action"] for x in rows); fcounts=Counter(x["action"] for x in fp); icounts=Counter(x["mapping"]["action"] for x in identity_rows)
# Summary is finalized after project-scope exclusions and dependency closure are calculated.
held_actions={(x["entity_type"],x["id"]):x["action"] for x in rows}
idmap={}
for typ, mapping in (decision_graph.get("ids") or {}).items():
 for old_id,new_id in mapping.items():
  try: old_num=int(old_id)
  except (TypeError,ValueError): continue
  if ((typ,old_num) in excluded_dependency_keys or (typ=="researchproject" and old_num in EXCLUDED_PROJECT_IDS) or (typ=="workspace" and old_num in EXCLUDED_WORKSPACE_IDS)): continue
  action=held_actions.get((typ,old_num))
  if action is None or action in ("migrate","remap","reuse"):
   idmap.setdefault(typ,{})[old_id]=new_id
# Staging workspace #2 is the verified Core Workspace identity; map it to production #75.
# Workspaces #3 and #12 are synthetic-only and deliberately have no production mapping.
workspace_map={"2":75}
# Unmapped identities referenced only by excluded records need no production identity.
required_user_ids=set()
for (typ,rid),x in disp.items():
 if x["action"]!="exclude": required_user_ids.update(users(x["record"]))
for ps,p in projects.items():
 for dep in p.get("dependencies",[]):
  key=(dep.get("entity_type"),dep.get("id"))
  if key in excluded_dependency_keys: continue
  for ref in dep.get("owner_references",[]):
   if ref.get("id") is not None:
    try: required_user_ids.add(int(ref["id"]))
    except (TypeError,ValueError): pass
for uid,plan in ip.items():
 if plan["action"] in ("owner_decision","create_inactive_historical_identity") and uid not in required_user_ids:
  plan["action"]="not_needed_excluded_scope"
  plan["reason"]="no remaining non-excluded migration record references this identity; all observed references belong to excluded QA scope"
identity_counts=Counter(x["action"] for x in ip.values())
identity_rows=[{"source_user_id":uid,"name":iname(e),"role":role(e),"email":(e.get("identity") or {}).get("email"),"email_domain":((e.get("identity") or {}).get("email") or "").split("@")[-1],"reserved_fixture_principal":bool(e.get("reserved_or_fixture_principal")),"mapping":ip[uid]} for uid,e in sorted(iby.items())]
remaining=[x for x in rows if x["action"]=="owner_decision"]
remaining_by_type=Counter(x["entity_type"] for x in remaining)
remaining_by_reason=Counter(x["reason"] for x in remaining)
remaining_by_project=Counter(str(pid) for x in remaining for pid in x["project_ids"] if pid not in EXCLUDED_PROJECT_IDS)
migratable_held=sum(1 for x in rows if x["action"] in ("migrate","remap","reuse"))
excluded_held=sum(1 for x in rows if x["action"]=="exclude")
excluded_dependencies=[{"entity_type":typ,"id":rid,"linked_project_ids":sorted(excluded_dependency_links.get((typ,rid),set())),
 "workspace_ids":sorted(w for w in EXCLUDED_WORKSPACE_IDS if (typ,rid) in excluded_workspace_dependency_keys),
 "reason":"exclusive dependency of owner-approved excluded project/workspace scope"}
 for typ,rid in sorted(excluded_dependency_keys,key=lambda x:(x[0],str(x[1])))]
overrides={"source_diagnostic_run":50347252480,"identity_plan":ip,"project_plan":pp,
 "record_dispositions":[{k:v for k,v in x.items() if k not in ("root_causes","owner_references")} for x in rows],
 "entity_id_map":idmap,"workspace_id_map":workspace_map,
 "exclude_project_ids":sorted(EXCLUDED_PROJECT_IDS),"exclude_workspace_ids":sorted(EXCLUDED_WORKSPACE_IDS),
 "exclude_project_dependencies":excluded_dependencies,"exclude_workspace_dependencies":[
  {"entity_type":typ,"id":rid,"workspace_ids":sorted(w for w in EXCLUDED_WORKSPACE_IDS if (typ,rid) in excluded_workspace_dependency_keys)}
  for typ,rid in sorted(excluded_workspace_dependency_keys,key=lambda x:(x[0],str(x[1])))],
 "nextcloud_destinations":fp,"google_calendar":calplan,"production_mutations":0,
 "requires_final_owner_approval":True}
summary={"source_diagnostic_run":50347252480,"held_record_count":len(held),"original_held_record_count":len(held),"remaining_held_record_count":len(remaining),"remaining_held_by_entity_type":dict(remaining_by_type),"remaining_held_by_reason":dict(remaining_by_reason),"remaining_held_by_project_id":dict(remaining_by_project),"migratable_held_record_count":migratable_held,"excluded_held_record_count":excluded_held,"records_dispositioned":len(rows),"record_actions":dict(counts),"projects":{str(k):v["action"] for k,v in pp.items()},"excluded_project_ids":sorted(EXCLUDED_PROJECT_IDS),"excluded_workspace_ids":sorted(EXCLUDED_WORKSPACE_IDS),"excluded_dependency_count":len(excluded_dependencies),"baseline_owner_decision_count":sum(1 for x in previous_held if x.get("action")=="owner_decision"),"identity_count":len(identity_rows),"identity_actions":dict(identity_counts),"nextcloud_snapshot_count":len(fp),"nextcloud_actions":dict(fcounts),"calendar_events_verified":len(calendar_event_ids),"calendar_events_to_migrate":len(eligible_calendar_event_ids),"calendar_events_excluded":len(excluded_calendar_event_ids),"calendar_sync":"disconnected","owner_decision_count":len(owner),"production_mutations":0}
outputs={"resolution-summary-private.json":summary,"held-record-dispositions-private.json":rows,"owner-decisions-private.json":owner,"identity-resolution-plan-private.json":identity_rows,"project-resolution-plan-private.json":project_rows,"nextcloud-destination-plan-private.json":fp,"google-calendar-disposition-private.json":calplan,"migration-resolution-overrides-private.json":overrides}
for name,data in outputs.items():
 path=OUT/name; raw=json.dumps(data,ensure_ascii=False,sort_keys=True,indent=2).encode(); tmp=path.with_suffix(path.suffix+".tmp")
 with tmp.open("wb") as f:f.write(raw)
 tmp.replace(path); print("PRIVATE_OUTPUT",name,"bytes",len(raw),"sha256",hashlib.sha256(raw).hexdigest())
print("STUDIO_RESOLUTION_SUMMARY",json.dumps(summary,sort_keys=True))
