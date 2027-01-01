#!/bin/bash
# Upgrade only the existing pilot web container. Retain the previous container for recovery.
set -Eeuo pipefail
umask 077
bundle=$1
root=/var/lib/readly-pilot
etc=/etc/readly-pilot
core=/etc/gravitas/backend.env
name=readly-pilot-web
prior=readly-pilot-web-before-oidc
image=readly-web:readly-web-v0.4.0
[[ $EUID == 0 && $(cat "$etc/created-by") == readly-pilot-v1 && -f "$etc/active" ]]
mountpoint -q "$root/data"
exec 9>/run/lock/readly-pilot.lock
flock -n 9
[[ ! -e "$etc/before-oidc" && -f "$core" && ! -L "$core" ]]
[[ $(stat -c '%u:%a' "$core") == 0:640 ]]
[[ $(docker inspect --format '{{.Config.Image}}' "$name") == readly-web:readly-web-v0.3.1 ]]
if docker inspect "$prior" >/dev/null 2>&1; then exit 1; fi
port=$(cat "$etc/loopback-port")
[[ $port =~ ^1808[1-9]$ && $(docker port "$name" 8080/tcp) == "127.0.0.1:$port" ]]
systemctl is-active --quiet readly-pilot-db.service
systemctl is-active --quiet readly-pilot-web.service
grep -q 'settings.READLY_ALLOWED_CORE_IDS' /opt/gravitas-backend/core/readly_access.py
python3 "$bundle/verify-release.py" verify "$bundle/release" 50590644956
python3 - "$etc" "$bundle" "$core" <<'PY'
from pathlib import Path
import json,re,secrets,sys
etc,bundle,core=map(Path,sys.argv[1:])
links=json.loads((bundle/'links').read_text())
approved=set((etc/'access/github-users').read_text().replace(',',' ').split())
assert isinstance(links,list) and 0 < len(links)==len(approved)
ids=set()
for pair in links:
    assert set(pair)=={'sub','github_id'}
    assert re.fullmatch(r'gravitas:[1-9][0-9]*',pair['sub'])
    assert re.fullmatch(r'[1-9][0-9]*',pair['github_id'])
    approved.remove(pair['github_id'])
    ids.add(pair['sub'].split(':')[1])
assert len(ids)==len(links) and not approved
old=core.read_bytes()
assert b'READLY_OIDC_CLIENT_SECRET=' not in old and b'READLY_ALLOWED_CORE_IDS=' not in old
secret=secrets.token_urlsafe(48)
(bundle/'core.env').write_bytes(old.rstrip(b'\n')+b'\n'+(
    'READLY_OIDC_CLIENT_SECRET='+secret+'\nREADLY_ALLOWED_CORE_IDS='+','.join(sorted(ids))+'\n').encode())
lines=(etc/'web.env').read_text().splitlines()
assert not any(x.startswith('READLY_OIDC_') for x in lines)
lines=[x for x in lines if not x.startswith(('READLY_GITHUB_','READLY_ADMIN_PASSWORD='))]
lines.extend(['READLY_OIDC_CLIENT_ID=readly-web','READLY_OIDC_CLIENT_SECRET='+secret,
              'READLY_OIDC_ISSUER=https://graviquest.com/api/oidc',
              'READLY_VERIFIED_PILOT_LINKS='+json.dumps(links,separators=(',',':'))])
(bundle/'web.env').write_text('\n'.join(lines)+'\n')
PY
docker load -i "$bundle/release/readly-web-image.tar" >/dev/null
# As in provision.sh, verify the loaded configuration bytes. Docker's
# image ID can denote the OCI manifest instead of its configuration.
loaded="$bundle/loaded.tar"
docker save -o "$loaded" "$image"
python3 - "$loaded" "$bundle/release/readly-web-release.json" <<'PYTHON'
import hashlib, json, sys, tarfile
pin = "sha256:88824f4ed91f84b310bca7f16458bb2132a92a6a5d3d066c4b42140d982aea93"
with open(sys.argv[2]) as source:
    if json.load(source)["config_digest"] != pin:
        raise SystemExit("Unexpected release configuration")
with tarfile.open(sys.argv[1]) as archive:
    record, = json.load(archive.extractfile("manifest.json"))
    config = archive.getmember(record["Config"])
    if not config.isfile() or "sha256:" + hashlib.file_digest(archive.extractfile(config), "sha256").hexdigest() != pin:
        raise SystemExit("Loaded Readly configuration does not match the reviewed release")
print("Loaded Readly configuration verified")
PYTHON
rm -- "$loaded"
mkdir -m 700 "$etc/before-oidc"
backup="$etc/before-oidc"
cp -p "$etc"/{web.env,release.json,release-SHA256SUMS} "$backup/"
cp -p "$core" "$bundle/original.env"
restart_core() {
  install -o root -g gravitas -m 0640 "$1" "$core.oidc-next"
  mv -T "$core.oidc-next" "$core"
  systemctl restart gravitas-backend.service
  curl -fsS --retry 8 --retry-connrefused --retry-delay 2 --max-time 5 -H 'X-Forwarded-Proto: https' -H 'Host: graviquest.com' http://127.0.0.1:8000/api/health/ >/dev/null
}
rollback() {
  trap - EXIT
  set +e
  if docker container inspect "$prior" >/dev/null 2>&1; then
    systemctl stop "$name.service"
    if docker container inspect "$name" >/dev/null 2>&1; then
      docker rename "$name" "$name-failed-oidc-$(date +%s)"
    fi
    docker rename "$prior" "$name"
  fi
  cp -p "$backup"/{web.env,release.json,release-SHA256SUMS} "$etc/"
  systemctl start "$name.service"
  restart_core "$bundle/original.env"
  echo 'Activation interrupted. Verify recovery of the previous pilot.' >&2
  exit 1
}
trap rollback EXIT
restart_core "$bundle/core.env"
systemd-run --quiet --collect --wait --pipe -p User=gravitas -p EnvironmentFile=/etc/gravitas/backend.env -p WorkingDirectory=/opt/gravitas-backend -p Environment=DJANGO_SETTINGS_MODULE=gravitas_backend.settings /opt/gravitas-backend/.venv/bin/python - <<'PY'
import django
django.setup()
from django.conf import settings
from django.contrib.auth import get_user_model
from core.readly_access import registration,eligible
ids=settings.READLY_ALLOWED_CORE_IDS
assert registration() and ids
users=get_user_model().objects.filter(pk__in=ids)
assert len(users)==len(ids) and all(eligible(user) for user in users)
PY
systemctl stop "$name.service"
docker rename "$name" "$prior"
install -m 0600 "$bundle/web.env" "$etc/web.env"
docker create --name readly-pilot-web --label io.graviquest.owner=readly-pilot --network readly-pilot \
  --user 10001:10001 --read-only --cap-drop ALL --security-opt no-new-privileges \
  --memory 512m --memory-swap 512m --cpus 1 --pids-limit 128 \
  --log-driver json-file --log-opt max-size=5m --log-opt max-file=3 \
  --restart=no --init --tmpfs /tmp:rw,noexec,nosuid,nodev,size=64m \
  --env-file "$etc/web.env" --publish "127.0.0.1:$port:8080" \
  --mount "type=bind,src=$root/data/documents,dst=/var/lib/readly" \
  --mount "type=bind,src=$etc/access,dst=/etc/readly-access,readonly" \
  "$image"
systemctl start "$name.service"
curl -fsS --retry 10 --retry-connrefused --retry-all-errors --retry-delay 2 --max-time 6 -H 'Host: readly.graviquest.com' "http://127.0.0.1:$port/readyz" >/dev/null
curl -fsS --max-time 10 https://readly.graviquest.com/healthz | python3 -c 'import json,sys; v=json.load(sys.stdin); assert v["status"]=="ok" and v["version"]=="0.4.0"'
page=$(curl -fsS --max-time 10 https://readly.graviquest.com/login)
grep -Fq 'action="/login/oidc/start"' <<< "$page"
if grep -Fq 'action="/login/github/start"' <<< "$page"; then exit 1; fi
install -m 0600 "$bundle/release/readly-web-release.json" "$etc/release.json"
install -m 0600 "$bundle/release/SHA256SUMS" "$etc/release-SHA256SUMS"
trap - EXIT
echo 'Readly OIDC web release healthy. Previous container retained stopped.'
