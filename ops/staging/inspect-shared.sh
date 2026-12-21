#!/usr/bin/env bash
# Read-only on the active release. Never emit raw env, API bodies or journal lines.
set -Eeuo pipefail
trap 'echo "Inspection stopped at protected script line $LINENO" >&2' ERR
service=gravitas-workspace-staging
config=/etc/$service
worker=gravitas-staging-annotation-forum
expected=5db27cf80ee95c6776cac9fdf5e75749cc6f6b4e
source=/opt/$service/releases/$expected/source
test "$(id -u)" = 0
test "$(cat "$config/created-by")" = "$service"
test "$(systemctl show "$service" -p WorkingDirectory --value)" = "$source/backend"
test "$(git -C "$source" rev-parse HEAD)" = "$expected"
test "$(systemctl show "$service" -p User --value)" = gq-workspace-stage
test "$(sha256sum /usr/local/lib/gravitas-staging/check_target.py | cut -d' ' -f1)" = d33e468c38c99d3f31134a2580126716e3e0a0b0365df7fd3d1931745c4cce0c
exec 9<"/run/lock/$service.lock"
flock -sn 9
for unit in "$worker" graviquest-staging-forum gravitas-backend "$service"; do
  systemctl show "$unit.service" -p Id -p ActiveState -p LoadState -p NRestarts -p MemoryCurrent -p CPUUsageNSec || echo "$unit unavailable"
done
if test "$(systemctl show "$worker" -p WorkingDirectory --value)" = "$source/backend"; then echo worker_revision_match=true; else echo worker_revision_match=false; fi
journalctl -u "$worker" -n 1000 --no-pager -o cat | awk '/post:11([^0-9]|$)/{n++} /Traceback/{e++} END{print "recent_annotation11_refs=" n+0, "recent_tracebacks=" e+0}'
python3 - <<'INVENTORY'
"""Read-only inventory for the protected operator. Never return credentials or user data."""
import json
from pathlib import Path
import subprocess

STAGE = 'graviquest-forum-stage'
SHARED = '/var/lib/graviquest-staging/discourse'
NETWORK = 'graviquest-staging-forum'
TUTOR = 'graviquest_stage_openedx'


def read(*args):
    return subprocess.check_output(args, text=True, timeout=30).strip()


def overlap(a, b):
    a, b = Path(a).resolve(), Path(b).resolve()
    return a.is_relative_to(b) or b.is_relative_to(a)


def assess(containers):
    stage = [c for c in containers if c['Name'] == '/' + STAGE]
    result = {'forum_candidate': False, 'duplicate_tutor_candidates': [],
              'requires_review': ['DNS and TLS consumers', 'host units and sockets', 'external databases',
                                  'production traffic', 'file and mount owners', 'shared image references']}
    for row in containers:
        labels = row['Config']['Labels'] or {}
        if labels.get('com.docker.compose.project') == TUTOR:
            result['duplicate_tutor_candidates'].append(row['Name'])
    if len(stage) != 1:
        return result
    row, = stage
    labels = row['Config']['Labels'] or {}
    mounts = row['Mounts']
    others = [c for c in containers if c is not row]
    result['forum_candidate'] = bool(
        labels.get('graviquest.scope') == 'staging-forum'
        and 'DISCOURSE_HOSTNAME=forum-staging.graviquest.com' in row['Config']['Env']
        and set(row['NetworkSettings']['Networks']) == {NETWORK}
        and any(m['Source'] == SHARED and m['Destination'] == '/shared' for m in mounts)
        and all(m['Type'] == 'bind' and Path(m['Source']).resolve().is_relative_to(SHARED) for m in mounts)
        and all(NETWORK not in c['NetworkSettings']['Networks'] for c in others)
        and not any(overlap(m['Source'], SHARED) for c in others for m in c['Mounts'] if m.get('Source'))
    )
    return result


def main():
    ids = read('docker', 'ps', '-aq', '--no-trunc').split()
    if not ids:
        raise SystemExit('Container inventory unavailable')
    rows = json.loads(read('docker', 'inspect', *ids))
    if {r['Id'] for r in rows} != set(ids):
        raise SystemExit('Incomplete container inventory')
    report = assess(rows)
    if report['forum_candidate'] and Path('/var/lib/graviquest-staging/discourse-stage-volume.ext4').is_file():
        report['sample'] = json.loads(read('docker', 'stats', '--no-stream', '--format', '{{json .}}', STAGE))
        report['disk_allocated_bytes'] = int(read('du', '-B1', '--',
            '/var/lib/graviquest-staging/discourse-stage-volume.ext4').split()[0])
    print(json.dumps(report, sort_keys=True))


if __name__ == '__main__':
    main()

INVENTORY
python3 - <<'CONFIG'
from pathlib import Path
import json, subprocess, re
base=Path('/etc/gravitas-workspace-staging')
for name in ['shared-test-forum.env','annotation-stage.env','application.env']:
    file=base/name
    secure=file.is_file() and not file.is_symlink() and file.stat().st_uid==0 and file.stat().st_mode & 0o777==0o600
    print(name, 'root_private',secure)
    if secure and name=='shared-test-forum.env':
        data=dict(line.split('=',1) for line in file.read_text().splitlines() if '=' in line)
        print('missing_or_empty',sorted(k for k in ['GQ_SHARED_TEST_FORUM_KEY','GQ_SHARED_TEST_FORUM_WEBHOOK','GQ_SHARED_TEST_CATEGORIES','GQ_SHARED_TEST_FORUM_ENABLED'] if not data.get(k)))
        print('shared_enabled',data.get('GQ_SHARED_TEST_FORUM_ENABLED')=='1')
for unit in ['gravitas-workspace-staging','gravitas-staging-annotation-forum','gravitas-backend']:
    pid=subprocess.run(['systemctl','show',unit+'.service','-p','MainPID','--value'],text=True,capture_output=True).stdout.strip()
    if not pid.isdecimal() or int(pid)<=1: continue
    env=dict(x.split(b'=',1) for x in Path('/proc',pid,'environ').read_bytes().split(b'\0') if b'=' in x)
    result={k.decode():bool(v) for k,v in env.items() if re.fullmatch(rb'(?:GQ_STAGING_|GQ_|GRAVITAS_)?(?:READLY|OPENEDX|DISCOURSE|ANNOTATION_FORUM|SHARED_TEST_FORUM|OIDC)_[A-Z_]{1,48}',k)}
    for host in ['forum','forum-staging','readly','learn','studio']:
        result[host]=any(v.rstrip(b'/')==('https://'+host+'.graviquest.com').encode() for v in env.values())
    print(unit,json.dumps(result,sort_keys=True))
for url in ['https://forum.graviquest.com/site.json','https://learn.graviquest.com/auth/login/oidc/','https://studio.graviquest.com/','https://readly.graviquest.com/login','https://graviquest.com/.well-known/openid-configuration']:
    status=subprocess.run(['curl','-s','--max-time','12','-o','/dev/null','-w','%{http_code}',url],capture_output=True,text=True)
    print(url,status.returncode,status.stdout[:3])
CONFIG
runtime=$(sed -n 's|^ExecStart=\(/opt/gravitas-workspace-staging/releases/[0-9a-f]\{40\}/venv\)/bin/gunicorn --bind 127\.0\.0\.1:18000 .*|\1|p' "/etc/systemd/system/$service.service")
[[ "$runtime" =~ ^/opt/gravitas-workspace-staging/releases/[0-9a-f]{40}/venv$ ]]
systemd-run --quiet --wait --pipe --collect -p User=gq-workspace-stage \
  -p "EnvironmentFile=$config/application.env" -p "EnvironmentFile=$config/annotation-stage.env" \
  -p "WorkingDirectory=$source/backend" -p MemoryMax=512M -p CPUQuota=75% -p ProtectSystem=strict \
  "$runtime/bin/python" -B - <<'DIAGNOSTIC'
import os,sys,hashlib,json,re
os.environ['PGOPTIONS']='-c default_transaction_read_only=on -c statement_timeout=6000'
sys.path.insert(0,'.')
exec(open('/usr/local/lib/gravitas-staging/check_target.py').read())
from django.db import connection,transaction
from django.db.models.signals import post_save
from django.utils import timezone
from core.annotation_forum import enabled,content_target,public_reply_chain,comment_saved
from core.annotation_forum_worker import Forum,external_id,quote,is_email_verified,_marker,SyncError
from core.annotation_forum_models import AnnotationForumCategory,AnnotationForumEvent,AnnotationForumPost
from core.models import Comment
with transaction.atomic():
    with connection.cursor() as c:
        c.execute('SET TRANSACTION READ ONLY')
        c.execute('SHOW transaction_read_only')
        assert c.fetchone()[0]=='on'
    item=Comment.objects.select_related('author').get(pk=11,content_key='answer-that-looked-right-essay-1-annotations',parent=None,status='published')
    fingerprint=chr(0).join((item.author.first_name or item.author.get_username(),item.anchor.get('quote',''),item.body))
    assert hashlib.sha256(fingerprint.encode()).hexdigest()=='277f35348762b998ede1e6dd5317a207056b15e787c31016d6b77f41739dae32'
    topic,section=content_target(item.content_key)
    cat=AnnotationForumCategory.objects.filter(topic_id=topic.pk,section=section).values_list('discourse_id',flat=True).first() if topic else None
    event=AnnotationForumEvent.objects.filter(key='post:11').first()
    mapping=AnnotationForumPost.objects.filter(comment_id=11).values('discourse_topic_id','discourse_post_id','withdrawn').first()
    listeners=post_save._live_receivers(Comment)
    signal=any(comment_saved in g if isinstance(g,(tuple,list)) else g is comment_saved for g in listeners)
    print(json.dumps(dict(comment=11,matched=True,signal=signal,enabled=enabled(),chain=public_reply_chain(item),
        active=item.author.is_active,verified=is_email_verified(item.author),profile_active=getattr(getattr(item.author,'gravitas_community_profile',None),'status','active')=='active',
        topic=topic.pk if topic else None,section=section,category=cat,mapping=mapping,
        unfinished=AnnotationForumEvent.objects.filter(finished_at=None).count(),
        event=None if not event else dict(id=event.pk,attempts=event.attempts,started=event.publication_started_at,
        finished=event.finished_at,leased=bool(event.lease_until and event.lease_until>timezone.now()),
        error=event.error if re.fullmatch('[a-z0-9_]{0,80}',event.error or '') else 'redacted')),default=str))
    identity=quote(external_id(item.author),safe='')
    transaction.set_rollback(True)
api=Forum()
assert api.base.rstrip('/')=='https://forum-staging.graviquest.com'
def get(label,path):
    try:
        value=api.request('GET',path,missing=True,redirect=True)
        print(label,'found' if value else 'absent')
        return value or {}
    except SyncError as e:
        print(label,str(e) if re.fullmatch('forum_[a-z0-9_]+',str(e)) else 'request_failed')
        return {}
try:
    actor=get('native_identity','/u/by-external/'+identity+'.json').get('user') or {}
    native=get('native_topic','/t/external_id/gq-annotation-11.json')
    if type(native.get('id')) is int:
        record=get('native_status',f"/t/{native['id']}.json")
        print('category_match',record.get('category_id')==cat,'deleted',bool(record.get('deleted_at')))
    if cat:
        get('category',f'/c/{int(cat)}/show.json')
        queue=get('pending',f'/review.json?status=pending&category_id={int(cat)}')
        if 'reviewables' in queue:
            matches=[r for r in queue['reviewables'] if _marker(11) in ((r.get('payload') or {}).get('raw') or '')]
            print('pending_page_matches',len(matches),'author_matches',bool(actor.get('id')) and any(r.get('target_created_by_id')==actor['id'] for r in matches))
finally:
    api.close()
DIAGNOSTIC
