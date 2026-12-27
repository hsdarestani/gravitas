"""Host-only Production LMS mail inspection and narrowly gated repair.

No messages, account writes, credential arguments or unrestricted log output.
Use the same Tutor production override and pinned project as activate-lms.
"""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from email.utils import parseaddr

PROJECT = 'gravitas_openedx_local'
ROOT = Path('/var/lib/openedx/tutor')
OVERRIDE = ROOT / 'env/local/docker-compose.prod.override.yml'
MAIL = Path('/etc/gravitas/edx-mail')
TARGET = '/openedx/gq-mail'
DC = ['/opt/gravitas-tutor/bin/tutor', '--root=' + str(ROOT), 'local', 'dc']
BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
MODULES = {'lms': 'gq_lms_settings', 'lms-worker': 'lms.envs.tutor.production'}
CORE = ['systemd-run', '--quiet', '--collect', '--wait', '--pipe',
        '-p', 'User=gravitas', '-p', 'EnvironmentFile=/etc/gravitas/backend.env',
        '-p', 'EnvironmentFile=/etc/gravitas/openedx.env',
        '-p', 'WorkingDirectory=/opt/gravitas-backend',
        '-p', 'Environment=DJANGO_SETTINGS_MODULE=gravitas_backend.settings',
        '/opt/gravitas-backend/.venv/bin/python', '-']

# Never transmit the verified address or effective configuration off the host.
OWNER = """
import django, json
django.setup()
from django.conf import settings as s
from django.contrib.auth import get_user_model
from core.openedx_sso import eligible, registration
owner = get_user_model().objects.get(pk=18)
if registration() and eligible(owner):
    mail = {k: getattr(s, k) for k in (
        'EMAIL_BACKEND', 'EMAIL_HOST', 'EMAIL_PORT', 'EMAIL_HOST_USER',
        'EMAIL_HOST_PASSWORD', 'EMAIL_USE_SSL', 'EMAIL_USE_TLS', 'DEFAULT_FROM_EMAIL')}
    if not repair:
        mail['EMAIL_HOST_PASSWORD'] = bool(mail['EMAIL_HOST_PASSWORD'])
    print('RESULT=' + json.dumps([owner.email.strip(), mail]))
"""
LEARNER = """
import json
from django.conf import settings as s
from django.contrib.auth import get_user_model
from social_django.models import UserSocialAuth
from common.djangoapps.student.models import Registration
if s.LMS_ROOT_URL != 'https://learn.graviquest.com' or s.SOCIAL_AUTH_OIDC_KEY != 'graviquest-openedx':
    raise RuntimeError('Unexpected site')
matches = list(get_user_model().objects.filter(email__iexact=address)[:2])
links = UserSocialAuth.objects.filter(provider='oidc', uid='gravitas:18')
flags = dict(linked=links.exists(), smtp=s.EMAIL_BACKEND=='django.core.mail.backends.smtp.EmailBackend',
             local_relay=s.EMAIL_HOST=='smtp', authenticated_mail=bool(s.EMAIL_HOST_USER),
             mail_password=bool(s.EMAIL_HOST_PASSWORD), ssl=bool(s.EMAIL_USE_SSL), tls=bool(s.EMAIL_USE_TLS))
state = 'missing' if not matches else 'ambiguous'
if len(matches) == 1:
    user = matches[0]
    state = ('inactive' if not user.is_active else 'privileged' if user.is_staff or user.is_superuser
             else 'password' if user.has_usable_password() else 'external')
    reg = Registration.objects.filter(user=user)
    flags.update(password=user.has_usable_password(), prior_login=user.last_login is not None,
                 pending=reg.filter(activation_timestamp__isnull=True).exists(),
                 activated=reg.filter(activation_timestamp__isnull=False).exists(),
                 privileged=user.is_staff or user.is_superuser,
                 same_account=links.filter(user=user).exists(),
                 other_binding=UserSocialAuth.objects.filter(provider='oidc',user=user).exclude(uid='gravitas:18').exists())
print('RESULT=' + json.dumps([state, flags]))
"""
BASE_FLAGS = {'linked', 'smtp', 'local_relay', 'authenticated_mail', 'mail_password', 'ssl', 'tls'}
USER_FLAGS = {'password', 'prior_login', 'pending', 'activated', 'privileged', 'same_account', 'other_binding'}


class Stop(Exception):
    """Only raise using a fixed, safe status."""


def require(ok, label):
    if not ok:
        raise Stop(label)


def run(*cmd, source=None, timeout=90, merge=False):
    p = subprocess.run(cmd, input=source, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT if merge else subprocess.PIPE,
                       text=True, errors='replace', timeout=timeout)
    require(p.returncode == 0, 'Private subprocess failed')
    return p.stdout.strip()


def query(cmd, source):
    rows = [s[7:] for s in run(*cmd, source=source).splitlines() if s.startswith('RESULT=')]
    require(len(rows) == 1, 'Expected one private result')
    return json.loads(rows[0])


def container(service):
    value = run('docker', 'ps', '--filter', 'label=com.docker.compose.project=' + PROJECT,
                '--filter', 'label=com.docker.compose.service=' + service, '--format', '{{.ID}}')
    require(re.fullmatch('[a-f0-9]{12,64}', value), 'Expected one live Tutor service')
    return value


def shell(cid, source):
    return query(['docker', 'exec', '-i', cid, './manage.py', 'lms', 'shell', '-c',
                  'import sys;exec(sys.stdin.read())'], source)


def learner(address):
    state, flags = shell(container('lms'), 'address=' + repr(address) + '\n' + LEARNER)
    require(state in ('missing', 'ambiguous', 'inactive', 'privileged', 'password', 'external'),
            'Unexpected learner status')
    keys = BASE_FLAGS if state in ('missing', 'ambiguous') else BASE_FLAGS | USER_FLAGS
    require(isinstance(flags, dict) and set(flags) == keys and all(type(v) is bool for v in flags.values()),
            'Unexpected learner flags')
    print('Learner:', state, json.dumps(flags, sort_keys=True), flush=True)
    return state, flags


def rejection(logs, address):
    # Exim puts the envelope recipient immediately after **. Do not match
    # quoted addresses in remote responses, senders, or substrings.
    failed = re.compile(r'\s\*\*\s+<?' + re.escape(address) + r'>?(?=\s|:|$)', re.I)
    latest = None
    for line in logs.splitlines():
        match = failed.search(line)
        if not match:
            continue
        reply = line[match.end():].lower()
        status = re.search(r'(?<![\d.])(5\d\d)[- ]+(5\.\d{1,3}\.\d{1,3})(?!\d)', reply)
        if not status:
            latest = ('unknown', 'unknown', [])
            continue
        reasons = [name for name, pattern in (
            ('spf', r'\bspf\b'), ('dkim', r'\bdkim\b'), ('dmarc', r'\bdmarc\b'),
            ('unauthenticated', r'unauthenticated|authenticate (?:their|your) (?:mail|email)'),
            ('reverse_dns', r'\bptr\b|reverse dns'), ('ip_policy', r'sending ip|ip address|blocklist|not authorized to send|not permitted to send'),
            ('alignment', r'not aligned|alignment'), ('sender', r'sender address rejected|sender denied'),
            ('relay', r'relay access denied|relaying denied'), ('tls', r'starttls|tls required'),
        ) if re.search(pattern, reply)]
        latest = (*status.groups(), reasons)
    return latest


def mail_settings(mail):
    require(set(mail) == {'EMAIL_BACKEND', 'EMAIL_HOST', 'EMAIL_PORT', 'EMAIL_HOST_USER',
                           'EMAIL_HOST_PASSWORD', 'EMAIL_USE_SSL', 'EMAIL_USE_TLS', 'DEFAULT_FROM_EMAIL'},
            'Unexpected Core mail settings')
    missing = [k for k in ('EMAIL_HOST', 'EMAIL_PORT', 'EMAIL_HOST_USER',
                            'EMAIL_HOST_PASSWORD', 'DEFAULT_FROM_EMAIL') if not mail.get(k)]
    if missing:
        raise Stop('Core configuration missing ' + ', '.join(missing))
    require(mail['EMAIL_BACKEND'] == BACKEND, 'Core SMTP backend required')
    require(mail['EMAIL_HOST'] == 'smtp.strato.de', 'Review nonstandard Core provider')
    require((mail['EMAIL_PORT'], mail['EMAIL_USE_SSL'], mail['EMAIL_USE_TLS']) in
            [(465, True, False), (587, False, True)], 'Review Core TLS settings')
    sender = parseaddr(mail['DEFAULT_FROM_EMAIL'])[1]
    require(re.fullmatch(r'[^@\s<>]+@[^@\s<>]+', sender) and
            sender.casefold() == mail['EMAIL_HOST_USER'].casefold(), 'Review Core sender alignment')
    return dict(mail, DEFAULT_FROM_EMAIL=sender, SERVER_EMAIL=sender, CONTACT_EMAIL=sender)


def permitted(state, flags, event):
    require(state == 'inactive' and all(flags[k] for k in ('pending', 'password', 'prior_login', 'smtp', 'local_relay'))
            and not any(flags[k] for k in ('activated', 'privileged', 'linked', 'other_binding', 'same_account',
                                            'authenticated_mail', 'mail_password')), 'Learner or relay state changed')
    require(event and event[1].startswith('5.7.') and event[2], 'No classified owner sender rejection')


# Test the envelope over verified TLS from the live service network. No
# recipient or message data is submitted. Suppress every server response.
PROBE = """
import json, smtplib, ssl
from django.conf import settings as s
def check():
    if s.LMS_ROOT_URL != 'https://learn.graviquest.com':
        return 'site'
    if installed and any(getattr(s, k, None) != v for k, v in mail.items()):
        return 'settings'
    ctx = ssl.create_default_context()
    host, port = mail['EMAIL_HOST'], mail['EMAIL_PORT']
    try:
        if mail['EMAIL_USE_SSL']:
            conn = smtplib.SMTP_SSL(host, port, timeout=12, context=ctx)
        else:
            conn = smtplib.SMTP(host, port, timeout=12)
        with conn:
            if mail['EMAIL_USE_TLS']:
                conn.starttls(context=ctx)
            conn.login(mail['EMAIL_HOST_USER'], mail['EMAIL_HOST_PASSWORD'])
            code, _ = conn.mail(mail['DEFAULT_FROM_EMAIL'])
            conn.rset()
            return 'ok' if code == 250 else 'sender'
    except smtplib.SMTPAuthenticationError:
        return 'authentication'
    except ssl.SSLError:
        return 'tls'
    except (OSError, smtplib.SMTPException):
        return 'connection'
print('RESULT=' + json.dumps(check()))
"""


def probe(service, mail, installed):
    source = 'mail=' + repr(mail) + '\ninstalled=' + repr(installed) + '\n' + PROBE
    result = shell(container(service), source)
    require(result in ('site', 'settings', 'sender', 'authentication', 'tls', 'connection', 'ok'),
            'Unexpected probe response')
    require(result == 'ok', 'SMTP probe failed at ' + result)
    print(service, 'authenticated sender accepted, no message submitted', flush=True)


def atomic(path, data, uid=0):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        try:
            os.fchmod(f.fileno(), 0o400 if uid else 0o600)
            os.fchown(f.fileno(), uid, 0)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)


def healthy():
    for _ in range(40):
        try:
            for origin in ('learn', 'studio'):
                run('curl', '-fsS', '--max-time', '4', 'https://' + origin + '.graviquest.com/heartbeat')
            return
        except Stop:
            time.sleep(2)
    raise Stop('Tutor availability check failed')


def update():
    run(*DC, 'up', '-d', '--no-deps', '--no-build', '--pull', 'never', *MODULES, timeout=180)
    healthy()


def proposed(original, paths):
    config = json.loads(original)
    services = config['services']
    require(set(services) == {'lms'} and
            services['lms']['environment']['DJANGO_SETTINGS_MODULE'] == MODULES['lms'] and
            services['lms']['volumes'] == ['/etc/gravitas/edx-identity:/openedx/gq-identity:ro'],
            'Unexpected Tutor identity override')
    for name in MODULES:
        spec = services.setdefault(name, {})
        spec.setdefault('volumes', []).append(str(MAIL / 'settings') + ':' + TARGET + ':ro')
        spec.setdefault('environment', {}).update(
            DJANGO_SETTINGS_MODULE='gq_mail_' + name.replace('-', '_'),
            PYTHONPATH=TARGET + (':' + paths[name] if paths[name] else ''))
    return json.dumps(config).encode()


def trusted_override():
    return (OVERRIDE.is_file() and not OVERRIDE.is_symlink() and OVERRIDE.stat().st_uid == 0
            and OVERRIDE.stat().st_mode & 0o777 == 0o600)


def install(mail):
    require(not os.path.lexists(MAIL), 'Existing mail configuration requires review')
    require(trusted_override(), 'Unexpected override permissions')
    require(run(*DC[:2], 'config', 'printvalue', 'LOCAL_PROJECT_NAME') == PROJECT, 'Wrong Tutor project')
    original = OVERRIDE.read_bytes()
    cms = container('cms')
    paths, uids = {}, set()
    for name, module in MODULES.items():
        cid = container(name)
        env = dict(row.split('=', 1) for row in json.loads(
            run('docker', 'inspect', '--format', '{{json .Config.Env}}', cid)) if '=' in row)
        require(env.get('DJANGO_SETTINGS_MODULE') == module, 'Unexpected live settings module')
        paths[name] = env.get('PYTHONPATH', '')
        require(re.fullmatch('[A-Za-z0-9_./:-]*', paths[name]), 'Unexpected Python path')
        uids.add(int(run('docker', 'exec', cid, 'id', '-u')))
    require(len(uids) == 1 and min(uids) > 0, 'Expected one unprivileged runtime UID')
    uid = uids.pop()
    override = proposed(original, paths)
    healthy()
    probe('lms', mail, False)
    MAIL.mkdir(mode=0o700)
    changed = restart = False
    try:
        atomic(MAIL / 'original-override.json', original)
        directory = MAIL / 'settings'
        directory.mkdir(mode=0o755)
        os.chmod(directory, 0o755)  # root-only parent on host, read-only mount in LMS
        atomic(directory / 'mail.json', json.dumps(mail).encode(), uid)
        for name, module in MODULES.items():
            source = (f'from {module} import *\nimport json\n'
                      f'with open("{TARGET}/mail.json") as _mail:\n'
                      '    globals().update(json.load(_mail))\n')
            compile(source, 'settings', 'exec')
            atomic(directory / ('gq_mail_' + name.replace('-', '_') + '.py'), source.encode(), uid)
        require(OVERRIDE.read_bytes() == original, 'Override changed during preflight')
        atomic(OVERRIDE, override)
        changed = True
        raw = run(*DC, 'config', '--format', 'json')
        rendered = json.loads(raw[raw.index('{'):])['services']
        for name in MODULES:
            spec = rendered[name]
            require(spec['environment']['DJANGO_SETTINGS_MODULE'] == 'gq_mail_' + name.replace('-', '_')
                    and any(v.get('target') == TARGET and v.get('source') == str(directory)
                            and v.get('read_only') for v in spec['volumes']), 'Inactive mail override')
        restart = True
        update()
        require(container('cms') == cms, 'Unexpected CMS change')
        for name in MODULES:
            probe(name, mail, True)
        require(shell(container('lms'), """import json
from django.conf import settings
print('RESULT=' + json.dumps(settings.SOCIAL_AUTH_OIDC_KEY == 'graviquest-openedx'))
""") is True, 'LMS identity check failed')
    except BaseException:
        print('Mail preflight or activation failed. Restoring previous configuration.', flush=True)
        if changed:
            require(OVERRIDE.read_bytes() == override, 'Concurrent changes detected, manual review required')
            atomic(OVERRIDE, original)
        if restart:
            update()
        shutil.rmtree(MAIL)
        raise
    print('LMS and worker updated. CMS unchanged. Use native learner recovery.', flush=True)


def main(operation):
    require(operation in ('inspect-lms-owner', 'repair-lms-mail'), 'Unsupported operation')
    repair = operation == 'repair-lms-mail'
    address, mail = query(CORE, 'repair=' + repr(repair) + chr(10) + OWNER)
    require(isinstance(address, str) and re.fullmatch(r'[^@\s]+@[^@\s]+', address), 'Invalid verified address')
    state, flags = learner(address)
    event = None
    if flags['local_relay']:
        relay = container('smtp')
        logs = run('docker', 'logs', '--since', '48h', '--tail', '12000', relay, merge=True, timeout=30)
        event = rejection(logs, address)
        print('Latest owner relay failure (SMTP, enhanced, markers):', event or 'not found', flush=True)
    mail = mail_settings(mail)
    print('Core authenticated submission configured, TLS mode and sender aligned', flush=True)
    if repair:
        permitted(state, flags, event)
        install(mail)


if __name__ == '__main__':
    os.umask(0o077)
    try:
        main(sys.argv[1])
    except Stop as exc:
        sys.exit(str(exc))
    except BaseException:
        sys.exit('Protected mail operation failed, private output suppressed.')
