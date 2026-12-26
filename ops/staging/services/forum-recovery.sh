#!/usr/bin/env bash
# Called only by the existing owner-reviewed workspace-staging release workflow.
# The shared-host Production lock and exact-commit attestation are held by that
# workflow. All mutable paths below belong to staging; production is export-only.
set -Eeuo pipefail
umask 077
mode=${1:?phase}
checkpoint=arguments
trap 'rc=$?; printf "forum recovery phase=%s checkpoint=%s line=%s exit=%s\n" "$mode" "$checkpoint" "$LINENO" "$rc" >&2; exit "$rc"' ERR
run=${2:?run ID}
expected=${3:?active revision}
revision=${4:?candidate revision}
repair=${5:-}
[[ "$run" =~ ^[1-9][0-9]{0,19}$ ]]
if [[ "$repair" == repair || "$repair" == confirmation || "$repair" == resume ]]; then
  [[ "$expected" == cd0f4286f2ec48950a47ed6f9c4972fb47c6bdbd && "$revision" == "$expected" ]]
else
  [[ "$expected" == 0e92d9051ec49742eb8b0ed740cb8ad32637bb50 && "$revision" == cd0f4286f2ec48950a47ed6f9c4972fb47c6bdbd ]]
fi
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
forum_unit=graviquest-staging-forum.service
unit=/etc/systemd/system/$worker
store=/var/backups/gravitas-workspace-staging/forum-recovery/$run
native=/tmp/gq-forum-parity-$run
script_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)
# Every shared precondition is labeled. Logs contain only metadata, never
# environment values, native secrets, raw member content or command tracing.
require() {
  local label=$1; shift
  if ! "$@"; then printf 'forum guard failed: %s\n' "$label" >&2; exit 1; fi
}
checkpoint=stage_identity
require stage_marker test "$(cat "$config/created-by")" = "$service"
require stage_user test "$(systemctl show "$service" -p User --value)" = "$identity"
require stage_unit test "$(systemctl show "$service" -p FragmentPath --value)" = "/etc/systemd/system/$service.service"
exec 9>/run/lock/$service.lock
require stage_release_lock flock -n 9
exec 8>/run/lock/graviquest-staging-discourse.lock
require stage_forum_lock flock -n 8

active_source() { systemctl show "$service" -p WorkingDirectory --value; }
runtime_inventory() {
  local active u
  systemctl show "$service" -p Id -p LoadState -p ActiveState -p SubState -p NRestarts
  for u in "$worker" "$forum_unit"; do
    systemctl show "$u" -p Id -p LoadState -p ActiveState -p SubState -p NRestarts ||
      printf 'optional unit %s not found; current status unavailable\n' "$u"
  done
  active=$(active_source)
  case "$active" in
      "$previous/backend"|"$candidate/backend")
          printf 'active_stage_revision=%s\n' "$(git -C "${active%/backend}" rev-parse HEAD)" ;;
      *) echo 'Unexpected staging service working directory' >&2; return 1 ;;
  esac
}
secure_root_file() {
  test -f "$1" && test ! -L "$1" && test "$(stat -c '%u:%a:%h' "$1")" = 0:600:1
}
# The active operator is installed independently of the application checkout.
# Run 50613774625 checked the isolated homepage verifier (a783e2...) and
# installed the canonical preview router (793e43...). Both predate #709.
review_forum_helpers() {
  local f public_hash site_hash site_pin
  for f in public_pages.py site_config.py; do
    [[ -f "$lib/$f" && ! -L "$lib/$f" && "$(stat -c '%u:%a:%h' "$lib/$f")" == "$EUID:644:1" ]] ||
      { echo "Unexpected staging helper metadata: $f" >&2; return 1; }
  done
  public_hash=$(sha256sum "$lib/public_pages.py" | cut -d' ' -f1)
  site_hash=$(sha256sum "$lib/site_config.py" | cut -d' ' -f1)
  printf 'Staging operator public_pages.py=%s site_config.py=%s\n' "$public_hash" "$site_hash"
  # Exact preview router installed by run 51918529129, including #790.
  [[ "$site_hash" == d582e04d80893dd47b78289b6d6a3a77c6447f70a077a3b782552bad0f3c384c ]] ||
    { echo "Unexpected installed site-config helper" >&2; return 1; }
  site_source="$script_dir/forum-recovery-control-site_config.py"
  site_pin=a32fe75bd9e7dcd69da28f93d3da8bdeda8880eafd23e9807987c37d5f80e69a
  case "$public_hash" in
    a783e2bb14ae204eac754ac70a903cf6e0eae2a8c7cc8ae157b0ea39081d038f) ;;
    e8e14db31e576c1756f28a5ab3dbc28409fa88241dd3d52db6cb4d0ea291b250|18cbb3e095dd56f4956dd592be3215a528de4e6e5e0b77e205438d240ce08c46) ;;
    *) echo "Unexpected installed public-page helper" >&2; return 1 ;;
  esac
  printf '%s  %s\n' c5f46fb4b57d5cc49ee2d2d928d9538f104604dc747aef1e780504f5ad7d33ac "$script_dir/forum-recovery-control-public_pages.py" | sha256sum -c -
  printf '%s  %s\n' "$site_pin" "$site_source" | sha256sum -c -
}

# Exercise the exact renderer pair against the live vhost without installing
# anything. No application modules or credentials are loaded by this check.
preview_forum_routes() {
  local preview="$store/route-check"
  mkdir -m 0700 "$preview"
  install -m 0600 "$script_dir/forum-recovery-control-public_pages.py" "$preview/public_pages.py"
  install -m 0600 "$site_source" "$preview/site_config.py"
  python3 -I -B - "$preview" "$1" "$previous" "$candidate" <<'PYROUTES'
from pathlib import Path
import sys
preview, vhost, previous, candidate = sys.argv[1:]
sys.path.insert(0,preview)
import site_config
routes = site_config.render(Path(vhost).read_text(), previous, candidate)
for path in ('forum', 'forum.html', 'forum-thread', 'forum-thread.html'):
    expected = f'location = /{path} {{ return 302 https://forum-staging.graviquest.com/; }}'
    if path == 'forum.html':
        expected = 'location = /forum.html { return 410; }'
    if routes.count(expected) != 1:
        raise SystemExit('Missing or duplicated staging forum route')
for route in ('location = /topic {', 'location = /topic.html { return 308 /topic$is_args$args; }',
              'rewrite ^/topic-([a-z0-9][a-z0-9-]*)$ /api/content/topic-page/$1/ break;'):
    if routes.count(route) != 1:
        raise SystemExit('Missing or duplicated published Topic route')
print('Reviewed staging renderer pair produced isolated forum routes.')
PYROUTES
}

checkpoint=runtime_inventory
runtime_inventory

# Failure recovery needs only the validated staging identity, locks, active
# revision and its own root checkpoint. It must not depend on the failing
# forum/SSO/environment precondition, nor restore a DB over live member data.
if [[ "$mode" == failed ]]; then
  checkpoint=failure_recovery
  if ! test -f "$store/ready"; then
    echo 'No mutation checkpoint for this run; no root helpers or worker restored.'
    exit 0
  fi
  require checkpoint_root test "$(stat -c '%u:%a' "$store")" = 0:700
  require checkpoint_not_symlink test ! -L "$store"
  require checkpoint_marker secure_root_file "$store/ready"
  (cd "$store"; sha256sum --quiet -c backups.sha256; sha256sum --quiet -c helpers.sha256)
  if [[ "$(active_source)" == "$previous/backend" ]]; then
    require previous_revision test "$(git -C "$previous" rev-parse HEAD)" = "$expected"
    install -m 0644 "$store/public_pages.py" "$lib/public_pages.py"
    install -m 0644 "$store/site_config.py" "$lib/site_config.py"
    if test -f "$store/worker.service"; then install -m 0644 "$store/worker.service" "$unit"; systemctl daemon-reload; fi
    if test -f "$store/worker-was-active"; then systemctl start "$worker"; fi
  elif [[ "$(active_source)" == "$candidate/backend" ]]; then
    require candidate_revision test "$(git -C "$candidate" rev-parse HEAD)" = "$revision"
    if test -x "$lib/annotation-forum-runner"; then
      systemctl daemon-reload
      systemctl start "$worker"
    fi
  else
    echo 'Unknown live revision; do not restore helpers or worker.' >&2; exit 1
  fi
  echo 'Recovery halted; stage-only verified backups retained.'
  exit 0
fi

checkpoint=native_container_isolation
require forum_label test "$(docker inspect -f '{{index .Config.Labels "graviquest.scope"}}' "$stage")" = staging-forum
require stage_forum_binding test "$(docker inspect -f '{{range $p,$bindings := .HostConfig.PortBindings}}{{range $bindings}}{{.HostIp}}:{{.HostPort}}{{end}}{{end}}' "$stage")" = 127.0.0.1:18882
require prod_forum_binding test "$(docker inspect -f '{{range $p,$bindings := .HostConfig.PortBindings}}{{range $bindings}}{{.HostIp}}:{{.HostPort}}{{end}}{{end}}' "$prod")" = 127.0.0.1:18880
require distinct_forum_containers test "$(docker inspect -f '{{.Id}}' "$stage")" != "$(docker inspect -f '{{.Id}}' "$prod")"
require stage_shared_mount test "$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/shared"}}{{.Source}}{{end}}{{end}}' "$stage")" = /var/lib/graviquest-staging/discourse
require prod_shared_mount test "$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/shared"}}{{.Source}}{{end}}{{end}}' "$prod")" = /var/discourse/shared/graviquest
require stage_database_binding test "$(docker inspect -f '{{(index (index .NetworkSettings.Ports "5432/tcp") 0).HostIp}}:{{(index (index .NetworkSettings.Ports "5432/tcp") 0).HostPort}}' "$pg")" = 127.0.0.1:15432
require distinct_networks python3 -c 'import json,subprocess,sys; a,b=json.loads(subprocess.check_output(["docker","inspect",*sys.argv[1:]],text=True)); x=set(a["NetworkSettings"]["Networks"]); y=set(b["NetworkSettings"]["Networks"]); assert x=={"graviquest-staging-forum"} and not x&y' "$stage" "$prod"
checkpoint=environment_permissions
# application.env belongs to the existing systemd staging operator, which
# can use a root-owned 0640 service-group file. Do NOT impose the separate
# annotation-secret 0600 contract on it or change its mode automatically.
# No writable/untrusted group, world access, symlink or hard link is allowed.
python3 - "$config" "$identity" "$mode" <<'PYENV'
import grp,os,pwd,stat,sys
from pathlib import Path
base=Path(sys.argv[1]); identity=sys.argv[2]
d=base.lstat()
if not stat.S_ISDIR(d.st_mode) or d.st_uid!=0 or stat.S_IMODE(d.st_mode)&0o022:
    raise SystemExit("Unsafe Staging config directory")
def verify(name, application=False, optional=False):
    p=base/name
    if not os.path.lexists(p):
        print(name,"absent",flush=True)
        if optional:return
        raise SystemExit("Required environment file absent: "+name)
    s=p.lstat(); mode=stat.S_IMODE(s.st_mode)
    print(name, f"uid={s.st_uid} gid={s.st_gid} mode={mode:04o}",flush=True)
    if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or s.st_uid!=0:
        raise SystemExit("Unsafe environment file ownership/type: "+name)
    if mode==0o600:return
    if application and mode==0o644 and sys.argv[3]=="prepare":
        print(name,"legacy public-read mode; must tighten after Staging backups",flush=True)
        return
    if application and mode==0o640:
        stage_gid=pwd.getpwnam(identity).pw_gid
        if s.st_gid in {0,stage_gid}:
            g=grp.getgrgid(s.st_gid)
            members=set(g.gr_mem)|{u.pw_name for u in pwd.getpwall() if u.pw_gid==s.st_gid}
            if members<={"root",identity}:return
    raise SystemExit("Unexpected environment file access: "+name)
verify("application.env",application=True)
verify("annotation-stage.env")
# The installed annotation-stage.env is authoritative. The bootstrap file
# is not a runtime dependency; if it exists it must still be private.
verify("forum-stage.env",optional=True)
PYENV
printf 'validated stage-only environment file permissions\n'

# The candidate is checked before release.sh creates the revision directory.
# A previous checkout may have left its parent root-only under umask 077.
# Validate each ancestor before accessing its children or changing its mode.
prepare_candidate_path() {
  local release="$root/releases/$revision" dir permissions
  [[ "$candidate" == "$release/source" && "$revision" =~ ^[0-9a-f]{40}$ ]]
  for dir in "$root" "$root/releases" "$release" "$candidate"; do
    [[ ! -L "$dir" ]] || { echo "Symlink in Staging candidate path" >&2; return 1; }
    if [[ ! -e "$dir" ]]; then
      [[ "$dir" == "$release" || "$dir" == "$candidate" ]] || return 1
      mkdir -m 0755 -- "$dir"
    fi
    [[ -d "$dir" && "$(stat -c %u "$dir")" == "$EUID" ]] || return 1
    permissions=$(stat -c %a "$dir")
    (( (8#$permissions & 0022) == 0 )) || return 1
    if [[ "$dir" == "$release" || "$dir" == "$candidate" ]]; then
      printf 'Staging candidate %s prior mode=%s\n' "$(basename "$dir")" "$permissions"
      # Only add directory traversal. Do not expose siblings, configuration,
      # credentials or private backup contents through a recursive chmod.
      chmod a+x -- "$dir"
    fi
  done
  [[ ! -L "$candidate/.git" && ! -L "$candidate/backend" ]]
}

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
verify_archives() {
  local dir=$1
  require website_dump secure_root_file "$dir/website.dump"
  require forum_dump secure_root_file "$dir/forum.dump"
  # Read every archive segment and decompress it without writing to a DB.
  docker exec -i -u postgres "$pg" pg_restore --exit-on-error --file=/dev/null < "$dir/website.dump"
  docker exec -i -u postgres "$stage" pg_restore --exit-on-error --file=/dev/null < "$dir/forum.dump"
  if test -e "$dir/uploads.tar.gz"; then
    require uploads_archive secure_root_file "$dir/uploads.tar.gz"
    gzip -t "$dir/uploads.tar.gz"
    tar -tzf "$dir/uploads.tar.gz" >/dev/null
  fi
  echo 'Both stage dump archives fully readable (no database writes).'
}
checkpoint=live_database_and_health
start_staging_forum() {
  local fragment="/etc/systemd/system/$forum_unit"
  require forum_fragment test "$(systemctl show "$forum_unit" -p FragmentPath --value)" = "$fragment"
  require forum_fragment_not_symlink test ! -L "$fragment"
  case "$(stat -c '%u:%a:%h' "$fragment")" in
    0:600:1|0:644:1) ;;
    *) echo 'Unexpected Staging forum unit ownership or mode.' >&2; return 1 ;;
  esac
  require forum_unit_type test "$(systemctl show "$forum_unit" -p Type --value)" = oneshot
  require forum_unit_retention test "$(systemctl show "$forum_unit" -p RemainAfterExit --value)" = yes
  require forum_exec_start grep -Fxq "ExecStart=/usr/bin/docker start $stage" "$fragment"
  require forum_exec_stop grep -Fxq "ExecStop=/usr/bin/docker stop --time 20 $stage" "$fragment"
  require forum_start_commands test "$(grep -c '^Exec' "$fragment")" = 2
  require forum_unit_local test -z "$(systemctl show "$forum_unit" -p DropInPaths --value)"
  systemctl enable --now "$forum_unit"
  systemctl is-active --quiet "$forum_unit"
  for attempt in {1..30}; do
    if https forum-staging.graviquest.com /site.json >/dev/null 2>&1; then
      docker exec -u postgres "$stage" pg_isready -t 10 -d discourse >/dev/null
      return
    fi
    sleep 4
  done
  return 1
}
if [[ "$mode" == prepare ]]; then
  checkpoint=previous_revision
  require prior_working_directory test "$(active_source)" = "$previous/backend"
  require prior_revision test "$(git -C "$previous" rev-parse HEAD)" = "$expected"
  checkpoint=isolated_forum_service
  start_staging_forum
  echo 'Isolated Staging forum systemd service is active.'
fi
checkpoint=live_database_and_health
require stage_db_identity test "$(docker exec -u postgres "$pg" psql -U postgres -At -d gravitas_workspace_staging -c 'select current_database()')" = gravitas_workspace_staging
require forum_db_identity test "$(docker exec -u postgres "$stage" psql -U postgres -At -d discourse -c 'select current_database()')" = discourse
https staging.graviquest.com /api/health/ | python3 -c 'import json,sys;r=json.load(sys.stdin);assert r["status"]==r["database"]=="ok";print("Staging application and database healthy")'
https forum-staging.graviquest.com /site.json | python3 -c 'import json,sys;r=json.load(sys.stdin);print("Staging forum healthy, public category count:",len(r["categories"]))'
checkpoint=previous_failed_run_checkpoint
prior=/var/backups/gravitas-workspace-staging/forum-recovery/51866184027
if [[ "$mode" == prepare ]]; then
  if test -e "$prior" || test -L "$prior"; then
    require prior_checkpoint_not_symlink test ! -L "$prior"
    require prior_checkpoint_root test "$(stat -c '%u:%a' "$prior")" = 0:700
    require prior_marker_not_symlink test ! -L "$prior/ready"
    require prior_upload_backup secure_root_file "$prior/uploads.tar.gz"
    for manifest in backups.sha256 helpers.sha256; do
      require prior_checksums secure_root_file "$prior/$manifest"
      (cd "$prior"; sha256sum --strict --quiet -c "$manifest")
    done
    if test -s "$prior/website.dump" && test -s "$prior/forum.dump"; then
      verify_archives "$prior"
      echo 'Prior failed run has readable Staging database backups.'
    else
      echo 'Missing prior database backup pair' >&2; exit 1
    fi
    # A ready marker means the previous run could have changed root helpers.
    # Do not silently layer another deployment over that unresolved state.
    require no_unresolved_previous_mutation test ! -e "$prior/ready"
  else
    echo 'Latest failed run checkpoint missing' >&2; exit 1
  fi
fi
if [[ "$mode" == prepare ]]; then
  https staging.graviquest.com /api/health/ | python3 -c 'import json,sys;r=json.load(sys.stdin);assert r["status"]==r["database"]=="ok"'
  https forum-staging.graviquest.com /site.json >/dev/null
  https forum.graviquest.com /site.json >/dev/null
  checkpoint=isolated_native_secrets
  verify_native_secrets
  echo "Stage SSO and webhook settings match native secrets."
  checkpoint=read_only_annotation_inventory
  inventory=$(cat <<'PYINVENTORY'
from django.conf import settings
from django.db import connection,transaction
db=settings.DATABASES["default"]
assert (db["NAME"],db["USER"],db["HOST"],str(db["PORT"]))==("gravitas_workspace_staging","gravitas_workspace_staging","127.0.0.1","15432")
assert settings.PUBLIC_BASE_URL=="https://staging.graviquest.com"
assert settings.GRAVITAS_FORUM_URL=="https://forum-staging.graviquest.com"
print("email_backend_supports_smtp",settings.EMAIL_BACKEND=="django.core.mail.backends.smtp.EmailBackend")
from core.models import Comment
from core.annotation_forum_models import AnnotationForumEvent,AnnotationForumPost
from core.annotation_forum_worker import is_email_verified
with transaction.atomic():
    with connection.cursor() as cur:
        cur.execute("SET TRANSACTION READ ONLY")
    for cid in (10,11,12):
        c=Comment.objects.filter(pk=cid).first()
        e=AnnotationForumEvent.objects.filter(key=f"post:{cid}").first()
        print("annotation",cid,"exists",bool(c),"published",bool(c and c.status=="published"),
              "author_verified",bool(c and c.author and is_email_verified(c.author)),
              "mapped",AnnotationForumPost.objects.filter(comment_id=cid).exists(),
              "event",e.pk if e else None,"attempts",e.attempts if e else None)
    e=AnnotationForumEvent.objects.filter(pk=117).first()
    print("event117_exists",bool(e),"author_unavailable",bool(e and e.error=="website_author_unavailable"))
PYINVENTORY
)
  django "$previous" shell --command "$inventory"
  checkpoint=fetch_exact_candidate
  test -d "$previous/backend" && test ! -L "$root/releases/$revision"
  # Fetch exact reviewed commit. Never execute arbitrary candidate operations
  # as root: the only installed candidate files are two reviewed renderers.
  test "$(git ls-remote --exit-code https://github.com/hsdarestani/gravitas.git refs/heads/fix/forum-on-social-staging-51868498725)" = "$(printf '%s\trefs/heads/fix/forum-on-social-staging-51868498725' "$revision")"
  checkpoint=candidate_directory_setup
  prepare_candidate_path
  checkpoint=candidate_checkout
  if ! test -d "$candidate/.git"; then git -C "$candidate" init -q; fi
  git -C "$candidate" fetch --quiet --no-tags --depth=1 https://github.com/hsdarestani/gravitas.git "$revision"
  git -C "$candidate" checkout --quiet --detach FETCH_HEAD
  test "$(git -C "$candidate" rev-parse HEAD)" = "$revision"
  test "$(git -C "$candidate" rev-parse 'HEAD^{tree}')" = 79e29139f3e9459118da615a887d15ed0a6a8e8c
  test -z "$(git -C "$candidate" status --porcelain --untracked-files=all)"
  if git -C "$candidate" ls-tree -r HEAD | awk '$1 == 120000 || $1 == 160000 {invalid=1} END{exit !invalid}'; then exit 1; fi
  cmp "$previous/backend/requirements.txt" "$candidate/backend/requirements.txt"
  require candidate_backend_directory test -d "$candidate/backend"
  require candidate_backend_not_symlink test ! -L "$candidate/backend"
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
  checkpoint=stage_backup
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
  verify_archives "$store"
  (cd "$store"; files=(website.dump forum.dump); if test -f uploads.tar.gz; then files+=(uploads.tar.gz); fi; sha256sum "${files[@]}" > backups.sha256; sha256sum -c backups.sha256)
  cp -p "$lib/public_pages.py" "$lib/site_config.py" "$config/integration-protected-tree.json" "$store/"
  if test -f "$unit"; then cp -p "$unit" "$store/worker.service"; fi
  systemctl is-active --quiet "$worker" && touch "$store/worker-was-active" || true
  (cd "$store"; files=(public_pages.py site_config.py integration-protected-tree.json); if test -f worker.service; then files+=(worker.service); fi; sha256sum "${files[@]}" > helpers.sha256; sha256sum -c helpers.sha256)
  checkpoint=repair_legacy_application_env_mode
  # Only reduce read permissions of an existing root-owned, nonwritable file,
  # after database and helper backups. The unit loads it via systemd as root.
  if [[ "$(stat -c '%u:%a:%h' "$config/application.env")" == 0:644:1 ]]; then
    require application_env_regular test -f "$config/application.env"
    require application_env_not_symlink test ! -L "$config/application.env"
    stat -c '%u:%g:%a:%h' "$config/application.env" > "$store/application-env-prior-mode"
    chmod 0600 "$config/application.env"
    require application_env_hardened secure_root_file "$config/application.env"
    echo 'Legacy root-owned application.env changed from 0644 to 0600 (contents unchanged).'
  fi
  checkpoint=candidate_backend_access
  # Prove traversal and imports as the actual service identity, with the
  # same systemd WorkingDirectory used by the protected release operator.
  stat -c 'Staging path %n uid=%u gid=%g mode=%a' "$root/releases/$revision" "$candidate" "$candidate/backend"
  systemd-run --quiet --wait --pipe --collect -p "User=$identity" -p "WorkingDirectory=$candidate/backend" \
    /usr/bin/test -r gravitas_backend/workspace_staging_settings.py
  checkpoint=candidate_django_configuration
  # The source guard in release.sh remains unchanged. Test the effective
  # environment of the candidate before replacing any installed helper.
  django "$candidate" shell --command 'from django.conf import settings; from core.annotation_forum import enabled; from django.db import connection; assert settings.PUBLIC_BASE_URL=="https://staging.graviquest.com" and settings.GRAVITAS_FORUM_URL=="https://forum-staging.graviquest.com" and enabled() and connection.settings_dict["NAME"]=="gravitas_workspace_staging"; print("Isolated application and worker configuration verified")'
  checkpoint=review_installed_helpers
  review_forum_helpers
  checkpoint=preview_forum_routes
  preview_forum_routes "/etc/nginx/sites-available/$service"
  checkpoint=read_only_production_export
  # Export Production's public content and theme via native Rails in a
  # read-only transaction. Only temporary files inside the container.
  docker exec -u discourse "$prod" mkdir -m 0700 "$native"
  trap 'docker exec -u discourse "$prod" rm -rf -- "$native" >/dev/null 2>&1 || true' EXIT
  native_run "$prod" export
  mkdir "$store/parity"
  docker cp "$prod:$native/." "$store/parity/"
  test -f "$store/parity/manifest.json" && test -f "$store/parity/theme/about.json"
  checkpoint=validate_export_manifest
  # Disallow nonregular theme artifacts (no symlinks, environment files, private keys).
  test -z "$(find -P "$store/parity" ! -type f ! -type d -print -quit)"
  python3 - "$store/parity" <<'PY'
from pathlib import Path
import json,re,sys
p=Path(sys.argv[1]); d=json.loads((p/"manifest.json").read_text())
if not isinstance(d,dict) or set(d)!={"categories","topics","settings","group_settings","navigation","schemes","theme_topics","branding","reference_policy"}: raise SystemExit("manifest: invalid schema")
for field in ("categories","topics"):
    if not isinstance(d[field],list) or not d[field]: raise SystemExit("manifest: invalid "+field)
if not isinstance(d["branding"],dict): raise SystemExit("manifest: invalid branding")
policy=d["reference_policy"]
if not isinstance(policy,dict) or set(policy)!={"t","c"} or not all(isinstance(policy[k],dict) for k in ("t","c")):
    raise SystemExit("manifest: invalid reference policy")
if any(value not in {"eligible","excluded","unavailable"} for targets in policy.values() for value in targets.values()):
    raise SystemExit("manifest: invalid reference policy value")
for f in p.rglob("*"):
    if f.is_file():
        if f.name.lower().startswith(".env") or f.suffix.lower() in {".pem",".key",".p12",".sql",".dump"}: raise SystemExit("export: forbidden file type")
        if f.suffix.lower() in {".json",".yml",".yaml",".js",".gjs",".html",".scss",".css"}:
            t=f.read_text(errors="strict")
            if re.search(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|(?:api_key|client_secret|password_hash|webhook_secret)\s*[:=]\s*['\"][A-Za-z0-9_+/=-]{24,}",t,re.I): raise SystemExit("export: secret-like content")
PY
  # Only fetch publicly served brand image URLs from the two fixed
  # Production origins. No credentials, query strings, redirects or S3 keys.
  checkpoint=validate_public_branding
  mkdir "$store/parity/brand"
  python3 - "$store/parity" <<'PYBRAND'
import hashlib,json,re,subprocess,sys
from pathlib import Path
from urllib.parse import urlsplit
root=Path(sys.argv[1])
data=json.loads((root/"manifest.json").read_text())
allowed={"logo","logo_dark","large_icon","favicon","mobile_logo","mobile_logo_dark","logo_small","logo_small_dark"}
# Anonymous GETs of the exact /site/basic-info.json assets. Seed IDs are
# synthetic; secure uploads can have a random key unrelated to their bytes.
pins={
    "https://forum.graviquest.com/images/discourse-logo-sketch-small.png":
        "31c11961ac6c2852080d8ebd8f8fa09693d3ddde0ee66b46606037d03aa72e62",
    "https://graviquest.com/graviquest-uploads/original/1X/25ae2cc5bce170e2a2387e8d0406ab5de731fc5f.svg":
        "9c6d4717c1987a9b5fd44f1b7a7d3ebee5de604ad905971708fc9e9fb1736913",
}
types={"png":("image/png",b"\x89PNG\r\n\x1a\n"),"jpg":("image/jpeg",b"\xff\xd8\xff"),
       "jpeg":("image/jpeg",b"\xff\xd8\xff"),"ico":("image/x-icon",b"\x00\x00\x01\x00"),
       "webp":("image/webp",b"RIFF"),"svg":("image/svg+xml",b"<")}
issues={}
for key,entry in data["branding"].items():
    if key not in allowed: raise SystemExit("branding: unknown field")
    def reject(reason):
        raise SystemExit(f"branding field={key} rejected={reason}")
    def defer(reason):
        issues[key]=reason
        print(f"branding field={key} unresolved={reason}",flush=True)
    if entry=={"unresolved":"missing_locator"}:
        defer("missing_locator")
        continue
    if not isinstance(entry,dict) or set(entry)!={"url","content_sha1"}: reject("invalid_metadata")
    url,digest=entry["url"],entry["content_sha1"]
    if digest is not None and (not isinstance(digest,str) or not re.fullmatch("[0-9a-f]{40}",digest)):
        reject("invalid_digest")
    if not isinstance(url,str) or not url: reject("invalid_type")
    if any(ord(c)<=32 or ord(c)==127 for c in url) or "\\" in url: reject("invalid_character")
    if url.startswith("//"): reject("network_path")
    if not url.startswith(("/", "https://")): reject("scheme")
    if "?" in url or "#" in url: reject("query_or_fragment")
    try:
        u=urlsplit("https://forum.graviquest.com"+url if url.startswith("/") else url)
    except ValueError:
        reject("syntax")
    if u.scheme!="https" or u.netloc not in {"forum.graviquest.com","graviquest.com"}: reject("authority")
    if not re.fullmatch(r"/[A-Za-z0-9_./-]+",u.path) or {"..","."}.intersection(u.path.split("/")): reject("path")
    ext=Path(u.path).suffix.lower()[1:]
    if ext not in types:
        defer("unsupported_extension")
        continue
    seed=u.hostname=="forum.graviquest.com" and re.fullmatch(r"/images/[A-Za-z0-9_-]+\.[A-Za-z0-9]+",u.path)
    prefix="/uploads/default/original/" if u.hostname=="forum.graviquest.com" else "/graviquest-uploads/original/"
    if not seed and not re.fullmatch(prefix+r"[1-9][0-9]?X/(?:[A-Za-z0-9_-]+/){0,8}[A-Za-z0-9_-]+\.[A-Za-z0-9]+",u.path):
        reject("route")
    pin=pins.get(u.geturl())
    if not pin and (not digest or seed or ext=="svg"):
        defer("unreviewed_content")
        continue
    # Keep unsuccessful downloads out of the import glob, even on curl error.
    temp=root/(".brand-"+key)
    dest=root/"brand"/(key+"."+ext)
    if temp.exists() or temp.is_symlink() or any((root/"brand").glob(key+".*")): reject("existing_file")
    try:
        r=subprocess.run(["curl","-q","--globoff","--proto","=https","--noproxy","*","--silent","--show-error","--fail","--max-time","20","--max-filesize","5242880","--resolve",f"{u.hostname}:443:127.0.0.1","--output",str(temp),"--write-out","%{http_code} %{content_type}",u.geturl()],capture_output=True,check=False)
        mime,signature=types[ext]
        if r.returncode or r.stdout.split(b";",1)[0].strip().lower()!=("200 "+mime).encode():
            defer("public_image_response")
            continue
        if not temp.is_file() or temp.is_symlink() or not 0<temp.stat().st_size<=5242880:
            defer("size")
            continue
        body=temp.read_bytes()
        if not body.startswith(signature) or (ext=="webp" and body[8:12]!=b"WEBP"):
            defer("image_signature")
            continue
        if (pin and hashlib.sha256(body).hexdigest()!=pin) or (not pin and hashlib.sha1(body).hexdigest()!=digest):
            defer("upload_mismatch")
            continue
        temp.rename(dest)
        print(f"branding field={key} verified={'sha256' if pin else 'native_content'} bytes={len(body)}")
    finally:
        temp.unlink(missing_ok=True)
(root/"branding-issues.json").write_text(json.dumps(issues,sort_keys=True))
PYBRAND
  docker exec -u discourse "$prod" rm -rf -- "$native"
  trap - EXIT
  # Fail closed if either helper changed after the verified snapshot.
  checkpoint=review_installed_helpers
  review_forum_helpers
  cmp -s "$store/public_pages.py" "$lib/public_pages.py"
  cmp -s "$store/site_config.py" "$lib/site_config.py"
  checkpoint=install_reviewed_helpers
  touch "$store/ready"
  if [[ "$(systemctl show "$worker" -p LoadState --value)" == loaded ]]; then
    systemctl stop "$worker"
  fi
  install -m 0644 -o root -g root "$script_dir/forum-recovery-control-public_pages.py" "$lib/public_pages.py"
  install -m 0644 -o root -g root "$site_source" "$lib/site_config.py"
  echo "Verified isolated forum backup and readonly parity export. Prepared exact reviewed application helpers."
  exit
fi

checkpoint=finalize_live_revision
require current_checkpoint secure_root_file "$store/ready"
(cd "$store"; sha256sum --quiet -c backups.sha256; sha256sum --quiet -c helpers.sha256)
test "$(systemctl show "$service" -p WorkingDirectory --value)" = "$candidate/backend"
test "$(git -C "$candidate" rev-parse HEAD)" = "$revision"
https staging.graviquest.com /api/forum/config/ | python3 -c 'import json,sys;r=json.load(sys.stdin);assert r["ok"] and r["url"]=="https://forum-staging.graviquest.com"'
verify_native_secrets
if [[ "$repair" == resume ]]; then
  # The application and native integration are already deployed. No email,
  # queue operations, member writes, reimport or application restart here.
  checkpoint=resume_database
  test "$mode" = finalize
  systemctl is-active --quiet "$worker"
  require checkpoint_root test "$(stat -c '%u:%a' "$store")" = 0:700
  require checkpoint_not_symlink test ! -L "$store"
  # Prove the website actor and all three existing links. Only the numeric
  # key crosses between these two isolated, read-only staging queries.
  actor=$(docker exec -i -u postgres "$pg" psql -XqAt -v ON_ERROR_STOP=1 -U postgres -d gravitas_workspace_staging <<'WEBSITE'
BEGIN READ ONLY;
SET LOCAL statement_timeout = '5s';
SELECT c.author_id
FROM (VALUES (10,112,70),(11,117,71),(12,121,72)) AS expected(cid,eid,tid)
JOIN core_comment c ON c.id=cid AND c.status='published' AND c.parent_id IS NULL
JOIN auth_user u ON u.id=c.author_id AND u.is_active
JOIN auth_user_groups ug ON ug.user_id=u.id
JOIN auth_group g ON g.id=ug.group_id AND g.name='gravitas-email-verified'
JOIN core_annotationforumpost p ON p.comment_id=cid AND p.discourse_topic_id=tid
    AND p.root AND p.post_number=1 AND NOT p.withdrawn
JOIN core_annotationforumevent e ON e.id=eid AND e.key='post:'||cid::text
    AND e.kind='post' AND e.finished_at IS NOT NULL AND e.error='' AND e.lease IS NULL
GROUP BY c.author_id HAVING count(*)=3 AND count(DISTINCT p.discourse_post_id)=3;
COMMIT;
WEBSITE
)
  [[ "$actor" =~ ^[1-9][0-9]*$ ]]
  echo 'Staging database: verified active author, completed events 112/117/121 and mapped roots 10/11/12.'
  checkpoint=resume_native_identity
  identities=$(docker exec -i -u postgres "$stage" psql -XqAt -v ON_ERROR_STOP=1 -v actor="$actor" -U postgres -d discourse <<'NATIVE'
BEGIN READ ONLY;
SET LOCAL statement_timeout = '5s';
SELECT count(*) FROM single_sign_on_records s
JOIN users u ON u.id=s.user_id AND u.active
WHERE s.external_id='graviquest:'||:'actor' AND u.username='gq_'||:'actor'
AND (SELECT count(*) FROM posts p JOIN topics t ON t.id=p.topic_id
     WHERE t.id IN (70,71,72) AND t.deleted_at IS NULL AND p.post_number=1
       AND p.deleted_at IS NULL AND p.user_id=u.id)=3;
COMMIT;
NATIVE
)
  test "$identities" = 1
  echo 'Staging Discourse: one matching Connect identity owns all three first posts.'
  checkpoint=resume_route
  vhost=/etc/nginx/sites-available/$service
  test "$(readlink "/etc/nginx/sites-enabled/$service")" = "$vhost"
  [[ -f "$vhost" && ! -L "$vhost" && "$(stat -c '%u:%a:%h' "$vhost")" == 0:644:1 ]]
  grep -Fxq '# Managed by Workspace V2 staging operations' "$vhost"
  grep -Fxq "    root $candidate;" "$vhost"
  probe_resume() {
    curl --noproxy '*' -sS --max-time 10 --resolve staging.graviquest.com:443:127.0.0.1 \
      -o /dev/null -w '%{http_code} %{redirect_url}' https://staging.graviquest.com/api/forum/resume/
  }
  desired='302 https://forum-staging.graviquest.com/session/sso'
  actual=$(probe_resume)
  if [[ "$actual" == "$desired" ]]; then echo 'Resume route already healthy.'; exit 0; fi
  test "$actual" = '302 https://staging.graviquest.com/workspace-v2'
  upstream=$(curl --noproxy '*' -sS --max-time 10 -H 'Host: staging.graviquest.com' \
    -H 'X-Forwarded-Proto: https' -o /dev/null -w '%{http_code} %{redirect_url}' \
    http://127.0.0.1:18000/api/forum/resume/)
  test "$upstream" = "$desired"
  echo 'Confirmed staging ingress redirects to Workspace while Django starts native SSO.'
  work=$(mktemp -d "$store/resume.XXXXXXXX")
  cp -p "$vhost" "$work/before"
  (cd "$work"; sha256sum before > before.sha256; sha256sum --strict -c before.sha256)
  python3 -I -B - "$work/before" "$work/after" <<'PYRESUME'
import re,sys
from pathlib import Path
src,dst=map(Path,sys.argv[1:])
text=src.read_text()
anchor='    # START MANAGED GRAVIQUEST STAGING PUBLIC\n'
if (text.count(anchor)!=1 or '    server_name staging.graviquest.com;' not in text.splitlines()
        or text.count('    location = /forum { return 302 https://forum-staging.graviquest.com/; }')!=1):
    raise SystemExit('Unexpected staging host or managed routes')
# Keep this exact Django route adjacent to, and outside, the generated page
# section so rendering another release preserves the existing login flow.
legacy=r'(?m)^    location (?:= )?/api/forum/resume/\s*\{\s*return 302 (?:https://staging\.graviquest\.com)?/workspace-v2;\s*\}\s*?$'
text,n=re.subn(legacy,'',text)
if n>1 or re.search(r'(?m)^\s*location\s+(?:=\s+)?/api/forum/resume/\s*\{',text):
    raise SystemExit('Unknown or duplicate exact resume directive')
route="""    location = /api/forum/resume/ {
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto https;
        proxy_pass http://127.0.0.1:18000;
    }
"""
dst.write_text(text.replace(anchor,route+anchor))
PYRESUME
  nginx -t
  cmp "$vhost" "$work/before"
  restore_resume() {
    (cd "$work" && sha256sum --strict -c before.sha256) &&
      install -m 0644 "$work/before" "$vhost" && nginx -t && systemctl reload nginx
  }
  trap restore_resume EXIT
  install -m 0644 "$work/after" "$vhost"
  nginx -t
  systemctl reload nginx
  for attempt in {1..10}; do
    if [[ "$(probe_resume)" == "$desired" ]]; then break; fi
    sleep 1
  done
  test "$(probe_resume)" = "$desired"
  https staging.graviquest.com /api/health/ | python3 -c 'import json,sys;r=json.load(sys.stdin);assert r["status"]==r["database"]=="ok"'
  https forum-staging.graviquest.com /site.json >/dev/null
  systemctl is-active --quiet "$worker"
  trap - EXIT
  echo "Verified isolated forum resume. Staging vhost backup: $work/before"
  exit 0
fi
if [[ "$repair" == confirmation ]]; then
  checkpoint=staging_confirmation_prompt
  systemctl is-active --quiet "$worker"
  require installed_smtp_profile secure_root_file "$config/forum-smtp.json"
  # Change only the staged renderer and its generated account page. Keep
  # services, mail settings, queues, content and native mappings untouched.
  helper=$lib/public_pages.py
  renderer=$script_dir/forum-recovery-control-public_pages.py
  page=$candidate/.staging-public/account.html
  [[ ! -L "$candidate/.staging-public" && "$(realpath "$page")" == "$page" ]]
  for f in "$helper" "$page"; do
    [[ -f "$f" && ! -L "$f" && "$(stat -c '%u:%a:%h' "$f")" == 0:644:1 ]]
  done
  new_pin=c5f46fb4b57d5cc49ee2d2d928d9538f104604dc747aef1e780504f5ad7d33ac
  printf '%s  %s\n' "$new_pin" "$renderer" | sha256sum -c -
  current=$(sha256sum "$helper" | cut -d' ' -f1)
  [[ "$current" == "$new_pin" || "$current" == c01d6d0b7c99d533ec53821a848aef089c22882f84d606933bca610242f92a2d ]]
  work=$(mktemp -d "$store/confirmation.XXXXXXXX")
  cp -p "$helper" "$work/prior-helper"
  cp -p "$page" "$work/prior-page"
  python3 -I -B - "$renderer" "$work" <<'PYLOGIN'
from pathlib import Path
import hashlib, runpy, sys
renderer, work = map(Path, sys.argv[1:])
upgrade = runpy.run_path(str(renderer))['forum_confirmation_prompt']
before = (work / 'prior-page').read_text()
if hashlib.sha256(before.encode()).hexdigest() not in {
    'ea624588b71176d1df90c5f5edbdf081c3013b97203f5a4df3af56e55192a3b6',
    '88de768286e4f47116db83e6769e3e2ed396107a709ae4a944523afadb637d38',
}:
    raise SystemExit('Unexpected staging account page')
after = upgrade(before)
if hashlib.sha256(after.encode()).hexdigest() != '88de768286e4f47116db83e6769e3e2ed396107a709ae4a944523afadb637d38':
    raise SystemExit('Staging confirmation output differs from reviewed page')
(work / 'next-page').write_text(after)
PYLOGIN
  cmp -s "$helper" "$work/prior-helper"
  cmp -s "$page" "$work/prior-page"
  restore_confirmation() {
    install -m 0644 "$work/prior-helper" "$helper"
    install -m 0644 "$work/prior-page" "$page"
  }
  trap restore_confirmation EXIT
  install -m 0644 "$renderer" "$helper"
  install -m 0644 "$work/next-page" "$page"
  https staging.graviquest.com '/login?forum_email_verification=required' |
    python3 -I -B "$renderer" --verify-homepage "$page"
  https staging.graviquest.com '/assets/production-bridge-core.js?v=20261216-session-forum20261225' |
    grep -F 'data-resend-verification>Send confirmation email' >/dev/null
  trap - EXIT
  echo 'Verified the staging login page and existing confirmation handler. No service or forum restart.'
  exit 0
fi
checkpoint=verification_smtp
configure_verification_smtp() {
  local profile="$script_dir/forum-smtp.json" destination="$config/forum-smtp.json"
  local dropdir="/etc/systemd/system/$service.service.d" dropin
  dropin="$dropdir/50-forum-smtp.conf"
  if ! secure_root_file "$profile"; then
    echo 'Staging verification SMTP profile unavailable. Existing mail configuration retained.'
    return
  fi
  if ! python3 - "$profile" <<'PY'
import json, re, smtplib, ssl, subprocess, sys
from pathlib import Path

profile = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
if set(profile) != {'user', 'password', 'recipients'} or not profile['recipients']:
    raise SystemExit('Invalid Staging verification SMTP profile')
if not all(re.fullmatch(r'[0-9a-f]{64}', value) for value in profile['recipients']):
    raise SystemExit('Invalid Staging verification mailbox fingerprints')
if not profile['user'] or not profile['password']:
    # Reuse the already-authorized Strato account configured for the native
    # Production service. The values stay in memory and are never logged. A
    # runner-provided sender, when present, must match the discovered account.
    result = subprocess.run(
        ['docker', 'exec', '-u', 'discourse', 'graviquest', 'sh', '-ec',
         'test "$DISCOURSE_HOSTNAME" = forum.graviquest.com && '
         'test "$DISCOURSE_SMTP_ADDRESS" = smtp.strato.de && '
         'test "$DISCOURSE_SMTP_PORT" = 465 && '
         'test -n "$DISCOURSE_SMTP_USER_NAME" && test -n "$DISCOURSE_SMTP_PASSWORD" && '
         'printf "%s\\n%s" "$DISCOURSE_SMTP_USER_NAME" "$DISCOURSE_SMTP_PASSWORD"'],
        capture_output=True, timeout=15)
    if result.returncode:
        raise SystemExit('Established Strato verification sender unavailable')
    discovered = result.stdout.decode('utf-8').splitlines()
    if len(discovered) != 2 or not re.fullmatch(r'[A-Za-z0-9._+-]+@gravitasplus\.com', discovered[0], re.I) or not discovered[1]:
        raise SystemExit('Established Strato verification sender unavailable')
    if profile['user'] and profile['user'].lower() != discovered[0].lower():
        raise SystemExit('Configured Staging sender differs from established Strato sender')
    profile['user'], profile['password'] = discovered
    Path(sys.argv[1]).write_text(json.dumps(profile), encoding='utf-8')
    print('Using the configured Strato sender with the protected verification secret.')
try:
    with smtplib.SMTP_SSL('smtp.strato.de', 465, timeout=20, context=ssl.create_default_context()) as server:
        server.login(profile['user'], profile['password'])
except smtplib.SMTPResponseException as error:
    raise SystemExit(f'Staging SMTP authentication rejected (code {error.smtp_code})') from None
except (OSError, smtplib.SMTPException) as error:
    raise SystemExit(f'Staging SMTP transport failed ({type(error).__name__})') from None
print('Staging SMTP authenticated to the established Strato provider.')
PY
  then
    echo 'Staging verification SMTP could not be activated. Existing mail configuration retained.'
    if [[ "$repair" == repair ]]; then return 1; fi
    return
  fi
  require smtp_dropin_directory test ! -L "$dropdir"
  if [[ -d "$dropdir" ]]; then
    require smtp_dropin_owner test "$(stat -c '%u:%a' "$dropdir")" = 0:755
  else
    install -d -m 0755 -o root -g root "$dropdir"
  fi
  printf '[Service]\nLoadCredential=forum-smtp.json:%s\n' "$destination" > "$store/forum-smtp-dropin.conf"
  if [[ -e "$dropin" || -L "$dropin" ]]; then
    require smtp_dropin_regular test -f "$dropin"
    require smtp_dropin_not_symlink test ! -L "$dropin"
    require smtp_dropin_exact cmp -s "$store/forum-smtp-dropin.conf" "$dropin"
  fi
  if [[ -e "$destination" || -L "$destination" ]]; then
    require smtp_current_profile secure_root_file "$destination"
    cp -p "$destination" "$store/prior-forum-smtp.json"
  fi
  install -m 0600 -o root -g root "$profile" "$destination"
  if [[ ! -e "$dropin" ]]; then
    install -m 0644 -o root -g root "$store/forum-smtp-dropin.conf" "$dropin"
    touch "$store/smtp-dropin-created"
  fi
  if systemctl daemon-reload && systemctl restart "$service"; then
    for attempt in {1..15}; do
      if https staging.graviquest.com /api/health/ | python3 -c 'import json,sys;r=json.load(sys.stdin);sys.exit(r["status"]!="ok" or r["database"]!="ok")' 2>/dev/null; then
        python3 -c 'import json,sys; print(json.dumps(json.load(open(sys.argv[1]))["recipients"]))' "$profile" |
          django "$candidate" shell --command "import json,sys,hashlib
from core.models import Comment
authorized=json.load(sys.stdin)
for c in Comment.objects.filter(pk__in=(10,11,12)).select_related('author'):
    address=(c.author.email or '').strip().lower() if c.author else ''
    print('annotation', c.pk, 'verification_recipient_authorized', bool(address and hashlib.sha256(address.encode()).hexdigest() in authorized))"
        echo 'Website confirmation SMTP configured for approved Staging mailboxes.'
        return
      fi
      sleep 2
    done
  fi
  if [[ -f "$store/prior-forum-smtp.json" ]]; then
    install -m 0600 -o root -g root "$store/prior-forum-smtp.json" "$destination"
  else
    rm -f -- "$destination"
  fi
  if [[ -f "$store/smtp-dropin-created" ]]; then rm -f -- "$dropin"; fi
  systemctl daemon-reload
  systemctl restart "$service"
  echo 'Staging SMTP activation rolled back after the application health check failed.' >&2
  return 1
}
# The imported forum is already live. Recheck it without replaying the
# native import, rewriting discussion mappings or stopping the worker.
if [[ "$repair" == repair ]]; then
  checkpoint=post_import_preflight
  systemctl is-active --quiet "$worker"
  test -s "$store/links.json"
  plugin=/var/www/discourse/plugins/graviquest-annotation-webhooks/plugin.rb
  test "$(docker exec "$stage" sha256sum "$plugin" | cut -d' ' -f1)" = "$(sha256sum "$candidate/ops/discourse/annotation-webhooks-plugin.rb" | cut -d' ' -f1)"
  docker exec -u discourse -w /var/www/discourse "$stage" bundle exec rails runner \
    'abort unless Discourse.base_url=="https://forum-staging.graviquest.com"; h=WebHook.find_by!(payload_url:"https://staging.graviquest.com/api/forum/annotation-webhook/"); abort unless h.active && h.verify_certificate && h.web_hook_event_types.exists?(name:"post_liked")'
  require smtp_input secure_root_file "$script_dir/forum-smtp.json"
  require smtp_existing secure_root_file "$config/forum-smtp.json"
  python3 - "$config/forum-smtp.json" "$script_dir/forum-smtp.json" <<'PYMAIL'
import json, sys
from pathlib import Path
old, new = (set(json.loads(Path(p).read_text())['recipients']) for p in sys.argv[1:])
if not old or not old <= new or len(new) < 2:
    raise SystemExit('Retain all existing recipients and configure the additional approved mailbox')
PYMAIL
  # Only the managed staging stanza may differ. Back up the two root-owned
  # files before switching and restore both on config or live probe failure.
  vhost=/etc/nginx/sites-available/$service
  test "$(readlink "/etc/nginx/sites-enabled/$service")" = "$vhost"
  grep -Fxq '# Managed by Workspace V2 staging operations' "$vhost"
  grep -Fxq "    root $candidate;" "$vhost"
  router=$lib/site_config.py
  source_router=$script_dir/forum-recovery-control-site_config.py
  for f in "$vhost" "$router"; do
    [[ -f "$f" && ! -L "$f" && "$(stat -c '%u:%a:%h' "$f")" == 0:644:1 ]]
  done
  new_pin=a32fe75bd9e7dcd69da28f93d3da8bdeda8880eafd23e9807987c37d5f80e69a
  test "$(sha256sum "$source_router" | cut -d' ' -f1)" = "$new_pin"
  installed=$(sha256sum "$router" | cut -d' ' -f1)
  [[ "$installed" == "$new_pin" || "$installed" == d84ab580b13c1e32d3175236ca1471a31c090c3fce2d8c7009708ee739f8247f ]]
  scratch=$(mktemp -d "$store/route-retirement.XXXXXXXX")
  cp -p "$vhost" "$scratch/before"
  cp -p "$router" "$scratch/router"
  python3 - "$scratch/before" "$scratch/after" <<'PYRETIRE'
from pathlib import Path
import sys
src, dst = map(Path, sys.argv[1:])
text = src.read_text()
old = '    location = /forum.html { return 302 https://forum-staging.graviquest.com/; }'
new = '    location = /forum.html { return 410; }'
lines = text.splitlines()
if (sum(line.strip() == 'server_name staging.graviquest.com;' for line in lines) < 1
        or text.count('location = /forum.html ') != 1
        or lines.count(old) + lines.count(new) != 1
        or lines.count('    location = /forum { return 302 https://forum-staging.graviquest.com/; }') != 1):
    raise SystemExit('Unexpected staging forum routes')
dst.write_text(text.replace(old, new))
PYRETIRE
  nginx -t
fi
configure_verification_smtp
if [[ "$repair" == repair ]]; then
  checkpoint=retire_legacy_route
  cmp -s "$script_dir/forum-smtp.json" "$config/forum-smtp.json" >/dev/null
  cmp -s "$scratch/before" "$vhost"
  cmp -s "$scratch/router" "$router"
  probe_routes() {
    local code
    code=$(curl --noproxy '*' -sS --max-time 10 --resolve staging.graviquest.com:443:127.0.0.1 -o /dev/null -w '%{http_code}' https://staging.graviquest.com/forum.html) &&
      [[ "$code" == 410 ]] &&
      [[ "$(curl --noproxy '*' -sS --max-time 10 --resolve staging.graviquest.com:443:127.0.0.1 -o /dev/null -w '%{http_code} %{redirect_url}' https://staging.graviquest.com/forum)" == '302 https://forum-staging.graviquest.com/' ]]
  }
  if ! cmp -s "$scratch/after" "$vhost" || [[ "$installed" != "$new_pin" ]]; then
    restore_routes() {
      cp -p "$scratch/before" "$vhost"
      cp -p "$scratch/router" "$router"
      nginx -t && systemctl reload nginx
    }
    trap restore_routes EXIT
    install -m 0644 "$source_router" "$router"
    install -m 0644 "$scratch/after" "$vhost"
    nginx -t
    systemctl reload nginx
    for attempt in {1..10}; do
      if probe_routes; then break; fi
      sleep 1
    done
    require staging_routes probe_routes
    trap - EXIT
  else
    require staging_routes probe_routes
  fi
  checkpoint=staging_rooms
  # Preserve native discussions, author history and category permissions.
  docker exec -i -u discourse -w /var/www/discourse "$stage" bundle exec rails runner - <<'RUBYROOMS'
abort unless Discourse.base_url == "https://forum-staging.graviquest.com"
Theme.transaction do
  theme = Theme.lock.find(SiteSetting.default_theme_id)
  raise "Unexpected staging theme" unless theme.name == "GraviQuest Community"
  field = theme.theme_fields.find_by(target_id: Theme.targets[:common], name: "scss")
  previous = field&.value.to_s
  rules = <<~CSS
    /* GraviQuest staging room navigation */
    .gq-chips a[data-room="general"],
    .gq-chips a[data-room="site-feedback"],
    .gq-chips a[data-room^="gq-topic-"] { display: none !important; }
  CSS
  unless previous.include?(rules)
    theme.set_field(target: :common, name: "scss", value: previous + "\n" + rules)
    theme.save!
    saved = theme.reload.theme_fields.find_by!(target_id: Theme.targets[:common], name: "scss")
    saved.ensure_baked!
    raise "Staging navigation styles failed" unless saved.error.blank? && saved.value.include?(rules)
  end
end
RUBYROOMS
  echo 'Staging webhook, plugin, worker and forum routes verified. Native import preserved.'
else
checkpoint=worker_install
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
checkpoint=native_parity_import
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
fi
# Record event 117 independently, with booleans only (no email/name). Native
# marker retry semantics are preserved; never verify an email administratively.
diagnose=$(cat <<'PY'
from core.annotation_forum import content_target, queue_comment, schedule_topic
from core.annotation_forum_models import AnnotationForumEvent
from core.models import Comment, ContentItem
from core.annotation_forum_worker import is_email_verified
e=AnnotationForumEvent.objects.filter(pk=117).first()
if e:
    c=Comment.objects.filter(pk=e.payload.get("id")).first() if e.kind=="post" else None
    u=c.author if c else None
    profile=getattr(u,"gravitas_community_profile",None) if u else None
    print("event117",e.kind,e.error,"attempts",e.attempts,"comment",c.pk if c else None,
          "author_active",bool(u and u.is_active),"email_verified",bool(u and is_email_verified(u)),
          "profile_active",bool(u and (profile is None or profile.status=="active")),
          "publication_started",bool(e.publication_started_at))
else: print("event117 absent")
if refresh_topics:
    for topic_id in ContentItem.objects.filter(kind=ContentItem.Kind.TOPIC, status=ContentItem.Status.PUBLISHED).values_list('pk',flat=True):
        schedule_topic(topic_id)
for c in Comment.objects.filter(pk__in=(10,11,12),status=Comment.Status.PUBLISHED).select_related('author'):
    u=c.author
    profile=getattr(u,'gravitas_community_profile',None) if u else None
    if u and u.is_active and is_email_verified(u) and (profile is None or profile.status=='active') and content_target(c.content_key)[0]:
        queue_comment(c)
PY
)
checkpoint=annotation_backfill
django "$candidate" shell --command "refresh_topics=$([[ "$repair" == repair ]] && echo False || echo True)
$diagnose"
if [[ "$repair" != repair ]]; then systemctl restart "$worker"; fi
systemctl is-active --quiet "$worker"
# Poll actual target mappings (not a synthetic fixture) without leaking
# comment content, sessions or user identifiers.
verification=$(cat <<'PY'
from core.annotation_forum import content_target
from core.annotation_forum_models import AnnotationForumPost,AnnotationForumEvent
from core.annotation_forum_worker import is_email_verified
from core.models import Comment
for cid in (10,11,12):
    c=Comment.objects.filter(pk=cid).select_related('author').first()
    m=AnnotationForumPost.objects.filter(comment_id=cid,withdrawn=False).first()
    e=AnnotationForumEvent.objects.filter(key=f"post:{cid}").first()
    u=c.author if c else None
    profile=getattr(u,'gravitas_community_profile',None) if u else None
    if not c or c.status!=Comment.Status.PUBLISHED or not content_target(c.content_key)[0]:
        state='not_eligible_content'
    elif not u or not u.is_active or (profile is not None and profile.status!='active'):
        state='not_eligible_account'
    elif not is_email_verified(u):
        state='awaiting_email_confirmation'
    elif m:
        state='mapped'
    else:
        state='eligible_pending'
    print("annotation",cid,"status",c.status if c else "absent","event",e.error if e else "absent",
          "recovery",state,"forum_url",f"https://forum-staging.graviquest.com/t/{m.discourse_topic_id}/{m.post_number}" if m else "none")
PY
)
for attempt in {1..18}; do
  output=$(django "$candidate" shell --command "$verification")
  if [[ "$output" != *"recovery eligible_pending"* ]]; then break; fi
  sleep 5
done
echo "$output"
if [[ "$output" == *"recovery mapped"* ]]; then
  checkpoint=verify_existing_bidirectional_links
  django "$candidate" shell --command "$(cat <<'PY'
from urllib.parse import urlsplit
import requests
from django.conf import settings
from core.annotation_forum import content_target
from core.annotation_forum_models import AnnotationForumPost
from core.annotation_forum_worker import Forum, _post, _source_url, _visible
from core.models import Comment

forum=Forum()
try:
    for comment in Comment.objects.filter(pk__in=(10,11,12),status=Comment.Status.PUBLISHED):
        mapping=AnnotationForumPost.objects.filter(comment_id=comment.pk,withdrawn=False).first()
        if not mapping:
            continue
        topic,section=content_target(comment.content_key)
        if not topic:
            continue
        native=_post(forum,mapping.discourse_post_id)
        assert _visible(native) and native['topic_id']==mapping.discourse_topic_id and native['post_number']==mapping.post_number
        assert forum.website_user(native['user_id'])==comment.author_id
        source=_source_url(topic,comment,section)
        assert urlsplit(source).netloc=='staging.graviquest.com' and source in native['raw']
        response=requests.get(f'{settings.PUBLIC_BASE_URL}/api/community/comments/{comment.content_key}/',timeout=15,allow_redirects=False)
        assert response.status_code==200
        published_url=f'{forum.base}/t/{mapping.discourse_topic_id}/{mapping.post_number}'
        assert [row['discourse_url'] for row in response.json()['comments'] if row['id']==comment.pk]==[published_url]
        print('Verified two-way links and stable authorship:',comment.pk,published_url)
finally:
    forum.close()
PY
)"
fi
https forum-staging.graviquest.com /site.json >/dev/null
https forum.graviquest.com /site.json >/dev/null
if [[ "$(cat "$store/parity/branding-issues.json")" != '{}' ]]; then
  echo '::warning::Unresolved forum branding. See per-field diagnostics. Visual acceptance remains open.'
fi
echo "Stage forum and worker checks finished. Visual and two-account acceptance still required."
[[ "$output" != *"recovery eligible_pending"* ]]
