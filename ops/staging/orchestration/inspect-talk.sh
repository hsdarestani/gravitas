#!/usr/bin/env bash
# Called only by the existing owner-reviewed shared-host installer.
set -Eeuo pipefail
umask 077
# Parse the complete SSH input before invoking tools that can consume stdin.
inspect_talk() {
trap 'echo "Staging inspection failed at line $LINENO" >&2' ERR
live=2ead50d656c1de07f38f5dba4ef30909f6f657aa
live_run=53267152700
test "$(id -u)" = 0
service=gravitas-workspace-staging
operator=/usr/local/lib/gravitas-staging
config=/etc/$service
state=/var/lib/$service
base=/opt/$service
previous=$base/releases/$live/source
unit=/etc/systemd/system/$service.service
for dir in "$operator" "$config" "$base"; do
  test "$(realpath "$dir")" = "$dir"
  test "$(stat -c %u "$dir")" = 0
  perm=$(stat -c %a "$dir")
  (( (8#$perm & 0022) == 0 ))
done
exec 9>/run/lock/gravitas-workspace-staging.lock
flock -w 30 9
test "$(systemctl show "$service" -p WorkingDirectory --value)" = "$previous/backend"
test "$(systemctl show "$service" -p User --value)" = gq-workspace-stage
test "$(git -C "$previous" rev-parse HEAD)" = "$live"
test "$(readlink -f "$base/public-current")" = "$previous"
test ! -L "$config/qa-hold" && test ! -e "$config/qa-hold" || { echo qa_hold_active; exit 1; }
marker=$config/qa-release
test ! -L "$marker" && test ! -e "$marker" || exit 1
systemctl is-active --quiet "$service"
python3 -I - "$config/deployments/$live.json" "$config/deployments/run-$live_run.json" "$state/release.json" "$live" "$live_run" <<'PY'
import json, sys
from pathlib import Path
live, run = sys.argv[-2:]
receipts = []
for name in sys.argv[1:-2]:
    f = Path(name)
    if f.resolve() != f or not f.is_file() or f.stat().st_uid or f.stat().st_mode & 0o022:
        raise SystemExit('Unsafe receipt')
    d = json.loads(f.read_text())
    receipts.append(d)
    if (d['status'], d['revision'], str(d['run_id']), d['ref'], d['operation']) != (
            'healthy', live, run, 'release/consolidated-staging', 'deploy'):
        raise SystemExit('Stale healthy receipt')
if any(r != receipts[0] for r in receipts):
    raise SystemExit('Conflicting Staging receipts')
print('verified_staging_receipts=' + run)
PY
runtime=$(sed -n 's|^ExecStart=\(/opt/gravitas-workspace-staging/releases/[0-9a-f]\{40\}/venv\)/bin/gunicorn .*|\1|p' "$unit")
[[ "$runtime" =~ ^/opt/gravitas-workspace-staging/releases/[0-9a-f]{40}/venv$ ]]
cloud=$service-nextcloud
test "$(docker inspect --format '{{range .Mounts}}{{if eq .Destination "/var/www/html"}}{{.Source}}{{end}}{{end}}' "$cloud")" = "$state/nextcloud"
test "$(realpath "$state/nextcloud")" = "$state/nextcloud"
test "$(docker port "$cloud" 80/tcp)" = 127.0.0.1:18081
occ() { docker exec -u www-data "$cloud" php occ "$@" 2>/dev/null; }
occ status --output=json | python3 -I -c '
import json, re, sys
d = json.load(sys.stdin)
if not (d["installed"] and not d["maintenance"] and not d["needsDbUpgrade"]
        and re.fullmatch(r"[0-9.]+", d["version"])):
    sys.exit("Nextcloud not ready")
print("nextcloud_version=" + d["version"])'
occ app:list --output=json | python3 -I -c '
import json, re, sys
d = json.load(sys.stdin)
state = next((k for k in ("enabled","disabled") if "spreed" in d.get(k, {})), "absent")
v = str(d.get(state, {}).get("spreed", "")) if isinstance(d.get(state), dict) else ""
print("spreed_state=" + state, "spreed_version=" + (v if re.fullmatch(r"[0-9]+[.][0-9.]+(?:[-+][A-Za-z0-9.-]+)?", v) else "unknown"))'
if installed=$(occ config:app:get spreed installed_version) && [[ "$installed" =~ ^[0-9]+[.][0-9.]+$ ]]; then
  echo "spreed_installed_version=$installed"
fi
# Print only registered API route templates relevant to Studio. Never call write routes.
if ! occ router:list spreed --ocs | python3 -I -c '
import re, sys
found = set()
for line in sys.stdin:
    match = re.search(r"/apps/spreed/api/(v[0-9]+|\{[^}]+\})/(room|chat)(/[a-zA-Z0-9_{}?/-]*)?", line)
    if match and (match[3] or "").rstrip("/") in ("", "/{token}", "/{token}/participants", "/{token}/read"):
        methods = sorted(set(re.findall(r"\b(?:POST|GET|PUT|DELETE|PATCH)\b", line)))
        found.add(" ".join(methods + [match[0]]))
for route in sorted(found):
    print("registered_route=" + route)
if not found:
    print("no_matching_route_templates")'; then
  echo 'route_inventory_unavailable'
fi
stage_python() {
  systemd-run --quiet --wait --pipe --collect -p User=gq-workspace-stage \
    -p "EnvironmentFile=$config/application.env" -p "WorkingDirectory=$previous/backend" \
    -p "Environment=PYTHONPATH=$previous/backend" -p Environment=PGOPTIONS=-cdefault_transaction_read_only=on -p MemoryMax=512M -p CPUQuota=75% \
    -p NoNewPrivileges=yes -p ProtectSystem=strict -p PrivateTmp=yes "$runtime/bin/python" "$@"
}
stage_python -B - "$1" "$2" <<'PYTHON' 2>/dev/null
import sys
import contextlib
import hashlib
import json
import logging
import re
from types import SimpleNamespace
from urllib.parse import urlsplit

import django
from django.conf import settings
from django.db import connection, transaction

out = sys.stdout

def emit(**data):
    print(json.dumps(data, sort_keys=True), file=out, flush=True)

def get(identity, label, endpoint, **params):
    from core import cloud
    try:
        response = cloud._request(
            'GET', settings.NEXTCLOUD_INTERNAL_URL + '/ocs/v2.php/' + endpoint,
            auth=cloud._auth(identity) if identity is not None else (), expected=range(100, 600), allow_redirects=False,
            headers={'OCS-APIRequest': 'true', 'Accept': 'application/json'},
            params={'format': 'json', **params})
    except Exception:
        emit(probe=label, result='transport_or_identity_error')
        return None
    status = response.status_code
    try:
        ocs = response.json()['ocs']
        code = int(ocs['meta']['statuscode'])
        data = ocs['data']
    except (ValueError, KeyError, TypeError):
        emit(probe=label, http=status, shape='non_ocs' if response.content else 'empty')
        return None
    emit(probe=label, http=status, ocs=code if 0 <= code <= 999 else None,
         shape=type(data).__name__, empty=not bool(data))
    return data if status == 200 and code in (100, 200) else None

def inspect():
    django.setup()
    from core.models import NextcloudIdentity
    from core.task_board_api import _readonly_task_workspace
    db = connection.settings_dict
    internal = urlsplit(settings.NEXTCLOUD_INTERNAL_URL)
    if not (settings.GRAVIQUEST_STAGING and settings.WORKSPACE_STUDIO_ENABLED
            and settings.PUBLIC_BASE_URL == 'https://staging.graviquest.com'
            and (db['NAME'], db['HOST'], str(db['PORT'])) == ('gravitas_workspace_staging', '127.0.0.1', '15432')
            and internal.scheme == 'http' and internal.netloc == '127.0.0.1:18081'
            and internal.path in ('', '/nextcloud') and not internal.query and not internal.fragment
            and settings.NEXTCLOUD_PUBLIC_URL in ('https://staging.graviquest.com/nextcloud', 'https://cloud-staging.graviquest.com')):
        raise RuntimeError('target')
    # Baseline requests use the same OCS headers and loopback target, without a user.
    get(None, 'anonymous/capabilities', 'cloud/capabilities')
    get(None, 'anonymous/v4/room', 'apps/spreed/api/v4/room', limit=100)
    run, pair = sys.argv[1:]
    selectors = pair.split(',')
    if len(selectors) != 2 or len(set(selectors)) != 2 or 'missing' in selectors:
        emit(qa='missing_or_duplicate_protected_selectors')
        return False
    accounts = {}
    with transaction.atomic():
        with connection.cursor() as cur:
            cur.execute('SET TRANSACTION READ ONLY')
        qs = NextcloudIdentity.objects.filter(user__is_active=True,
            user__email__istartswith='workspace-staging-qa-', user__email__iendswith='@example.test').select_related('user')
        for identity in qs:
            email = identity.user.email.strip().lower()
            key = hashlib.sha256((run + ':' + email).encode()).hexdigest()
            if key not in selectors:
                continue
            workspace = _readonly_task_workspace(SimpleNamespace(user=identity.user, GET={}))
            if key in accounts or workspace is None or identity.username != f'gravitas-u-{identity.user_id}':
                emit(qa='access_or_mapping_mismatch')
                return False
            accounts[key] = (identity, workspace.pk)
    if len(accounts) != 2 or len({w for _, w in accounts.values()}) != 1:
        emit(qa='two_existing_mapped_core_accounts_required')
        return False
    users = [accounts[k][0] for k in selectors]
    api = 'apps/spreed/api/'
    verified = True
    for i, identity in enumerate(users):
        emit(qa=('owner', 'contributor')[i], auth='existing_studio_basic', mapping=True)
        me = get(identity, 'cloud/user', 'cloud/user')
        if not isinstance(me, dict) or me.get('id') != identity.username:
            emit(authenticated_identity=False)
            verified = False
            continue
        emit(authenticated_identity=True)
        cap = get(identity, 'capabilities', 'cloud/capabilities')
        caps = cap.get('capabilities', {}) if isinstance(cap, dict) else {}
        talk = caps.get('spreed') if isinstance(caps, dict) else None
        features = talk.get('features', []) if isinstance(talk, dict) else []
        emit(spreed_capability=isinstance(talk, dict), features=sorted(set(features or []) & {
            'chat', 'chat-read-marker', 'chat-read-status', 'read-only-rooms', 'conversation-v4',
            'conversation-v3', 'conversation-v2', 'listable-rooms', 'chat-reference-id', 'user-status'}))
        rooms = get(identity, 'v4/room', api + 'v4/room', limit=100)
        if not isinstance(rooms, list):
            continue
        # Only the existing direct QA pair is eligible, never other rooms.
        dm = next((r for r in rooms if isinstance(r, dict) and str(r.get('type')) == '1'
                   and r.get('name') == users[1-i].username), None)
        token = dm.get('token') if dm else None
        if not isinstance(token, str) or not re.fullmatch('[a-zA-Z0-9_-]+', token):
            emit(existing_qa_pair=False)
            continue
        emit(existing_qa_pair=True, marker_field='lastReadMessage' in dm, unread_field='unreadMessages' in dm)
        get(identity, 'v4/room/{token}/participants', api + 'v4/room/' + token + '/participants', includeStatus='false')
        get(identity, 'v1/chat/{token}', api + 'v1/chat/' + token,
            lookIntoFuture=0, limit=1, setReadMarker=0, noStatusUpdate=1)
    return verified

logging.disable(logging.CRITICAL)
try:
    with contextlib.redirect_stdout(open('/dev/null', 'w')):
        ok = inspect()
except Exception as exc:
    emit(inspection='failed', reason=type(exc).__name__)
    ok = False
sys.exit(0 if ok else 1)
PYTHON
test "$(systemctl show "$service" -p WorkingDirectory --value)" = "$previous/backend"
echo "staging_talk_inspected=$live"
}
inspect_talk "$@"
