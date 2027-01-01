import datetime, os, re, sys, json, shutil, subprocess as sp, io, contextlib
from collections import defaultdict, Counter
from pathlib import Path
assert os.geteuid()==0 and sys.argv[1].isdigit()
os.umask(0o077)
stage='gravitas-workspace-staging'
rev='2bcd9518f1a97d9c84375387345e7e1ef182697d'
def run(command, **kw):
    kw.setdefault("stderr",sp.PIPE)
    return sp.run(command,check=True,timeout=900,**kw)
def get(command):
    return run(command,stdout=sp.PIPE).stdout.decode().strip()

import hashlib,tarfile,sys,secrets,time,traceback
sys.excepthook=lambda typ,val,tb: print('Verification stopped',typ.__name__,[x.lineno for x in traceback.extract_tb(tb) if x.filename=='<stdin>'])
base=Path('/var/backups/gravitas-studio-rehearsal-50332849420')
assert base.resolve()==base and base.stat().st_uid==0 and base.stat().st_mode&0o077==0
checks={"stage.dump":"e84162b9b5b4b76dfc606945dfd1d586067945f014911e38aac9138f5ee7bc37","prod.dump":"15ef46516cecdc9484b9f048485f577ce7bce136a027ccc594ac3455ae67150b","private-review.json":"d59a7e596a2ab8fd0ef9c3f77822d9d19af8d048a1a3d5994ca1a6eaf08a6ebc","stage-uploads.tar":"0429000759c9f562e25277b8c3f549e9b3882244eb75c71a4e51bc97b840db3d","prod-uploads.tar":"839a3808f50757a3d109b82cbbbeb73b14d95caf28f8fa4584707220b6dae92f","stagenc.dump":"20edf9339e0ec45b144a029153b13e4077a7471218f096e3fff338a97c99b570","stagenc.tar":"856833b650817532c803e825c4becefd295d85e5195a8d9e49b726e3dad2f5ba","prodnc.dump":"2f84214de74fccc84aa6501ad30559906909060c2157ecfcf3a9c9f8009450a8","prodnc.tar":"2ec1dbfc138b5c63ef4cced982e517a39022fe73d1d7ca00f3346b51ae34b91b"}
for name,h in checks.items():
    path=base/name
    if name not in ('stage.dump','prod.dump','private-review.json','stagenc.dump','prodnc.dump'):continue
    assert path.is_file() and not path.is_symlink() and get(['sha256sum',str(path)]).split()[0]==h
print('Using immutable database inputs from 50332849420')
assert shutil.disk_usage('/var/lib/docker').free>4*1024**3
dbs={}
def query(env,sql):
    pre,db=dbs[env]
    wrapped="BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY; SET LOCAL statement_timeout='45s'; SET LOCAL lock_timeout='3s';\n"+sql+"\nROLLBACK;\n"
    result=run(pre+['psql','-X','-qAt','-v','ON_ERROR_STOP=1','-d',db],input=wrapped.encode(),stdout=sp.PIPE,stderr=sp.PIPE)
    return [json.loads(line) for line in result.stdout.splitlines()]
image=get(['docker','inspect','--format','{{.Image}}',stage+'-postgres'])
assert re.fullmatch('sha256:[a-f0-9]{64}',image)
def restore(container,db,path):
    cli=['docker','exec','-i','-u','postgres',container]
    run(cli+['createdb',db])
    # Stream the verified custom dump. Strip OAuth fields before COPY.
    with path.open('rb') as f, sp.Popen(cli+['pg_restore','-O','-x','--exit-on-error','-f','-'],stdin=f,stdout=sp.PIPE,stderr=sp.DEVNULL) as reader, sp.Popen(cli+['psql','-Xq','-v','ON_ERROR_STOP=1','-d',db],stdin=sp.PIPE,stdout=sp.DEVNULL,stderr=sp.DEVNULL) as writer:
        fields=None
        found=False
        for line in reader.stdout:
            if fields is None:
                if line.startswith(b'COPY '):
                    match=re.fullmatch(rb'COPY (\S+) \((.+)\) FROM stdin;\n',line)
                    assert match
                    table=match[1].lower()
                    fields=match[2].lower().replace(b'"',b'').split(b', ')
                    masked=[i for i,k in enumerate(fields) if re.search(rb'(access|refresh|oauth|id)_?token(?!_expires|_expiry)|credentials_json',k) and not re.search(rb'expir|_at$|_type$',k)]
                    if table.endswith(b'core_googlecalendarconnection'):
                        assert masked
                        found=True
            elif line==b'\\.\n':
                fields=None
            elif masked:
                values=line[:-1].split(b'\t')
                assert len(values)==len(fields)
                for i in masked:
                    if values[i]!=b'\\N':values[i]=b'{}' if fields[i].endswith(b'json') else b''
                line=b'\t'.join(values)+b'\n'
            writer.stdin.write(line)
        writer.stdin.close()
        assert reader.wait(timeout=60)==writer.wait(timeout=120)==0 and fields is None and found
    print('Restored with OAuth fields stripped',db)
    dbs[db]=(cli,db)


def restore_nextcloud(container,db,path):
    cli=['docker','exec','-i','-u','postgres',container]
    run(cli+['createdb',db])
    with path.open('rb') as f:
        listing=run(cli+['pg_restore','-l'],stdin=f,stdout=sp.PIPE).stdout.decode(errors='replace')
    available=set(re.findall(r'\bTABLE DATA public (\S+)',listing))
    selected=[t for t in ('oc_group_folders','oc_group_folders_groups','oc_group_folders_acl','oc_group_folders_manage','oc_group_user','oc_group','oc_user','oc_storages','oc_share','oc_mounts','oc_filecache') if t in available]
    assert {'oc_group_folders','oc_group_folders_groups'} <= set(selected)
    with path.open('rb') as f:
        run(cli+['pg_restore','-O','-x','--exit-on-error','--section=pre-data','-d',db],stdin=f)
    if selected:
        args=cli+['pg_restore','-O','-x','--exit-on-error','--data-only','-d',db]
        for table in selected:args+=['-t',table]
        with path.open('rb') as f:run(args,stdin=f)
    dbs[db]=(cli,db)
    return selected

def copy_instance():
    cid=get(['docker','run','--rm','--detach','--network','none','--cpus','1','--memory','1g','--pids-limit','128','--pull','never','-e','POSTGRES_PASSWORD='+secrets.token_hex(24),image,'postgres','-c','listen_addresses='])
    assert re.fullmatch('[a-f0-9]{64}',cid)
    return cid
def ready(cid):
    for i in range(90):
        if sp.run(['docker','exec',cid,'sh','-c','test "$(cat /proc/1/comm)" = postgres && pg_isready -U postgres'],capture_output=True).returncode==0:return
        time.sleep(1)
    raise RuntimeError()

import base64,copy
from decimal import Decimal
review=json.loads((base/'private-review.json').read_text())
dest=base/('diagnostic-'+sys.argv[1])
dest.mkdir(mode=0o700)
def save(name,x):
    data=json.dumps(x,default=str,sort_keys=False,ensure_ascii=False).encode()
    with (dest/name).open('xb') as f:f.write(data)
    print('Private evidence',name,len(data),hashlib.sha256(data).hexdigest())
def table_name(t):
    assert re.fullmatch('[a-z0-9_]+',t)
    return t if t in ('auth_user','django_content_type') else 'core_'+t
def tables(db):
    return {t.removeprefix('core_') for t in query(db,"SELECT to_json(tablename) FROM pg_tables WHERE schemaname='public' AND (tablename LIKE 'core_%' OR tablename IN ('auth_user','django_content_type'));")}
def dataset(db,allow):
    d={}
    sql=[]
    for t in sorted(allow&tables(db)):
        fields={'auth_user':'id,username,email,first_name,last_name,is_active,is_staff,is_superuser,date_joined,last_login',
                'googlecalendarconnection':'id,user_id,google_email,calendar_id',
                'workspacestudiogooglecalendar':'id,workspace_id,connection_id,calendar_id',
                'canonicalfile':'id,project_id,path,file_id,etag,object_type,object_id,deleted',
                'nextcloudidentity':'user_id,username'}.get(t,'*')
        sql.append(f"SELECT json_build_array('{t}',to_jsonb(q)) FROM (SELECT {fields} FROM {table_name(t)}) q;")
        d[t]={}
    for t,x in query(db,'\n'.join(sql)):
        d[t][x.get('id',x.get('user_id'))]=x
    return d
def references():
    return {(a.removeprefix('core_'),c):b.removeprefix('core_') for a,c,b in query('stage',"""SELECT json_build_array(a.relname,attr.attname,b.relname) FROM pg_constraint k JOIN pg_class a ON k.conrelid=a.oid JOIN pg_class b ON k.confrelid=b.oid JOIN pg_attribute attr ON attr.attrelid=a.oid AND attr.attnum=k.conkey[1] WHERE k.contype='f' AND a.relnamespace='public'::regnamespace;""")}
def norm(v):return (v or '').strip().casefold()
def calendar(s,p,users):
    mapping={}
    for cal in s['workspacestudiogooglecalendar'].values():
        conn=s['googlecalendarconnection'][cal['connection_id']]
        uid=users.get(conn['user_id'])
        account=norm(conn['google_email'])
        candidates=list(p.get('googlecalendarconnection',{}).values())
        by_user=[c for c in candidates if c['user_id']==uid]
        by_mail=[c for c in candidates if account and norm(c['google_email'])==account]
        by_external=[c for c in candidates if cal['calendar_id'] and cal['calendar_id']!='primary' and c['calendar_id']==cal['calendar_id']]
        exact=[c for c in by_user if c in by_mail and c in by_external]
        print('Calendar staging owner',conn['user_id'],'mapped production owner',uid,'production owner connections',len(by_user),'same Google account',len(by_mail),'same explicit calendar',len(by_external),'exact',len(exact))
        shared=[c for c in by_user if c in by_external]
        if len(exact)==1:mapping[conn['id']]=exact[0]['id']
        elif conn['user_id']==6 and uid==18 and len(shared)==1 and p['auth_user'][uid]['is_active']:
            # This tests the shared-calendar candidate on a disconnected copy only.
            mapping[conn['id']]=shared[0]['id']
            print('Disconnected shared calendar projection only, no OAuth or webhook writes')
        print('Calendar account evidence','source Google email present',bool(account),'Google equals source login',bool(account and account==norm(s['auth_user'][conn['user_id']]['email'])),'account matches production login IDs',[i for i,x in p['auth_user'].items() if account and norm(x['email'])==account],'Google matches production connection owner IDs',[c['user_id'] for c in by_mail],'explicit shared calendar',bool(cal['calendar_id'] and cal['calendar_id']!='primary'),'matching owner uses primary',any(c['calendar_id']=='primary' for c in by_user))
    return mapping
scope=set("""researchproject researchprojectprofile projectmembership operatingprocess operatingtask operatingtaskpredecessor operatingtask_studio_contributors operatingtaskcomment operatingtaskcomment_mentions operatingtaskattachment operatingtaskchecklistitem operatingtaskworkflow operatingtaskexternallink operatingmilestone operatingmilestone_studio_linked_tasks operatingmeeting strategicobjective keyresult keyresultmilestone initiative objectpolicy accessgrant studiobankthread studiomaterial tasknotificationpreference""".split())
extras=set('auth_user django_content_type googlecalendarconnection canonicalfile workspace workspaceprofile workspacemembership nextcloudidentity'.split())
kinds=dict(zip('task project area result objective initiative milestone meeting dependency checklist comment template series project-note'.split(),'operatingtask researchproject operatingprocess keyresult strategicobjective initiative operatingmilestone operatingmeeting operatingtaskpredecessor operatingtaskchecklistitem operatingtaskcomment workspacestudiotemplate workspacestudiomeetingseries workspacestudiocontextnote'.split()))
kinds['project-membership']='projectmembership'
def offline_sql(sql):
    cli,db=dbs['prod']
    assert cli==['docker','exec','-i','-u','postgres',cid] and db=='prod'
    return run(cli+['psql','-XAtq','-v','ON_ERROR_STOP=1','-d',db],input=sql,stdout=sp.PIPE).stdout
def prepare_schema(names,existing):
    added=sorted(names-existing)
    if added:
        opts=[v for t in added for v in ('-t','public.'+table_name(t))]
        ddl=run(dbs['stage'][0]+['pg_dump','--schema-only','-O','-x',*opts,'stage'],stdout=sp.PIPE).stdout
        offline_sql(b'BEGIN;\n'+ddl+b'\nCOMMIT;\n')
    def schema(db):
        return {(t.removeprefix('core_'),c):kind for t,c,kind in query(db,"""SELECT json_build_array(relname,attname,format_type(atttypid,atttypmod)) FROM pg_attribute JOIN pg_class ON attrelid=pg_class.oid WHERE relnamespace='public'::regnamespace AND relkind='r' AND attnum>0 AND NOT attisdropped;""")}
    a,b=schema('stage'),schema('prod')
    # V9 migration 0143 makes both OKR owners optional. Check the source schema first.
    nullable=set(query('stage',"""SELECT to_json(table_name) FROM information_schema.columns WHERE table_schema='public' AND column_name='owner_id' AND is_nullable='YES' AND table_name IN ('core_keyresult','core_strategicobjective');"""))
    assert nullable=={'core_keyresult','core_strategicobjective'}
    add=[f'ALTER TABLE {t} ALTER COLUMN owner_id DROP NOT NULL;' for t in sorted(nullable)]
    for (t,c),kind in a.items():
        if t not in names or (t,c) in b:continue
        assert re.fullmatch('[a-z0-9_]+',c) and re.fullmatch(r'[a-z0-9 ()]+',kind)
        add.append(f'ALTER TABLE {table_name(t)} ADD COLUMN "{c}" {kind};')
    add.extend(["CREATE UNIQUE INDEX trial_kr_code ON core_keyresult (objective_id,code) WHERE code<>'';", "CREATE UNIQUE INDEX trial_objective_code ON core_strategicobjective (workspace_id,code) WHERE code<>'';"])
    if add:offline_sql(('BEGIN;'+''.join(add)+'COMMIT;').encode())
    print('Offline schema projection',len(added),'new tables',len(add),'additive fields, release migrations still required')

def construct(s,p,fk,names):
    ids=defaultdict(dict)
    links=defaultdict(set)
    blocks=defaultdict(set)
    rows={}
    def hold(key,reason):blocks[key].add(reason)
    users=ids['auth_user']
    for i,j in review['identity_candidates'].items():
        i=int(i)
        assert s['auth_user'][i]['is_active'] and p['auth_user'][j]['is_active'] and norm(s['auth_user'][i]['email'])==norm(p['auth_user'][j]['email'])
        users[i]=j
    u=copy.deepcopy(s['auth_user'][4])
    assert norm(u['email'])=='info@graviquest.com' and 4 not in users
    u.update(id=max(p['auth_user'])+1,username='historic-studio-2-4',password='!',is_active=False,is_staff=False,is_superuser=False,last_login=None)
    assert not any(norm(x['email'])==norm(u['email']) or x['username']==u['username'] for x in p['auth_user'].values())
    users[4]=u['id']
    rows['auth_user',4]=u
    ids['workspace'][2]=75
    for d,w in ((s,2),(p,75)):
        assert [x['workspace_id'] for x in d['workspaceprofile'].values() if x['purpose']=='core']==[w]
    def research(d,w):
        return [r['workspace_id'] for r in d['workspaceprofile'].values() if r['purpose']=='research' and d['workspace'][r['workspace_id']]['organization_id']==d['workspace'][w]['organization_id']]
    a,b=research(s,2),research(p,75)
    if len(a)==len(b)==1:ids['workspace'][a[0]]=b[0]
    for i,x in s['django_content_type'].items():
        match=[j for j,y in p['django_content_type'].items() if (x['app_label'],x['model'])==(y['app_label'],y['model'])]
        if len(match)==1:ids['django_content_type'][i]=match[0]
    ids['googlecalendarconnection']=calendar(s,p,users)
    flags=review['flags']
    qa={i for i,x in s['auth_user'].items() if norm(x['email']).endswith(('@example.test','@example.invalid'))}
    system_keys={'content','research','commercial','technology','operations'}
    for t in sorted(names):
        start=max(p.get(t,{}) or [0])
        for offset,(i,row) in enumerate(sorted(s[t].items()),1):
            key=t,i
            if type(i)!=int:
                hold(key,'noninteger key');continue
            if t=='operatingprocess' and row['workspace_id']==2 and row['key'] in system_keys:
                system=[j for j,y in p[t].items() if y['workspace_id']==75 and row['key']==y['key']]
                if len(system)==1:
                    ids[t][i]=system[0]
                    target=p[t][system[0]]
                    print('System process binding',i,system[0],'same mapped owner',users.get(row['owner_id'])==target['owner_id'],'same workflow',row.get('flow')==target.get('flow'),'production unchanged')
                    continue
            if t=='tasknotificationpreference' and row['user_id'] in users:
                mapped_user=users[row['user_id']]
                matches=[y for y in p.get(t,{}).values() if y['user_id']==mapped_user]
                assert len(matches)<=1
                if matches:
                    existing=matches[0]
                    ids[t][i]=existing['id']
                    changes=[field for field in row if field not in ('user_id','id','updated_at','created_at') and row[field]!=existing.get(field)]
                    print('Retain production notification preference',existing['id'],'different settings count',len(changes))
                    continue
            ids[t][i]=start+offset
            rows[key]=copy.deepcopy(row)
            if t=='workspacestudiotrash':continue
            if t=='researchproject' and i not in {x['project_id'] for x in s['workspacestudioproject'].values()}:hold(key,'non Studio project')
            if t=='researchproject' and i in {20,22,26,29}:hold(key,'mixed QA and team evidence')
            if t=='researchproject' and i==32:print('Project 32 retained for offline trial under inactive historical identity')
            if t=='operatingtask' and i in {90,91,94,97,134}:hold(key,'team attribution, retain for review')
            if t=='workspacestudiogooglecalendar':
                rows[key].update(next_sync_at=None,sync_error='',last_sync_at=None,sync_token='',full_sync_at=None,requested_revision=0,lease_until=None,watch_channel=None,watch_token_digest='',watch_resource='',watch_expires_at=None,watch_retry_at=None,watch_message_number=0)

            if t=='operatingprocess' and any(x['workspace_id']==75 and x['key']==row['key'] for x in p[t].values()):hold(key,'existing process key')
            if t=='strategicobjective' and row.get('code') and any(x['workspace_id']==75 and x.get('code')==row['code'] for x in p[t].values()):hold(key,'existing objective code')
    for project in (20,22,26,29,32):
        tasks={i for i,x in s['operatingtask'].items() if x['project_id']==project}
        members={x['user_id'] for x in s['projectmembership'].values() if x['project_id']==project}
        actors=set()
        for t in ('operatingtaskcomment','operatingtaskattachment','operatingtaskchecklistitem'):
            for x in s.get(t,{}).values():
                if x['task_id'] in tasks:
                    actors.update(v for k,v in x.items() if fk.get((t,k))=='auth_user' and v)
        team=(actors|members|{s['operatingtask'][i]['owner_id'] for i in tasks}|{s['researchproject'][project]['owner_id']})-qa-{None}
        print('Project provenance',project,'team principals',len(team),'team activity principals',len(actors-qa),'tasks',len(tasks))
    print('Project workspace types',dict(Counter(x['workspace_id'] for x in s['researchproject'].values())),'workspace mapping',ids['workspace'])
    for i in (20,22,26,29,32):
        x=s['researchproject'][i]
        taskids={j for j,r in s['operatingtask'].items() if r['project_id']==i}
        gone={int(y['object_id']) for y in s['workspacestudiotrash'].values() if y['kind']=='task' and str(y['object_id']).isdigit()}
        print('Mixed project',i,'workspace',x['workspace_id'],'owner',x['owner_id'],'active tasks',len(taskids-gone),'team owned tasks',sorted(j for j in taskids if s['operatingtask'][j]['owner_id'] in users),'team member IDs',sorted({m['user_id'] for m in s['projectmembership'].values() if m['project_id']==i and m['user_id'] in users}))
    print('QA provenance',len(qa),'reserved principals. Mixed evidence remains on hold.')
    def remap(key,target,v):
        if v is None or v=='':return v
        if not str(v).isdigit() or int(v) not in ids.get(target,{}):
            hold(key,'reserved principal' if target=='auth_user' and v in qa else 'unmapped '+target)
            return v
        n=int(v)
        if (target,n) in rows:links[key].add((target,n))
        return str(ids[target][n]) if isinstance(v,str) else ids[target][n]
    json_fields=dict(kinds)
    json_fields.update(targetproject='researchproject',user='auth_user',actor='auth_user',assignee='auth_user',participant='auth_user',owner='auth_user',author='auth_user',reviewer='auth_user',member='auth_user',contributor='auth_user',process='operatingprocess',workspace='workspace',keyresult='keyresult',predecessor='operatingtask',parenttask='operatingtask')
    stats=Counter()
    def rewrite(key,x,field=''):
        label=re.sub('[^a-z]','',field.lower())
        if isinstance(x,list):return [rewrite(key,v,field) for v in x]
        if isinstance(x,dict):
            y={}
            for k,v in x.items():
                if k=='id' and isinstance(x.get('type'),str) and x.get('type') in kinds and isinstance(v,(str,int)):
                    y[k]=remap(key,kinds[x['type']],v)
                elif str(k).isdigit() and label=='placements':
                    y[str(remap(key,'operatingtask',k))]=rewrite(key,v,k)
                else:y[k]=rewrite(key,v,k)
            return y
        entity=re.sub('ids?$','',label)
        if str(x).isdigit() and entity in json_fields:
            stats['mapped or held']+=1
            return remap(key,json_fields[entity],x)
        if isinstance(x,str) and re.fullmatch(r'(project|task|meeting|area|objective|result|milestone|workflow):[0-9]+',x):
            a,b=x.split(':')
            return a+':'+remap(key,kinds.get(a,'researchproject'),b)
        if str(x).isdigit() and label.endswith(('id','ids')) and label!='id':
            if re.fullmatch('[a-z]{1,28}ids?',label):print('Review numeric JSON field',key[0],label)
            hold(key,'unknown embedded id');stats['unclassified']+=1
        return x
    def map_layout(layout,task):
        out=copy.deepcopy(layout)
        def endpoint(v):
            return task(v) if str(v).isdigit() else v
        if 'positions' in out:
            out['positions']={endpoint(k):v for k,v in layout['positions'].items()}
            assert len(out['positions'])==len(layout['positions'])
        for group in out.get('groups',[]):
            group['members']=[endpoint(v) for v in group['members']]
        for edge in out.get('arrows',[])+out.get('loops',[]):
            for field in ('from','to'):edge[field]=endpoint(edge[field])
        if 'handoffs' in out:out['handoffs']=[[endpoint(v) for v in pair] for pair in layout['handoffs']]
        if 'arrow_labels' in out:
            labels={}
            for k,v in layout['arrow_labels'].items():
                if k.startswith('dependency:'):k='dependency:'+'/'.join(endpoint(item) for item in k[11:].split('/'))
                assert k not in labels
                labels[k]=v
            out['arrow_labels']=labels
        return out
    bindings={}
    for key,x in rows.items():
        t,i=key
        if t=='auth_user':continue
        x['id']=ids[t][i]
        for c,v in list(x.items()):
            if t=='workspacestudiotrash' and c=='native_snapshot' and isinstance(v,dict) and v.get('folder_id') is not None:
                # External Nextcloud identity. Preserve the source snapshot privately,
                # never bind a staging folder or its ACL to a production project.
                assert x['kind']=='project' and type(v['folder_id']) is int and isinstance(v.get('groups'),dict)
                if x['native_state']!='complete' or x['native_operation']!='trash':hold(key,'native transition pending')
                bindings[i]=dict(source_project=int(s[t][i]['object_id']),snapshot=copy.deepcopy(v))
                x[c]={}
                continue
            if (t,c) in fk:x[c]=remap(key,fk[t,c],v)
            elif t=='workspacestudiocanvas' and c=='canvas':
                def task_endpoint(n):
                    task=s['operatingtask'].get(int(n))
                    if task and task['project_id']!=s[t][i]['project_id']:hold(key,'foreign project canvas endpoint')
                    return remap(key,'operatingtask',n)
                x[c]=map_layout(rewrite(key,v,c),task_endpoint)
            elif isinstance(v,(dict,list)):x[c]=rewrite(key,v,c)
        if t=='workspacestudiotrash':
            obj=kinds.get(x['kind'],'unknown')
            x['object_id']=remap(key,obj,x['object_id'])
            objkey=(obj,int(s[t][i]['object_id'])) if str(s[t][i]['object_id']).isdigit() else None
            if objkey in rows:links[objkey].add(key)
        if t in ('objectpolicy','accessgrant'):
            ct=s['django_content_type'][s[t][i]['content_type_id']]
            target=ct['model'] if ct['app_label']=='core' else 'external'
            if target not in names:hold(key,'outside Studio grants')
            else:
                x['object_id']=remap(key,target,x['object_id'])
                original=s[t][i]['object_id']
                if str(original).isdigit() and (target,int(original)) in rows:links[target,int(original)].add(key)
        if t=='workspacestudiocontextnote':
            if x.get('source_project_id'):x['source_project_id']=remap(key,'researchproject',x['source_project_id'])
            if x.get('context_id'):x['context_id']=remap(key,kinds.get(x['context_type'],'unknown'),x['context_id'])
        if t=='researchprojectprofile':
            if x.get('nextcloud_root'):x['nextcloud_root']=x['nextcloud_root'].replace('GRV-%06d'%s[t][i]['project_id'],'GRV-%06d'%x['project_id'])
            if x.get('public_slug') and any(y.get('public_slug')==x['public_slug'] for y in p[t].values()):hold(key,'slug conflict')
        if t=='projectmembership':
            proj=('researchproject',s[t][i]['project_id'])
            if proj in rows:links[proj].add(key)
        if t=='workspacestudiogoogleevent':
            x['pending_push']=False
            x['sync_error']=''
        if t=='operatingtaskattachment':hold(key,'attachment object store binding')
        if t=='workspacestudiocontextattachment':hold(key,'content binding')
    for t,i in list(rows):
        if t=='researchprojectprofile':
            links['researchproject',s[t][i]['project_id']].add((t,i))
        if t=='workspacestudiomeetingdetails':
            links['operatingmeeting',s[t][i]['meeting_id']].add((t,i))
    print('Embedded fields',dict(stats))
    for t,i in rows:
        if t=='workspacestudiogoogleevent':
            links['operatingmeeting',s[t][i]['meeting_id']].add((t,i))
        if t=='workspacestudioproject':links['researchproject',s[t][i]['project_id']].add((t,i))
    while True:
        bad={k for k in rows if k not in blocks and links[k]&blocks.keys()}
        if not bad:break
        for k in bad:hold(k,'related held row')
    eligible={k:x for k,x in rows.items() if k not in blocks}
    for i,b in bindings.items():
        k=('workspacestudiotrash',i)
        assert b['snapshot']==s[k[0]][i]['native_snapshot']
        b['trial_target']=eligible[k]['object_id'] if k in eligible else None
        if k in eligible:
            assert int(b['trial_target'])==ids['researchproject'][b['source_project']]
            assert not eligible[k]['native_snapshot']
    save('deferred-native-bindings.json',bindings)
    print('Release gate: external snapshots requiring destination binding',[(i,b['source_project'],b['trial_target']) for i,b in bindings.items()])
    assert not ({212,219}&set(ids['researchproject'].values()))
    checked=Counter()
    def canvas_targets(value):
        if isinstance(value,dict):
            for field,v in value.items():
                if re.sub('[^a-z]','',field.lower()) in ('targetproject','targetprojectid') and str(v).isdigit():yield int(v)
                yield from canvas_targets(v)
        elif isinstance(value,list):
            for item in value:yield from canvas_targets(item)
    for (t,i),x in eligible.items():
        if t=='auth_user':continue
        if t=='workspacestudiocanvas':
            expected=[ids['researchproject'][n] for n in canvas_targets(s[t][i])]
            assert list(canvas_targets(x))==expected
            checked['canvas targets']+=len(expected)
            project=s[t][i]['project_id']
            def verify_endpoint(n):
                task=int(n)
                assert ('operatingtask',task) in eligible and s['operatingtask'][task]['project_id']==project
                checked['canvas task references']+=1
                return str(ids['operatingtask'][task])
            original=s[t][i]['canvas']
            layout=map_layout(original,verify_endpoint)
            for field in ('positions','groups','arrows','loops','handoffs','arrow_labels'):
                assert layout.get(field)==x['canvas'].get(field)
            for old,new in zip(original.get('nodes',[]),x['canvas'].get('nodes',[])):
                if old.get('milestoneId'):assert str(ids['operatingmilestone'][int(old['milestoneId'])])==new['milestoneId']
        for c,v in s[t][i].items():
            if (t,c) in fk and v is not None and v!='':
                target=fk[t,c]
                assert str(x[c])==str(ids[target][int(v)]),(t,c)
                checked[target]+=1
                if target=='auth_user' and v==4:checked['historical attribution']+=1
    for project in (20,22,26,29):
        q=s['researchproject'][project]
        workspace=q['workspace_id']
        print('Deferred project scope',project,'same organization',s['workspace'][workspace]['organization_id']==s['workspace'][2]['organization_id'],'workspace purpose',[z['purpose'] for z in s['workspaceprofile'].values() if z['workspace_id']==workspace],'team-owned dependencies',dict(Counter(t for (t,i) in blocks if s[t][i].get('project_id')==project and s[t][i].get('owner_id') in users)))
    print('Verified mapped foreign keys',dict(checked))
    assert len([1 for t,i in eligible if t=='workspacestudiogoogleevent'])==len(s['workspacestudiogoogleevent'])==419
    def explain(k,seen):
        if k in seen:return set()
        seen.add(k)
        why={(k[0],k[1],v) for v in blocks.get(k,()) if v!='related held row'}
        for ref in links.get(k,set())&blocks.keys():why.update(explain(ref,seen))
        return why
    for root in [('researchproject',14),('operatingtask',40),('operatingtask',134)]:
        if root in blocks:print('Held root',root,'sources',sorted(explain(root,set()))[:12])
    for t,i in sorted(blocks):
        if t in ('operatingtaskworkflow','strategicobjective','keyresult','operatingprocess','operatingtaskattachment','workspacestudiocanvas','workspacestudiomeetingseries','tasknotificationpreference','workspacestudiocontextnote'):
            print('Deferred source',t,i,sorted(explain((t,i),set()))[:3])
    assert not any(x['user_id'] in {v['user_id'] for v in p.get(t,{}).values()} for (t,i),x in eligible.items() if t=='tasknotificationpreference')
    print('Historical identity project ownership',[(i,x['owner_id']==users[4]) for (t,i),x in eligible.items() if t=='researchproject' and s[t][i]['owner_id']==4])
    print('Project target keys',[(i,x['id']) for (t,i),x in eligible.items() if t=='researchproject'])
    print('Held non-reserved project candidates',[i for t,i in blocks if t=='researchproject' and s[t][i]['owner_id'] not in qa])
    for t in ['researchproject','operatingtask','workspacestudiomeetingdetails','operatingmeeting','workspacestudiocanvas']:
        print('Hold summary',t,dict(Counter(r for k,reasons in blocks.items() if k[0]==t for r in reasons)))
    print('Reasons',dict(Counter(reason for r in blocks.values() for reason in r)))
    print('Held by model',dict(Counter(k[0] for k in blocks)))
    save('decisions.json',{'ids':ids,'holds':[[t,i,sorted(v)] for (t,i),v in blocks.items()],'links':[[t,i,sorted(v)] for (t,i),v in links.items()]})
    return eligible,ids,links,blocks


def redact(value):
    secret=re.compile(r'(token|secret|password|credential|authorization|cookie|client.?key|private.?key)',re.I)
    if isinstance(value,dict):
        return {k:('[REDACTED]' if secret.search(str(k)) else redact(v)) for k,v in value.items()}
    if isinstance(value,list):return [redact(v) for v in value]
    if isinstance(value,tuple):return [redact(v) for v in value]
    return value

def display_name(row):
    for k in ('name','title','display_name','summary','code','slug','username'):
        if row.get(k):return str(row[k])
    return ''

def diagnostic_report(s,p,ids,links,held,nc_loaded):
    def identity(source_id,source='stage'):
        record=s.get('auth_user',{}).get(source_id) if source=='stage' else p.get('auth_user',{}).get(source_id)
        return redact(record) if record else None
    def user_mapping(source_id):
        mapped=ids.get('auth_user',{}).get(source_id)
        target=p.get('auth_user',{}).get(mapped) if isinstance(mapped,int) else None
        return {'source':identity(source_id),'mapped_production_id':mapped,
                'production_identity':redact(target) if target else None,
                'mapping_kind':'new_historical_identity' if source_id==4 else ('mapped' if target else 'unmapped')}
    def explain(key,seen):
        if key in seen:return set()
        seen.add(key)
        why={(key[0],key[1],v) for v in held.get(key,()) if v!='related held row'}
        for ref in links.get(key,set()) & held.keys():why.update(explain(ref,seen))
        return why
    def owner_refs(row):
        out=[]
        for field,value in row.items():
            label=field.lower()
            if value is not None and isinstance(value,int) and label.endswith('_id') and any(x in label for x in ('owner','user','author','actor','creator','assignee','reviewer','member','participant','assigner')):
                out.append({'field':field,'id':value,'identity':user_mapping(value) if value in s.get('auth_user',{}) else None})
        return out
    held_records=[]
    for key,reasons in sorted(held.items()):
        table,row_id=key
        row=s.get(table,{}).get(row_id,{})
        direct=sorted([[t,i] for t,i in links.get(key,set())])
        reverse=sorted([[t,i] for (t,i),refs in links.items() if key in refs])
        held_records.append({
            'entity_type':table,'id':row_id,'display_name':display_name(row),
            'source_project_id':row.get('project_id'),
            'owner_references':owner_refs(row),
            'hold_reasons':sorted(reasons),
            'root_causes':sorted([list(x) for x in explain(key,set())]),
            'dependencies_out':direct,'dependencies_in':reverse,
            'source_record':redact(row)
        })
    save('held-record-disposition.json',held_records)

    project_report={}
    for pid in (20,22,26,29):
        project=s.get('researchproject',{}).get(pid,{})
        profile=[x for x in s.get('researchprojectprofile',{}).values() if x.get('project_id')==pid]
        memberships=[x for x in s.get('projectmembership',{}).values() if x.get('project_id')==pid]
        task_ids={i for i,x in s.get('operatingtask',{}).items() if x.get('project_id')==pid}
        meeting_ids={i for i,x in s.get('operatingmeeting',{}).items() if x.get('project_id')==pid}
        grants=[]
        for table in ('accessgrant','objectpolicy'):
            for row in s.get(table,{}).values():
                ct=s.get('django_content_type',{}).get(row.get('content_type_id'),{})
                model=ct.get('model')
                object_id=str(row.get('object_id'))
                if (model=='researchproject' and object_id==str(pid)) or (model=='operatingtask' and object_id in {str(x) for x in task_ids}) or (model=='operatingmeeting' and object_id in {str(x) for x in meeting_ids}):
                    grants.append({'entity_type':table,'content_type_model':model,'record':redact(row)})
        dependencies=[]
        for table,records in s.items():
            if not isinstance(records,dict):continue
            for rid,row in records.items():
                if not isinstance(row,dict):continue
                direct=row.get('project_id')==pid
                task_link=any(row.get(field) in task_ids for field in ('task_id','operatingtask_id','parent_task_id'))
                meeting_link=row.get('meeting_id') in meeting_ids
                if direct or task_link or meeting_link:
                    dep_key=(table,rid)
                    linked_projects=sorted([source_id for (source_type,source_id),refs in links.items() if source_type=='researchproject' and dep_key in refs])
                    if direct and pid not in linked_projects:linked_projects.append(pid)
                    dependencies.append({'entity_type':table,'id':rid,'display_name':display_name(row),
                                         'relationship':'project' if direct else ('task' if task_link else 'meeting'),
                                         'owner_references':owner_refs(row),'held':dep_key in held,
                                         'linked_project_ids':sorted(set(linked_projects)),
                                         'shared_with_other_projects':any(x!=pid for x in linked_projects),
                                         'record':redact(row)})
        workspace_id=project.get('workspace_id')
        workspace=s.get('workspace',{}).get(workspace_id,{})
        workspace_profiles=[x for x in s.get('workspaceprofile',{}).values() if x.get('workspace_id')==workspace_id]
        workspace_memberships=[]
        for member in s.get('workspacemembership',{}).values():
            if member.get('workspace_id')==workspace_id:
                uid=member.get('user_id')
                workspace_memberships.append({'membership':redact(member),'identity':user_mapping(uid) if uid in s.get('auth_user',{}) else None})
        owner_id=project.get('owner_id')
        member_details=[]
        for member in memberships:
            uid=member.get('user_id')
            member_details.append({'membership':redact(member),'identity':user_mapping(uid) if uid in s.get('auth_user',{}) else None})
        project_report[str(pid)]={
            'project':redact(project),'display_name':display_name(project),
            'owner':user_mapping(owner_id) if owner_id in s.get('auth_user',{}) else None,
            'workspace':redact(workspace),'workspace_profiles':redact(workspace_profiles),
            'workspace_owner':user_mapping(workspace.get('owner_id')) if workspace.get('owner_id') in s.get('auth_user',{}) else None,
            'workspace_memberships':workspace_memberships,
            'same_organization_as_core':bool(workspace and s.get('workspace',{}).get(2,{}).get('organization_id')==workspace.get('organization_id')),
            'project_profiles':redact(profile),'memberships':member_details,
            'access_grants_and_policies':grants,'dependencies':dependencies,
            'migration_classification':'exclude_personal_workspace' if pid==29 else 'preserve_original_ownership_and_permissions'
        }
    save('project-ownership-and-access.json',project_report)

    qa={i for i,x in s.get('auth_user',{}).items() if norm(x.get('email')).endswith(('@example.test','@example.invalid'))}
    candidates={int(k):int(v) for k,v in review.get('identity_candidates',{}).items()}
    identities=[]
    for uid,row in sorted(s.get('auth_user',{}).items()):
        identities.append({'source_user_id':uid,'identity':redact(row),
                           'review_candidate_production_id':candidates.get(uid),
                           'resolved_mapping':user_mapping(uid),
                           'reserved_or_fixture_principal':uid in qa})
    save('identity-resolution-private.json',identities)

    def nc_tables(db):
        return {x for x in query(db,"SELECT to_json(tablename) FROM pg_tables WHERE schemaname='public';")}
    nc_available={db:nc_tables(db) for db in ('stagenc','prodnc')}
    def nc_all(db,table):
        if table not in nc_available[db]:return []
        assert re.fullmatch(r'oc_[a-z0-9_]+',table)
        return query(db,f'SELECT to_jsonb(x) FROM public.{table} x;')
    def nc_filtered(db,folder_id):
        if 'oc_filecache' not in nc_available[db]:return []
        needle=f'__groupfolders/{folder_id}/'
        return query(db,"SELECT to_jsonb(x) FROM public.oc_filecache x WHERE position('"+needle+"' in path)>0;")
    stage_folders=nc_all('stagenc','oc_group_folders')
    prod_folders=nc_all('prodnc','oc_group_folders')
    stage_groups=nc_all('stagenc','oc_group_folders_groups')
    prod_groups=nc_all('prodnc','oc_group_folders_groups')
    stage_acl=nc_all('stagenc','oc_group_folders_acl')
    prod_acl=nc_all('prodnc','oc_group_folders_acl')
    prod_manage=nc_all('prodnc','oc_group_folders_manage')
    stage_manage=nc_all('stagenc','oc_group_folders_manage')
    stage_group_users=nc_all('stagenc','oc_group_user')
    stage_group_names=nc_all('stagenc','oc_group')
    stage_users=nc_all('stagenc','oc_user')
    folder_report=[]
    for rid,row in s.get('workspacestudiotrash',{}).items():
        snap=row.get('native_snapshot')
        if not isinstance(snap,dict) or snap.get('folder_id') is None:continue
        project_id=int(row.get('object_id')) if str(row.get('object_id','')).isdigit() else None
        if row.get('kind')!='project' or project_id is None:continue
        folder_id=int(snap['folder_id'])
        source=[x for x in stage_folders if str(x.get('folder_id'))==str(folder_id)]
        target_project=None if project_id==29 else ids.get('researchproject',{}).get(project_id)
        target_mount=f'GRV-{target_project:06d}' if isinstance(target_project,int) else None
        target=[x for x in prod_folders if x.get('mount_point')==target_mount] if target_mount else []
        groups=[x for x in stage_groups if str(x.get('folder_id'))==str(folder_id)]
        acls=[x for x in stage_acl if str(x.get('folder_id'))==str(folder_id)]
        manages=[x for x in stage_manage if str(x.get('folder_id'))==str(folder_id)]
        paths=nc_filtered('stagenc',folder_id)
        group_ids={str(x.get('group_id')) for x in groups}
        group_user_rows=[x for x in stage_group_users if str(x.get('gid')) in group_ids]
        group_names=[x for x in stage_group_names if str(x.get('gid')) in group_ids or str(x.get('id')) in group_ids]
        user_ids={str(x.get('uid')) for x in group_user_rows}
        user_rows=[x for x in stage_users if str(x.get('uid')) in user_ids]
        folder_report.append({
            'trash_snapshot_id':rid,'source_project_id':project_id,
            'source_project_name':display_name(s.get('researchproject',{}).get(project_id,{})),
            'source_folder_id':folder_id,'snapshot':redact(snap),
            'source_folder_metadata':redact(source),'source_mount_point':source[0].get('mount_point') if source else None,
            'source_group_assignments':redact(groups),'source_group_names':redact(group_names),
            'source_group_memberships':redact(group_user_rows),'source_users':redact(user_rows),
            'source_acl':redact(acls),'source_manage_permissions':redact(manages),
            'source_file_paths_and_metadata':redact(paths),
            'proposed_production_project_id':target_project,'proposed_production_mount_point':target_mount,
            'existing_production_folder':redact(target),
            'existing_production_group_assignments':redact([x for x in prod_groups if target and str(x.get('folder_id'))==str(target[0].get('folder_id'))]),
            'existing_production_acl':redact([x for x in prod_acl if target and str(x.get('folder_id'))==str(target[0].get('folder_id'))]),
            'existing_production_manage_permissions':redact([x for x in prod_manage if target and str(x.get('folder_id'))==str(target[0].get('folder_id'))]),
            'migration_disposition':'excluded_project_29' if project_id==29 else ('mapped_to_existing_folder' if len(target)==1 else 'destination_unresolved'),
            'source_folder_count':len(source),'production_destination_count':len(target),'file_path_count':len(paths)
        })
    save('nextcloud-folder-paths-permissions-and-destinations.json',folder_report)

    calendar_report=[]
    for cal in s.get('workspacestudiogooglecalendar',{}).values():
        conn=s.get('googlecalendarconnection',{}).get(cal.get('connection_id'),{})
        uid=conn.get('user_id')
        mapped_uid=ids.get('auth_user',{}).get(uid)
        account=norm(conn.get('google_email'))
        candidates=list(p.get('googlecalendarconnection',{}).values())
        by_user=[c for c in candidates if c.get('user_id')==mapped_uid]
        by_mail=[c for c in candidates if account and norm(c.get('google_email'))==account]
        calendar_id=cal.get('calendar_id') or conn.get('calendar_id')
        by_calendar=[c for c in candidates if calendar_id and calendar_id!='primary' and c.get('calendar_id')==calendar_id]
        exact=[c for c in by_user if c in by_mail and c in by_calendar]
        calendar_report.append({
            'staging_calendar_record':{k:v for k,v in cal.items() if not re.search(r'(token|secret|credential|password)',k,re.I)},
            'staging_connection_identity':{k:v for k,v in conn.items() if k in ('id','user_id','google_email','calendar_id')},
            'staging_user':identity(uid),'mapped_production_user_id':mapped_uid,
            'production_user':redact(p.get('auth_user',{}).get(mapped_uid,{})),
            'production_candidates_by_owner':[{k:v for k,v in c.items() if k in ('id','user_id','google_email','calendar_id')} for c in by_user],
            'production_candidates_by_google_identity':[{k:v for k,v in c.items() if k in ('id','user_id','google_email','calendar_id')} for c in by_mail],
            'production_candidates_by_explicit_calendar':[{k:v for k,v in c.items() if k in ('id','user_id','google_email','calendar_id')} for c in by_calendar],
            'exact_identity_calendar_matches':[{k:v for k,v in c.items() if k in ('id','user_id','google_email','calendar_id')} for c in exact],
            'identity_status':'verified_exact_match' if len(exact)==1 else ('ambiguous' if len(exact)>1 else 'no_exact_verified_match'),
            'sync_enabled':False,'oauth_token_material_copied':False
        })
    save('google-calendar-account-identity-evidence.json',calendar_report)

    reasons=Counter(reason for values in held.values() for reason in values)
    by_type=Counter(table for table,_ in held)
    project_hold_counts=Counter()
    for (table,rid) in held:
        row=s.get(table,{}).get(rid,{})
        pid=row.get('project_id') if isinstance(row,dict) else None
        if pid is not None:project_hold_counts[str(pid)]+=1
    summary={
        'held_record_count':len(held),'held_by_entity_type':dict(by_type),
        'held_by_reason':dict(reasons),'held_by_project_id':dict(project_hold_counts),
        'staging_identity_count':len(s.get('auth_user',{})),
        'deterministic_user_mapping_count':sum(1 for uid in s.get('auth_user',{}) if ids.get('auth_user',{}).get(uid) is not None),
        'reserved_principal_count':len(qa),'project_diagnostic_count':len(project_report),
        'nextcloud_snapshot_count':len(folder_report),
        'nextcloud_snapshots_with_unique_existing_destination':sum(x['production_destination_count']==1 for x in folder_report),
        'calendar_connection_count':len(calendar_report),
        'calendar_exact_identity_matches':sum(x['identity_status']=='verified_exact_match' for x in calendar_report),
        'calendar_unresolved_count':sum(x['identity_status']!='verified_exact_match' for x in calendar_report),
        'nextcloud_databases_loaded':nc_loaded
    }
    save('summary-private.json',summary)
    return summary


def encode(x):
    return base64.b64encode(json.dumps(x,ensure_ascii=False,allow_nan=False).encode()).decode()
def execute(rows,ids,links,s):
    grouped=defaultdict(list)
    for (t,i),x in rows.items():grouped[t].append(x)
    for t in grouped:
        assert all(type(x.get('id'))==int for x in grouped[t])
    print('Calendar projection coverage',len(grouped.get('workspacestudiogoogleevent',[])),'of',len(s['workspacestudiogoogleevent']))
    print('Native table candidates',{k:len(v) for k,v in grouped.items()})
    assert rows['auth_user',4]['is_active']==False
    cli=['BEGIN;','SET CONSTRAINTS ALL DEFERRED;','CREATE TEMP TABLE saved_preferences ON COMMIT DROP AS SELECT * FROM core_tasknotificationpreference;']
    for t in sorted(grouped):
        name=table_name(t)
        cli.append(f'CREATE TEMP TABLE before_{t} ON COMMIT DROP AS SELECT * FROM {name};')
    for t in sorted(grouped,key=lambda k:k!='auth_user'):
        name=table_name(t)
        payload=encode(grouped[t])
        cli.append(f"""CREATE TEMP TABLE input_{t} ON COMMIT DROP AS SELECT * FROM jsonb_populate_recordset(NULL::{name},convert_from(decode('{payload}','base64'),'UTF8')::jsonb);
        INSERT INTO {name} OVERRIDING SYSTEM VALUE SELECT * FROM input_{t};""")
    cli.append('SET CONSTRAINTS ALL IMMEDIATE;')
    for t in sorted(grouped):
        name=table_name(t)
        cli.append(f"""DO $guard$ BEGIN
            IF EXISTS (SELECT to_jsonb(b) FROM before_{t} b EXCEPT SELECT to_jsonb(r) FROM {name} r)
            OR EXISTS (SELECT to_jsonb(a) FROM input_{t} a EXCEPT SELECT to_jsonb(r) FROM {name} r)
            OR (SELECT COUNT(*) FROM {name})<>(SELECT COUNT(*) FROM before_{t})+{len(grouped[t])}
            THEN RAISE EXCEPTION 'integrity'; END IF;
        END $guard$;""")
    cli.append("""DO $guard$ BEGIN
        IF EXISTS (SELECT to_jsonb(b) FROM saved_preferences b EXCEPT SELECT to_jsonb(n) FROM core_tasknotificationpreference n)
        OR NOT EXISTS (SELECT 1 FROM core_workspace WHERE id=75)
        OR EXISTS (SELECT 1 FROM auth_user WHERE username='historic-studio-2-4' AND (is_staff OR is_active OR is_superuser OR password NOT LIKE '!%'))
        THEN RAISE EXCEPTION 'identity'; END IF;
    END $guard$;""")
    if 'workspacestudiogoogleevent' in grouped:
        cli.append("""DO $guard$ BEGIN
            IF EXISTS (SELECT 1 FROM core_workspacestudiogoogleevent WHERE pending_push)
            OR EXISTS (SELECT 1 FROM core_workspacestudiogooglecalendar WHERE watch_channel IS NOT NULL OR sync_token<>'' OR watch_token_digest<>'')
            THEN RAISE EXCEPTION 'sync state'; END IF;
        END $guard$;""")
    if 'operatingtaskpredecessor' in grouped:
        cli.append("""DO $guard$ BEGIN
        IF EXISTS(WITH RECURSIVE edge(a,b) AS (
          SELECT task_id,predecessor_id FROM input_operatingtaskpredecessor e
          WHERE NOT EXISTS (SELECT 1 FROM core_workspacestudiotrash z WHERE z.kind='dependency' AND z.object_id=e.id::text)
          UNION SELECT id,dependency_id FROM core_operatingtask WHERE workspace_id=75 AND dependency_id IS NOT NULL),
          path(a,b) AS (SELECT * FROM edge UNION SELECT p.a,e.b FROM path p JOIN edge e ON p.b=e.a)
          SELECT 1 FROM path WHERE a=b)
        THEN RAISE EXCEPTION 'dependency cycle'; END IF;
        END $guard$;""")
    cli.append("SELECT json_build_array('preserved Core owner',owner_id IS NOT DISTINCT FROM "+("NULL" if original_owner is None else str(int(original_owner)))+") FROM core_workspace WHERE id=75;")
    cli.append('ROLLBACK;')
    try:
        out=offline_sql(('\n'.join(cli)).encode())
        assert json.loads(out.strip())[1] is True
        print('Native inserts verified and rolled back',len(rows),'all previous rows identical in affected tables, Core owner unchanged')
    except sp.CalledProcessError as e:
        error=e.stderr.decode(errors='replace')
        save('insert-error.json',error[:2048])
        print('Schema fields involved',sorted(set(re.findall(r'(?:column|constraint|relation) "([a-z0-9_]{1,63})"',error))))
        print('Insert blocked', [k for k in ('duplicate key','foreign key','not-null','does not exist','check constraint','syntax error','invalid input','dependency cycle','integrity','too long','cannot insert') if k in error],sorted(t for t in grouped if table_name(t) in error))
        raise
def safe(section,action):
    try:action()
    except Exception as e:
        print('Blocked',section,type(e).__name__,[x.lineno for x in traceback.extract_tb(e.__traceback__) if x.filename=='<stdin>'])
        if isinstance(e,sp.CalledProcessError):
            save(section+'-error.json',e.stderr.decode(errors='replace')[:2048])
            print('SQL failure categories',[k for k in ('already exists','does not exist','violates','invalid','permission denied','syntax error','duplicate key','null value') if k in e.stderr.decode(errors='replace')])
        problems.append(section)

capture=io.StringIO()
cid=None
try:
    with contextlib.redirect_stdout(capture):
        cid=copy_instance()
        ready(cid)
        for db in ('stage','prod'):restore(cid,db,base/(db+'.dump'))
        nc_loaded={}
        for db in ('stagenc','prodnc'):nc_loaded[db]=restore_nextcloud(cid,db,base/(db+'.dump'))
        names=(scope|{t for t in tables('stage') if t.startswith('workspacestudio')})&tables('stage')
        s=dataset('stage',names|extras)
        p=dataset('prod',names|extras)
        fk=references()
        eligible,ids,links,held=construct(s,p,fk,names)
        summary=diagnostic_report(s,p,ids,links,held,nc_loaded)
        save('construct-trace-private.txt',capture.getvalue())
finally:
    if cid:run(['docker','rm','-f','-v',cid],stdout=sp.DEVNULL)
print('STUDIO_TARGETED_DIAGNOSTIC',json.dumps(summary,sort_keys=True))
print('PRIVATE_REPORT_DIRECTORY',str(dest))
print('PRODUCTION_DATABASES_UNCHANGED true; GOOGLE_SYNC_DISABLED true; OAUTH_MATERIAL_NOT_EXPORTED true')

