#!/usr/bin/env bash
# Called only by the existing owner-reviewed workspace-staging release workflow.
# The shared-host Production lock and exact-commit attestation are held by that
# workflow. All mutable paths below belong to staging; production is export-only.
set -Eeuo pipefail
umask 077
mode=${1:?phase}
run=${2:?run ID}
expected=${3:?active revision}
revision=${4:?candidate revision}
[[ "$run" =~ ^[1-9][0-9]{0,19}$ && "$expected" == 95c38e8b4b256749cd097570b8b54ab8a6927fbc && "$revision" == ad7d8f420940f5a75b589822a8765adb866a8d16 ]]
[[ "$mode" == prepare || "$mode" == finalize || "$mode" == failed ]]
test "$(id -u)" -eq 0
service=gravitas-workspace-staging
identity=gq-workspace-stage
config=/etc/$service
root=/opt/$service
previous=$root/releases/$expected/source
candidate=$root/releases/$revision/source
lib=/usr/local/lib/gravitas-staging
stage=graviquest-forum-stage
prod=graviquest
pg=$service-postgres
worker=gravitas-staging-annotation-forum.service
unit=/etc/systemd/system/$worker
store=/var/backups/gravitas-workspace-staging/forum-recovery/$run
native=/tmp/gq-forum-parity-$run
script_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
test "$(cat "$config/created-by")" = "$service"
test "$(systemctl show "$service" -p User --value)" = "$identity"
test "$(systemctl show "$service" -p FragmentPath --value)" = "/etc/systemd/system/$service.service"
test "$(docker inspect -f '{{index .Config.Labels "graviquest.scope"}}' "$stage")" = staging-forum
test "$(docker inspect -f '{{range $p,$bindings := .HostConfig.PortBindings}}{{range $bindings}}{{.HostIp}}:{{.HostPort}}{{end}}{{end}}' "$stage")" = 127.0.0.1:18882
test "$(docker inspect -f '{{range $p,$bindings := .HostConfig.PortBindings}}{{range $bindings}}{{.HostIp}}:{{.HostPort}}{{end}}{{end}}' "$prod")" = 127.0.0.1:18880
test "$(docker inspect -f '{{.Id}}' "$stage")" != "$(docker inspect -f '{{.Id}}' "$prod")"
test "$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/shared"}}{{.Source}}{{end}}{{end}}' "$stage")" = /var/lib/graviquest-staging/discourse
test "$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/shared"}}{{.Source}}{{end}}{{end}}' "$prod")" = /var/discourse/shared/graviquest
test "$(docker inspect -f '{{(index (index .NetworkSettings.Ports "5432/tcp") 0).HostIp}}:{{(index (index .NetworkSettings.Ports "5432/tcp") 0).HostPort}}' "$pg")" = 127.0.0.1:15432
for f in application.env annotation-stage.env forum-stage.env; do
  test -f "$config/$f" && test ! -L "$config/$f" && test "$(stat -c '%u:%a' "$config/$f")" = 0:600
done
exec 9>/run/lock/$service.lock
flock -n 9
exec 8>/run/lock/graviquest-staging-discourse.lock
flock -n 8

runtime() {
  sed -n 's|^ExecStart=\(/opt/gravitas-workspace-staging/releases/[0-9a-f]\{40\}/venv\)/bin/gunicorn --bind 127\.0\.0\.1:18000 .*|\1|p' "/etc/systemd/system/$service.service"
}
django() {
  local where=$1; shift
  local py
  py=$(runtime)
  [[ "$py" =~ ^/opt/gravitas-workspace-staging/releases/[0-9a-f]{40}/venv$ ]]
  test -x "$py/bin/python"
  systemd-run --quiet --wait --pipe --collect -p "User=$identity" -p "WorkingDirectory=$where/backend" \
      -p "EnvironmentFile=$config/application.env" -p "EnvironmentFile=$config/annotation-stage.env" \
      "$py/bin/python" -m django "$@"
}
https() {
  curl --noproxy '*' -fsS --max-time 20 --resolve "$1:443:127.0.0.1" "https://$1$2"
}
native_run() {
  local container=$1 phase=$2
  docker exec -i -u discourse -w /var/www/discourse \
    -e GQ_PARITY_MODE="$phase" -e GQ_PARITY_DIR="$native" "$container" \
    bundle exec rails runner - < "$script_dir/forum-parity.rb"
}
verify_native_secrets() {
  # Only digest values are held in a root-only temporary file; never printed.
  local digests
  digests=$(docker exec -u discourse -w /var/www/discourse "$stage" bundle exec rails runner \
    'require "digest"; abort unless Discourse.base_url=="https://forum-staging.graviquest.com"; h=WebHook.find_by!(payload_url:"https://staging.graviquest.com/api/forum/annotation-webhook/"); abort unless h.verify_certificate; puts [Digest::SHA256.hexdigest(SiteSetting.discourse_connect_secret),Digest::SHA256.hexdigest(h.secret)].join(":")')
  printf '%s' "$digests" | python3 - "$config/annotation-stage.env" 3<&0 <<'PY'
import os,sys,hashlib
from pathlib import Path
lines=Path(sys.argv[1]).read_text().splitlines()
v=dict(x.split("=",1) for x in lines if x and not x.startswith("#"))
assert v["GQ_STAGING_FORUM_URL"]=="https://forum-staging.graviquest.com"
assert v["GQ_STAGING_ANNOTATION_FORUM_ENABLED"]=="1"
a=v["GQ_STAGING_DISCOURSE_CONNECT_SECRET"]
b=v["GQ_STAGING_ANNOTATION_FORUM_WEBHOOK_SECRET"]
assert len(a)>=32 and len(b)>=32 and a!=b
assert v["GQ_STAGING_ANNOTATION_FORUM_API_KEY"]!=v["GQ_STAGING_DISCOURSE_LOGOUT_API_KEY"]
native=os.fdopen(3).read().strip().splitlines()[-1]
assert native==":".join(hashlib.sha256(x.encode()).hexdigest() for x in (a,b))
PY
}
if [[ "$mode" == prepare ]]; then
  test "$(systemctl show "$service" -p WorkingDirectory --value)" = "$previous/backend"
  test "$(git -C "$previous" rev-parse HEAD)" = "$expected"
  https staging.graviquest.com /api/health/ | python3 -c 'import json,sys;r=json.load(sys.stdin);assert r["status"]==r["database"]=="ok"'
  https forum-staging.graviquest.com /site.json >/dev/null
  https forum.graviquest.com /site.json >/dev/null
  verify_native_secrets
  test -d "$previous/backend" && test ! -L "$root/releases/$revision"
  # Fetch exact reviewed commit. Never execute arbitrary candidate operations
  # as root: the only installed candidate files are two reviewed renderers.
  test "$(git ls-remote --exit-code https://github.com/hsdarestani/gravitas.git refs/heads/fix/staging-forum-navigation-parity)" = "$(printf '%s\trefs/heads/fix/staging-forum-navigation-parity' "$revision")"
  install -d -m 0755 "$candidate"
  test ! -L "$candidate"
  if ! test -d "$candidate/.git"; then git -C "$candidate" init -q; fi
  git -C "$candidate" fetch --quiet --no-tags --depth=1 https://github.com/hsdarestani/gravitas.git "$revision"
  git -C "$candidate" checkout --quiet --detach FETCH_HEAD
  test "$(git -C "$candidate" rev-parse HEAD)" = "$revision"
  test -z "$(git -C "$candidate" status --porcelain --untracked-files=all)"
  if git -C "$candidate" ls-tree -r HEAD | awk '$1 == 120000 || $1 == 160000 {invalid=1} END{exit !invalid}'; then exit 1; fi
  cmp "$previous/backend/requirements.txt" "$candidate/backend/requirements.txt"
  chmod -R a+rX "$candidate"
  # Confirm exactly the expected protected-path changes, no broader trust enrollment.
  python3 - "$previous" "$candidate" "$config/integration-protected-tree.json" <<'PY'
import json,sys,subprocess
from pathlib import Path
old,new,manifest=sys.argv[1:]
p=Path(manifest); assert not p.is_symlink() and p.stat().st_uid==0 and (p.stat().st_mode&0o777)==0o600
objects=json.loads(p.read_text())
assert set(objects)=={".github","ops","backend/requirements.txt","backend/gravitas_backend/workspace_staging_settings.py","scripts/test-prelaunch-public-browser.cjs"}
def tree(path,key):return subprocess.check_output(["git","-C",path,"rev-parse","HEAD:"+key],text=True).strip()
assert all(tree(old,k)==v for k,v in objects.items())
for k in objects:
    if k!="ops":assert tree(new,k)==objects[k]
def files(path):
    out=subprocess.check_output(["git","-C",path,"ls-tree","-r","HEAD","ops"],text=True)
    return {entry.split("\t")[1]:entry.split("\t")[0] for entry in out.splitlines()}
a,b=files(old),files(new)
assert {k for k in a.keys()|b.keys() if a.get(k)!=b.get(k)}=={"ops/staging/public_pages.py","ops/staging/site_config.py","ops/staging/test_release.py"}
PY
  # Existing stage data and uploads are backed up before native or root changes.
  install -d -m 0700 "$store"
  test ! -e "$store/ready" && test ! -L "$store"
  # Leave a conservative shared-host free-space reserve. The logical dumps
  # plus upload snapshot must fit on the backup filesystem.
  a=$(docker exec -u postgres "$pg" psql -U postgres -At -d gravitas_workspace_staging -c "select pg_database_size(current_database())")
  b=$(docker exec -u postgres "$stage" psql -U postgres -At -d discourse -c "select pg_database_size(current_database())")
  uploads=0
  if test -d /var/lib/graviquest-staging/discourse/uploads; then uploads=$(du -sb /var/lib/graviquest-staging/discourse/uploads | cut -f1); fi
  python3 - "$store" "$a" "$b" "$uploads" <<'PYSPACE'
import shutil,sys
required=sum(map(int,sys.argv[2:]))*2+4*1024**3
assert shutil.disk_usage(sys.argv[1]).free>required, "insufficient shared-host backup headroom"
PYSPACE
  docker exec -u postgres "$pg" pg_dump -U postgres -Fc gravitas_workspace_staging > "$store/website.dump"
  docker exec -i -u postgres "$pg" pg_restore --list < "$store/website.dump" > "$store/website.contents"
  docker exec -u postgres "$stage" pg_dump -U postgres -Fc discourse > "$store/forum.dump"
  docker exec -i -u postgres "$stage" pg_restore --list < "$store/forum.dump" > "$store/forum.contents"
  test -s "$store/website.dump" && test -s "$store/forum.dump"
  if test -d /var/lib/graviquest-staging/discourse/uploads; then
    tar -C /var/lib/graviquest-staging/discourse -czf "$store/uploads.tar.gz" uploads
    tar -tzf "$store/uploads.tar.gz" >/dev/null
  fi
  cp -p "$lib/public_pages.py" "$lib/site_config.py" "$config/integration-protected-tree.json" "$store/"
  if test -f "$unit"; then cp -p "$unit" "$store/worker.service"; fi
  systemctl is-active --quiet "$worker" && touch "$store/worker-was-active" || true
  # Export Production's public content and theme via native Rails in a
  # read-only transaction. Only temporary files inside the container.
  docker exec -u discourse "$prod" mkdir -m 0700 "$native"
  trap 'docker exec -u discourse "$prod" rm -rf -- "$native" >/dev/null 2>&1 || true' EXIT
  native_run "$prod" export
  mkdir "$store/parity"
  docker cp "$prod:$native/." "$store/parity/"
  test -f "$store/parity/manifest.json" && test -f "$store/parity/theme/about.json"
  # Disallow nonregular theme artifacts (no symlinks, environment files, private keys).
  test -z "$(find -P "$store/parity" ! -type f ! -type d -print -quit)"
  python3 - "$store/parity" <<'PY'
from pathlib import Path
import json,re,sys
p=Path(sys.argv[1]); d=json.loads((p/"manifest.json").read_text())
assert set(d)=={"categories","topics","settings","group_settings","navigation","schemes","theme_topics","branding"}
assert d["categories"] and d["topics"]
for f in p.rglob("*"):
    if f.is_file():
        assert not f.name.startswith(".env") and f.suffix not in {".pem",".key",".p12",".sql",".dump"}
        if f.suffix in {".json",".yml",".yaml",".js",".gjs",".html",".scss",".css"}:
            t=f.read_text(errors="strict")
            assert not re.search(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|(?:api_key|client_secret|password_hash|webhook_secret)\s*[:=]\s*['\"][A-Za-z0-9_+/=-]{24,}",t,re.I), "unexpected secret-like data in export"
PY
  # Only fetch publicly served brand image URLs from the two fixed
  # Production origins. No credentials, query strings, redirects or S3 keys.
  mkdir -p "$store/parity/brand"
  python3 - "$store/parity" <<'PYBRAND'
import json,mimetypes,subprocess,sys
from pathlib import Path
from urllib.parse import urljoin,urlsplit
root=Path(sys.argv[1])
data=json.loads((root/"manifest.json").read_text())
allowed={"logo","logo_dark","large_icon","favicon","mobile_logo","mobile_logo_dark","logo_small","logo_small_dark"}
for key,url in data["branding"].items():
    assert key in allowed
    u=urlsplit(urljoin("https://forum.graviquest.com",url))
    assert u.scheme=="https" and u.hostname in {"forum.graviquest.com","graviquest.com"} and not u.query and not u.fragment and not u.username and not u.password and u.port is None
    ext=Path(u.path).suffix.lower()
    if ext not in {".png",".jpg",".jpeg",".svg",".ico",".webp"}:continue
    dest=root/"brand"/(key+ext)
    r=subprocess.run(["curl","--noproxy","*","--silent","--show-error","--fail","--max-time","20","--max-filesize","5242880","--resolve",f"{u.hostname}:443:127.0.0.1","--output",str(dest),"--write-out","%{http_code} %{content_type}",u.geturl()],capture_output=True,text=True,check=True)
    assert r.stdout.startswith("200 image/") and 0<dest.stat().st_size<=5242880
PYBRAND
  docker exec -u discourse "$prod" rm -rf -- "$native"
  trap - EXIT
  # The source guard in release.sh remains unchanged. Test the effective
  # environment of the candidate before replacing any installed helper.
  django "$candidate" shell --command 'from django.conf import settings; from core.annotation_forum import enabled; from django.db import connection; assert settings.PUBLIC_BASE_URL=="https://staging.graviquest.com" and settings.GRAVITAS_FORUM_URL=="https://forum-staging.graviquest.com" and enabled() and connection.settings_dict["NAME"]=="gravitas_workspace_staging"; print("Isolated application and worker configuration verified")'
  # Preserve the currently installed non-forum semantics. The reviewed
  # control renderer contains the homepage verification entry point missing
  # from application source; the control site helper also has legacy preview
  # routing. Select the corresponding exact reviewed variant, never replace
  # an unexpected root-installed helper or alter the release guard.
  for f in public_pages.py site_config.py; do
    test -f "$lib/$f" && test ! -L "$lib/$f"
  done
  public_hash=$(sha256sum "$lib/public_pages.py" | cut -d' ' -f1)
  site_hash=$(sha256sum "$lib/site_config.py" | cut -d' ' -f1)
  case "$public_hash" in
    e8e14db31e576c1756f28a5ab3dbc28409fa88241dd3d52db6cb4d0ea291b250|18cbb3e095dd56f4956dd592be3215a528de4e6e5e0b77e205438d240ce08c46) ;;
    *) echo "Unexpected installed public-page helper; no root changes made"; exit 1 ;;
  esac
  case "$site_hash" in
    db7b421910f0fdac9733000f4c7d1af386ed97d39271f9836f68daed1c9f7ff8) site_source="$candidate/ops/staging/site_config.py" ;;
    793e4312d884c938d555cf9e02da8275774a8e6b95c8c464738b6fa8b7b46072) site_source="$script_dir/forum-recovery-control-site_config.py" ;;
    *) echo "Unexpected installed site-config helper; no root changes made"; exit 1 ;;
  esac
  printf '%s  %s\n' c01d6d0b7c99d533ec53821a848aef089c22882f84d606933bca610242f92a2d "$script_dir/forum-recovery-control-public_pages.py" | sha256sum -c
  printf '%s  %s\n' 131ad052aec109c136cf559ce1b0e0c707c61643903d65ca7fd6080819b21c75 "$script_dir/forum-recovery-control-site_config.py" | sha256sum -c
  touch "$store/ready"
  systemctl stop "$worker"
  install -m 0644 -o root -g root "$script_dir/forum-recovery-control-public_pages.py" "$lib/public_pages.py"
  install -m 0644 -o root -g root "$site_source" "$lib/site_config.py"
  echo "Verified isolated forum backup and readonly parity export. Prepared exact reviewed application helpers."
  exit
fi

if [[ "$mode" == failed ]]; then
  # If the existing release operator rolled back, restore its prior helper
  # bytes and worker. If the deployment succeeded, preserve its working app
  # and checkpoint; restoring the database could destroy new member writes.
  if test -f "$store/ready" && test "$(systemctl show "$service" -p WorkingDirectory --value)" = "$previous/backend"; then
    install -m 0644 "$store/public_pages.py" "$lib/public_pages.py"
    install -m 0644 "$store/site_config.py" "$lib/site_config.py"
    if test -f "$store/worker.service"; then install -m 0644 "$store/worker.service" "$unit"; systemctl daemon-reload; fi
    if test -f "$store/worker-was-active"; then systemctl start "$worker"; fi
  fi
  if test -f "$store/ready" && test "$(systemctl show "$service" -p WorkingDirectory --value)" = "$candidate/backend" && test -x "$lib/annotation-forum-runner"; then
    systemctl daemon-reload
    systemctl start "$worker"
  fi
  echo "Recovery halted. Stage-only verified backups retained; do not restore over later writes."
  exit
fi

test -f "$store/ready"
test "$(systemctl show "$service" -p WorkingDirectory --value)" = "$candidate/backend"
test "$(git -C "$candidate" rev-parse HEAD)" = "$revision"
https staging.graviquest.com /api/forum/config/ | python3 -c 'import json,sys;r=json.load(sys.stdin);assert r["ok"] and r["url"]=="https://forum-staging.graviquest.com"'
verify_native_secrets
# Stable, root-owned launcher follows the running staging website revision on
# every service restart. It never trusts a candidate-supplied path or env
# override, and the worker independently asserts the exact paired origin.
cat > "$store/annotation-forum-runner" <<'RUNNER'
#!/usr/bin/env bash
set -euo pipefail
service=gravitas-workspace-staging.service
path=$(systemctl show "$service" -p WorkingDirectory --value)
[[ "$path" =~ ^/opt/gravitas-workspace-staging/releases/[0-9a-f]{40}/source/backend$ ]]
runtime=$(sed -n 's|^ExecStart=\(/opt/gravitas-workspace-staging/releases/[0-9a-f]\{40\}/venv\)/bin/gunicorn --bind 127\.0\.0\.1:18000 .*|\1|p' /etc/systemd/system/gravitas-workspace-staging.service)
[[ "$runtime" =~ ^/opt/gravitas-workspace-staging/releases/[0-9a-f]{40}/venv$ ]]
test -d "$path" && test -x "$runtime/bin/python"
cd "$path"
exec "$runtime/bin/python" -m django process_annotation_forum --watch --expected-origin=https://staging.graviquest.com
RUNNER
bash -n "$store/annotation-forum-runner"
install -m 0755 -o root -g root "$store/annotation-forum-runner" "$lib/annotation-forum-runner"
cat > "$store/new-worker.service" <<UNIT
[Unit]
Description=GraviQuest isolated staging annotation synchronization
After=$service.service network-online.target
PartOf=$service.service

[Service]
User=$identity
Group=$identity
EnvironmentFile=$config/application.env
EnvironmentFile=$config/annotation-stage.env
ExecStart=$lib/annotation-forum-runner
Restart=on-failure
RestartSec=5
CPUQuota=30%
MemoryMax=300M
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true

[Install]
WantedBy=multi-user.target
UNIT
install -m 0644 -o root -g root "$store/new-worker.service" "$unit"
systemctl daemon-reload
systemctl enable "$worker"
# Retain signed webhook delivery throughout parity; the durable website
# outbox stores events while the single worker is temporarily stopped.
resume_hook() {
  docker exec -u discourse -w /var/www/discourse "$stage" bundle exec rails runner \
    'abort unless Discourse.base_url=="https://forum-staging.graviquest.com"; h=WebHook.find_by!(payload_url:"https://staging.graviquest.com/api/forum/annotation-webhook/"); abort unless h.verify_certificate; liked=WebHookEventType.find_by!(name:"post_liked"); h.web_hook_event_types << liked unless h.web_hook_event_types.exists?(id:liked.id); h.update!(active:true)'
}
cleanup() {
  local rc=$?
  docker exec -u root "$stage" rm -rf -- "$native" >/dev/null 2>&1 || true
  resume_hook >/dev/null || true
  systemctl start "$worker" || echo "Stage worker restart failed; inspect unit journal" >&2
  exit "$rc"
}
trap cleanup EXIT
plugin=/var/www/discourse/plugins/graviquest-annotation-webhooks/plugin.rb
expected_plugin=$(sha256sum "$candidate/ops/discourse/annotation-webhooks-plugin.rb" | cut -d' ' -f1)
current_plugin=$(docker exec "$stage" sha256sum "$plugin" 2>/dev/null | cut -d' ' -f1 || true)
if [[ "$expected_plugin" != "$current_plugin" ]]; then
  if test -n "$current_plugin"; then docker cp "$stage:$plugin" "$store/annotation-webhooks-plugin.rb"; fi
  docker exec -u root "$stage" mkdir -p "$(dirname "$plugin")"
  docker cp "$candidate/ops/discourse/annotation-webhooks-plugin.rb" "$stage:$plugin"
  docker exec "$stage" ruby -c "$plugin"
  docker restart "$stage" >/dev/null
  for attempt in {1..30}; do if https forum-staging.graviquest.com /site.json >/dev/null 2>&1; then break; fi; sleep 4; done
  https forum-staging.graviquest.com /site.json >/dev/null
fi
# Export stage mapping IDs to prevent colliding with existing genuine roots.
django "$candidate" shell --command 'import json;from core.forum_models import ForumDiscussion;from core.annotation_forum_models import AnnotationForumPost; print("GQ_STAGE_LINKS="+json.dumps(list(ForumDiscussion.objects.values("content_key","discourse_topic_id"))+[dict(discourse_topic_id=i,annotation_root=True) for i in AnnotationForumPost.objects.filter(root=True).values_list("discourse_topic_id",flat=True)]))' | sed -n 's/^GQ_STAGE_LINKS=//p' > "$store/parity/stage-links.json"
python3 -m json.tool "$store/parity/stage-links.json" >/dev/null
# Native branding fallback is tracked, never private Prod storage.
mkdir -p "$store/parity/brand"
logo=$(find "$candidate" -type f -name Logotype_White.svg -print -quit)
if test -n "$logo"; then cp "$logo" "$store/parity/brand/Logotype_White.svg"; fi
docker exec -u root "$stage" mkdir -m 0700 "$native"
docker cp "$store/parity/." "$stage:$native/"
docker exec -u root "$stage" chown -R discourse:discourse "$native"
native_run "$stage" import
docker cp "$stage:$native/links.json" "$store/links.json"
python3 -m json.tool "$store/links.json" >/dev/null
# Persist environment-local website associations with existing models only.
# No production numeric IDs are used in website mappings.
links=$(python3 -c 'import json,sys; print(repr(json.dumps(json.load(open(sys.argv[1]))["links"])))' "$store/links.json")
code=$(cat <<'PY'
import json
from django.db import transaction
from django.conf import settings
from core.models import ContentItem
from core.forum_models import ForumDiscussion
from core.annotation_forum import enabled
assert settings.PUBLIC_BASE_URL=="https://staging.graviquest.com" and enabled()
with transaction.atomic():
    keys={r["content_key"] for r in rows}
    assert len(keys)==len(rows)
    assert len({r["discourse_topic_id"] for r in rows})==len(rows)
    for old in ForumDiscussion.objects.select_for_update().filter(content_key__in=keys):
        # Temporary values exist only inside this transaction and avoid stale
        # numeric-ID cycles. Existing rows and related records remain intact.
        temporary=2**62+old.pk
        assert not ForumDiscussion.objects.filter(discourse_topic_id=temporary).exists()
        old.discourse_topic_id=temporary
        old.save(update_fields=["discourse_topic_id"])
    for row in rows:
        key=row["content_key"]
        current=ForumDiscussion.objects.filter(content_key=key).first()
        target=ContentItem.objects.filter(slug=key).first()
        assert not ForumDiscussion.objects.filter(discourse_topic_id=row["discourse_topic_id"]).exclude(content_key=key).exists()
        values=dict(discourse_topic_id=row["discourse_topic_id"],discourse_category_id=row["discourse_category_id"],content_version=row["content_version"],is_public=True)
        if target:values["content"]=target
        ForumDiscussion.objects.update_or_create(content_key=key,defaults=values)
print("Local website forum mappings reconciled:",len(rows))
PY
)
django "$candidate" shell --command "import json; rows=json.loads($links)
$code"
resume_hook
trap - EXIT
docker exec -u root "$stage" rm -rf -- "$native"

# Register only the exact, owner-reviewed changed ops object. All other
# trust-boundary objects were verified in prepare; no key/role/guard changes.
python3 - "$config/integration-protected-tree.json" "$candidate" <<'PY'
import json,os,subprocess,sys,tempfile
from pathlib import Path
p=Path(sys.argv[1]); root=sys.argv[2]; values=json.loads(p.read_text())
for k,v in values.items():
    new=subprocess.check_output(["git","-C",root,"rev-parse","HEAD:"+k],text=True).strip()
    if k=="ops":values[k]=new
    else:assert new==v
fd,name=tempfile.mkstemp(dir=p.parent,prefix=".forum-protected-tree.")
with os.fdopen(fd,"w") as f:json.dump(values,f); f.flush();os.fsync(f.fileno())
os.chmod(name,0o600);os.replace(name,p)
PY
# Record event 117 independently, with booleans only (no email/name). Native
# marker retry semantics are preserved; never verify an email administratively.
diagnose=$(cat <<'PY'
from core.annotation_forum_models import AnnotationForumEvent
from core.models import Comment
from core.annotation_forum_worker import is_email_verified
e=AnnotationForumEvent.objects.filter(pk=117).first()
if e:
    c=Comment.objects.filter(pk=e.payload.get("id")).first() if e.kind=="post" else None
    u=c.author if c else None
    profile=getattr(u,"gravitas_community_profile",None) if u else None
    print("event117",e.kind,e.error,"attempts",e.attempts,"comment",c.pk if c else None,
          "author_active",bool(u and u.is_active),"email_verified",bool(u and is_email_verified(u)),
          "profile_active",bool(u and (profile is None or profile.status=="active")))
else: print("event117 absent")
PY
)
django "$candidate" shell --command "$diagnose"
# Native durable command queues all published eligible annotations, coalesces
# existing events, and retains publication_started_at markers for idempotence.
cursor=0
while :; do
  output=$(django "$candidate" process_annotation_forum --backfill --expected-origin=https://staging.graviquest.com --limit 100 --after "$cursor")
  echo "$output"
  if [[ "$output" == *"Exhausted: True."* ]]; then break; fi
  next=$(sed -n 's/.*Next cursor: \([0-9]*\)\. Exhausted: False\..*/\1/p' <<<"$output")
  [[ "$next" =~ ^[0-9]+$ && "$next" -gt "$cursor" ]]
  cursor=$next
done
systemctl restart "$worker"
systemctl is-active --quiet "$worker"
# Poll actual target mappings (not a synthetic fixture) without leaking
# comment content, sessions or user identifiers.
verification=$(cat <<'PY'
from core.annotation_forum_models import AnnotationForumPost,AnnotationForumEvent
from core.models import Comment
for cid in (10,12):
    c=Comment.objects.filter(pk=cid).first()
    m=AnnotationForumPost.objects.filter(comment_id=cid,withdrawn=False).first()
    e=AnnotationForumEvent.objects.filter(key=f"post:{cid}").first()
    print("annotation",cid,"status",c.status if c else "absent","event",e.error if e else "absent",
          "forum_url",f"https://forum-staging.graviquest.com/t/{m.discourse_topic_id}/{m.post_number}" if m else "pending")
PY
)
for attempt in {1..18}; do
  output=$(django "$candidate" shell --command "$verification")
  if [[ "$output" != *"forum_url pending"* ]]; then break; fi
  sleep 5
done
echo "$output"
https forum-staging.graviquest.com /site.json >/dev/null
https forum.graviquest.com /site.json >/dev/null
echo "Stage native parity and exact active worker configured. Real two-account acceptance still required."
[[ "$output" != *"forum_url pending"* ]]
