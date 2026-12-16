#!/usr/bin/env bash
# Execute only the reviewed shared Open edX maintenance on the existing host.
set -euo pipefail
umask 077
test "$(id -u)" -eq 0

stage=/etc/gravitas-workspace-staging
site=/etc/nginx/sites-enabled/gravitas-openedx
test "$(readlink -f "$site")" = /etc/nginx/sites-available/gravitas-openedx
test "$(cat "$stage/created-by")" = gravitas-workspace-staging
test "$(/opt/gravitas-tutor/bin/tutor --root=/var/lib/openedx/tutor config printvalue LOCAL_PROJECT_NAME)" = gravitas_openedx_local
python3 - "$site" <<'PY'
import re
import sys
from pathlib import Path

text = Path(sys.argv[1]).read_text()
names = {name for row in re.findall(r'(?m)^\s*server_name\s+([^;]+);', text) for name in row.split()}
expected = {'learn.gravitasplus.com', 'studio.gravitasplus.com', 'apps.learn.gravitasplus.com'}
origins = re.findall(r'(?m)^\s*proxy_pass\s+([^;]+);', text)
if names != expected or origins != ['http://127.0.0.1:8181']:
    raise SystemExit('Existing Open edX vhost does not match the confirmed legacy ingress.')
PY

targets=(learn.graviquest.com/heartbeat studio.graviquest.com/heartbeat apps.learn.graviquest.com/catalog/)
for target in "${targets[@]}"; do
  host=${target%%/*}
  path=/${target#*/}
  addresses=$(getent ahostsv4 "$host" | awk '{print $1}' | sort -u)
  test "$addresses" = 82.165.94.28
  code=$(curl --noproxy '*' -fsS --max-time 10 -o /dev/null -w '%{http_code}' \
    -H "Host: $host" -H 'X-Forwarded-Proto: https' "http://127.0.0.1:8181$path")
  test "$code" = 200
done

check_tls() {
  local target host code
  for target in "${targets[@]}"; do
    host=${target%%/*}
    code=$(curl --noproxy '*' -fsS --max-time 12 -o /dev/null -w '%{http_code}' \
      --resolve "$host:443:127.0.0.1" "https://$target") || return
    test "$code" = 200 || return
  done
}

active=$(systemctl show -p WorkingDirectory --value gravitas-workspace-staging.service)
test "$active" = /opt/gravitas-workspace-staging/releases/4e329d6759283065465d2375f392794820f4079d/source/backend

repair_tls() (
  set -euo pipefail
  local_name=gravitas-openedx-graviquest
  available=/etc/nginx/sites-available/$local_name
  enabled=/etc/nginx/sites-enabled/$local_name
  cert=/etc/letsencrypt/live/gravitas-openedx
  legacy_sha=$(sha256sum "$site")

  # Stop before assigning the names if another loaded vhost already owns one.
  python3 - "$enabled" <<'PY'
import re
import subprocess
import sys

enabled = sys.argv[1]
names = {'learn.graviquest.com', 'studio.graviquest.com', 'apps.learn.graviquest.com'}
config = subprocess.run(['/usr/sbin/nginx', '-T'], check=True, capture_output=True, text=True)
for source in re.split(r'(?m)(?=^# configuration file )', config.stdout):
    if source.startswith(f'# configuration file {enabled}:'):
        continue
    for row in re.findall(r'(?m)^\s*server_name\s+([^;]+);', source):
        if names.intersection(row.replace('"', '').replace("'", '').split()):
            raise SystemExit('A canonical Open edX hostname already belongs to another Nginx vhost.')
PY
  if [[ -e "$available" || -L "$available" || -e "$enabled" || -L "$enabled" ]]; then
    test -f "$available" && test ! -L "$available"
    test "$(readlink "$enabled")" = "$available"
    test "$(head -n 1 "$available")" = '# Managed GraviQuest Open edX canonical ingress'
    check_tls
    exit
  fi

  temp=$(mktemp /etc/nginx/sites-available/.gravitas-openedx-graviquest.XXXXXXXX)
  installed=false
  trap '
    rc=$?
    rm -f -- "$temp"
    if [[ "$installed" == true ]]; then
      rm -f -- "$enabled" "$available"
      nginx -t && systemctl reload nginx || rc=1
    fi
    exit "$rc"
  ' EXIT
  cat > "$temp" <<'NGINX'
# Managed GraviQuest Open edX canonical ingress
server {
    listen 80;
    listen [::]:80;
    server_name learn.graviquest.com studio.graviquest.com apps.learn.graviquest.com;

    location / {
        return 301 https://$host$request_uri;
    }
}
NGINX
  chmod 0644 "$temp"
  mv -T -- "$temp" "$available"
  installed=true
  ln -s -- "$available" "$enabled"
  nginx -t
  systemctl reload nginx

  certbot certonly --nginx --non-interactive --keep-until-expiring --cert-name gravitas-openedx \
    -d learn.graviquest.com -d studio.graviquest.com -d apps.learn.graviquest.com
  test -s "$cert/fullchain.pem"
  test -s "$cert/privkey.pem"

  cp --preserve=mode "$available" "$temp"
  cat >> "$temp" <<'NGINX'

server {
    listen 443 ssl;
    listen [::]:443 ssl;
    server_name learn.graviquest.com studio.graviquest.com apps.learn.graviquest.com;

    ssl_certificate /etc/letsencrypt/live/gravitas-openedx/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/gravitas-openedx/privkey.pem;
    ssl_protocols TLSv1.2 TLSv1.3;

    client_max_body_size 500m;
    proxy_read_timeout 300s;
    proxy_send_timeout 300s;

    location / {
        proxy_pass http://127.0.0.1:8181;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-Port $server_port;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
    }
}
NGINX
  mv -T -- "$temp" "$available"
  nginx -t
  systemctl reload nginx
  # The reload returns after signalling the master, before its new workers are ready.
  deadline=$((SECONDS + 15))
  until check_tls 2>/dev/null; do
    if (( SECONDS >= deadline )); then
      check_tls
      break
    fi
    sleep 1
  done
  test "$legacy_sha" = "$(sha256sum "$site")"
  installed=false
)

nginx -t
repair_tls
echo 'Open edX TLS verified on the existing Nginx ingress.'
# Only this new synthetic author may be created. Preserve any existing eligible
# account and never send the password through argv, SSH output, or Actions logs.
flock -n /run/lock/gravitas-workspace-staging.lock python3 - <<'PY'
import json
import os
import re
import secrets
import stat
import subprocess
from pathlib import Path

path = Path('/etc/gravitas-workspace-staging/openedx-qa-author.json')
username = 'graviquest_qa_author'
command = ['/opt/gravitas-tutor/bin/tutor', '--root=/var/lib/openedx/tutor', 'local',
           'dc', 'exec', '-T', 'cms', './manage.py', 'cms', 'shell',
           '-c', 'import sys; exec(sys.stdin.read())']
cms = """
from django.contrib.auth import get_user_model
from django.db import transaction
from common.djangoapps.student.models import CourseAccessRole
from common.djangoapps.student.roles import get_authz_compat_course_access_roles_for_user

if not __debug__:
    raise SystemExit('QA author safeguards require assertions.')

User = get_user_model()
with transaction.atomic():
    user = User.objects.select_for_update().filter(username=config['username']).first()
    if user is None and config.get('password'):
        user = User.objects.create_user(
            username=config['username'], email=config['username'] + '@example.test',
            password=config['password'],
        )
    if user is None:
        print('qa_author_missing')
    else:
        assert user.is_active and not (user.is_staff or user.is_superuser)
        assert not (user.groups.exists() or user.user_permissions.exists())
        roles = list(CourseAccessRole.objects.filter(user=user)) + list(get_authz_compat_course_access_roles_for_user(user))
        assert all(
            str(role.course_id).startswith('course-v1:GraviQuestStaging+')
            and role.role in {'staff', 'instructor'}
            for role in roles
        )
        print('qa_author_eligible')
"""

def run(password=None):
    config = {'username': username, 'password': password}
    result = subprocess.run(command, input=f'config = {config!r}\n' + cms,
                            capture_output=True, text=True, timeout=90)
    markers = set(result.stdout.splitlines()) & {'qa_author_missing', 'qa_author_eligible'}
    if result.returncode or len(markers) != 1:
        raise SystemExit('The CMS could not verify the dedicated non-admin QA author and its course roles.')
    return markers.pop()

if run() == 'qa_author_missing':
    if path.exists() or path.is_symlink():
        info = path.lstat()
        if info.st_uid != 0 or not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600:
            raise SystemExit('The QA author credential receipt is not a root-only regular file.')
        receipt = json.loads(path.read_text())
        if receipt.get('username') != username or not re.fullmatch(r'[a-f0-9]{64}', receipt.get('password', '')):
            raise SystemExit('The QA author credential receipt has an unexpected format.')
    else:
        receipt = {'username': username, 'password': secrets.token_hex(32)}
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'w') as stream:
            json.dump(receipt, stream)
            stream.flush()
            os.fsync(stream.fileno())
    if run(receipt['password']) != 'qa_author_eligible':
        raise SystemExit('The dedicated QA author was not created.')
print('Dedicated non-admin staging QA author verified.')
PY
python3 ops/staging/shared_openedx.py --qa-author graviquest_qa_author --run QA20261216
flock -n /run/lock/gravitas-workspace-staging.lock \
  install -o root -g root -m 0644 ops/staging/site_config.py /usr/local/lib/gravitas-staging/site_config.py
echo 'Scoped staging OAuth, private QA course, and upload renderer are ready.'
