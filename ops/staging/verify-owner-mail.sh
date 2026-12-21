#!/usr/bin/env bash
# One protected delivery. No write permission on the application database.
set -Eeuo pipefail
umask 077
service=gravitas-workspace-staging
cfg=/etc/$service
rev=5db27cf80ee95c6776cac9fdf5e75749cc6f6b4e
source=/opt/$service/releases/$rev/source
test "$(id -u)" = 0
test "$(cat "$cfg/created-by")" = "$service"
test "$(systemctl show "$service" -p User --value)" = gq-workspace-stage
test "$(systemctl show "$service" -p WorkingDirectory --value)" = "$source/backend"
test "$(git -C "$source" rev-parse HEAD)" = "$rev"
test -z "$(git -C "$source" status --porcelain --untracked-files=no)"
exec 9<"/run/lock/$service.lock"
flock -sn 9
echo 'd33e468c38c99d3f31134a2580126716e3e0a0b0365df7fd3d1931745c4cce0c  /usr/local/lib/gravitas-staging/check_target.py' | sha256sum --check --status
runtime=$(sed -n 's|^ExecStart=\(/opt/gravitas-workspace-staging/releases/[0-9a-f]\{40\}/venv\)/bin/gunicorn --bind 127\.0\.0\.1:18000 .*|\1|p' "/etc/systemd/system/$service.service")
[[ "$runtime" =~ ^/opt/gravitas-workspace-staging/releases/[0-9a-f]{40}/venv$ ]]
# Check only the scoped file, never the isolated or production credentials.
python3 - <<'SCOPE'
from pathlib import Path
import re, stat
p=Path('/etc/gravitas-workspace-staging/shared-test-forum.env')
if p.is_symlink() or not p.is_file():
    print('shared-test-forum.env unavailable or symlink')
elif p.stat().st_uid or stat.S_IMODE(p.stat().st_mode)!=0o600:
    print('shared-test-forum.env requires root ownership and mode 0600')
else:
    data=dict(row.split('=',1) for row in p.read_text().splitlines() if '=' in row)
    keys=('GQ_SHARED_TEST_FORUM_KEY','GQ_SHARED_TEST_FORUM_WEBHOOK','GQ_SHARED_TEST_CATEGORIES','GQ_SHARED_TEST_FORUM_ENABLED')
    print('Missing protected Forum fields:',[k for k in keys if not data.get(k)])
    print('Essay category bound:',any(re.fullmatch('2/essay=[1-9][0-9]{0,8}',x) for x in data.get(keys[2],'').split()))
SCOPE
# Use a read-only Django process. Only the owner address digest enters this process.
[[ "$1" =~ ^[0-9a-f]{64}$ ]]
systemd-run --quiet --wait --pipe --collect -p User=gq-workspace-stage \
  -p "EnvironmentFile=$cfg/application.env" -p "WorkingDirectory=$source/backend" \
  -p ProtectSystem=strict -p MemoryMax=512M -p CPUQuota=75% \
  "$runtime/bin/python" -B - "$1" <<'MAIL'
import hashlib,sys,os,re,smtplib
os.environ['PGOPTIONS']='-c default_transaction_read_only=on -c statement_timeout=6000'
sys.path.insert(0,'.')
exec(open('/usr/local/lib/gravitas-staging/check_target.py').read())
from django.db import connection,transaction
from django.conf import settings
from django.core.validators import validate_email
from django.core.mail import EmailMessage
from django.core.mail.backends.smtp import EmailBackend
from core.email_verification import is_email_verified,_verification_link
from core.models import Comment
from core.annotation_forum_models import AnnotationForumEvent,AnnotationForumPost

def target(item,event,owner_digest):
    email=(item.author.email or '').strip().lower()
    fingerprint=chr(0).join((item.author.first_name or item.author.get_username(),item.anchor.get('quote',''),item.body))
    if hashlib.sha256(fingerprint.encode()).hexdigest()!='277f35348762b998ede1e6dd5317a207056b15e787c31016d6b77f41739dae32':
        raise SystemExit('Reported publication changed')
    if not (item.author.is_active and item.anchor.get('level')=='researcher' and event.attempts==15
            and event.error=='website_author_unavailable' and event.finished_at and not event.lease_until
            and not event.publication_started_at and event.payload.get('id')==11):
        raise SystemExit('Event 117 is no longer eligible')
    if not email or hashlib.sha256(email.encode()).hexdigest()!=owner_digest:
        raise SystemExit('Author mailbox does not match WORKSPACE_STAGING_OWNER_EMAIL. No mail sent.')
    validate_email(email)
    if email.split('@')[-1] in ('example.com','example.net','example.org') or email.endswith(('.invalid','.test','.localhost')):
        raise SystemExit('The configured owner address is a reserved test address')
    return email

with transaction.atomic():
    with connection.cursor() as c:
        c.execute('SET TRANSACTION READ ONLY')
    item=Comment.objects.select_related('author').get(pk=11,parent=None,status='published',content_key='answer-that-looked-right-essay-1-annotations')
    event=AnnotationForumEvent.objects.get(pk=117,key='post:11')
    if AnnotationForumPost.objects.filter(comment_id=11).exists():
        raise SystemExit('Already mapped')
    email=target(item,event,sys.argv[1])
    if is_email_verified(item.author):
        print('Owner email already verified. No delivery needed.')
        sys.exit(0)
    link=_verification_link(item.author)
    if not re.fullmatch(r'https://staging\.graviquest\.com/api/auth/email-confirm/\?token=[A-Za-z0-9._%~-]+',link):
        raise SystemExit('Unexpected confirmation URL')
    transaction.set_rollback(True)
# No global backend change. Require a dedicated sender on the existing SMTP service.
import json,base64
provided=json.loads(base64.b64decode('REPLACE_STAGING_MAIL_PAIR'))
if any(provided):
    if not all(provided):
        raise SystemExit('Incomplete staging SMTP secret pair')
    os.environ['GQ_STAGING_SMTP_USER'],os.environ['GQ_STAGING_SMTP_PASSWORD']=provided
sender=os.getenv('GQ_STAGING_SMTP_USER','')
password=os.getenv('GQ_STAGING_SMTP_PASSWORD','')
if not sender or not password:
    raise SystemExit('Missing staging SMTP configuration: '+', '.join(k for k in ('GQ_STAGING_SMTP_USER','GQ_STAGING_SMTP_PASSWORD') if not os.getenv(k)))
validate_email(sender)
try:
    connection=EmailBackend(host='smtp.strato.de',port=465,use_ssl=True,use_tls=False,
                            username=sender,password=password,timeout=20,fail_silently=False)
    sent=EmailMessage('Confirm your GraviQuest staging email',
        'Open this link within 48 hours to confirm your GraviQuest staging account for the private Forum test.\n\n'+link+
        '\n\nIf you did not request verification, ignore this message.',sender,[email],connection=connection).send()
except smtplib.SMTPResponseException as exc:
    raise SystemExit('Staging SMTP rejected delivery: '+str(exc.smtp_code)) from None
except Exception as exc:
    raise SystemExit('Staging SMTP failed: '+type(exc).__name__) from None
if sent!=1:
    raise SystemExit('SMTP delivery unconfirmed')
print('SMTP accepted one verification email. Mailbox confirmation still required.')
MAIL
