"""Activate the existing Production Nextcloud provider after a reviewed Core deploy."""
import fcntl
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ENV = Path('/etc/gravitas/backend.env')
MARKER = Path('/etc/gravitas/last-successful-deploy-sha')
SERVICE = 'gravitas-backend.service'
ISSUER = 'https://graviquest.com/api/oidc'
CLOUD = 'https://cloud.graviquest.com'
END = ISSUER + '/end-session/'
FLAG = b'GQ_PRODUCTION_NEXTCLOUD_OIDC_LOGOUT_ENABLED'
TARGET = (True, END, CLOUD + '/')


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def run(*args):
    result = subprocess.run(args, text=True, capture_output=True, timeout=90)
    require(result.returncode == 0, 'Production check failed: ' + args[0])
    return result.stdout.strip()


def occ(*args):
    return run('docker', 'exec', '-u', 'www-data', 'gravitas-nextcloud', 'php', 'occ', *args)


def provider():
    row = json.loads(occ('user_oidc:provider', 'gravitas', '--output=json'))
    require(row.get('identifier') == 'gravitas' and row.get('clientId') == 'gravitas-nextcloud'
            and row.get('discoveryEndpoint') == ISSUER + '/.well-known/openid-configuration',
            'Unexpected Nextcloud registration')
    hint = row['settings'].get('sendIdTokenHint', False)
    require(isinstance(hint, bool), 'Unknown hint setting')
    return (hint, row.get('endSessionEndpoint') or '', row.get('postLogoutUri') or '')


def configure(options):
    hint, endpoint, target = options
    occ('user_oidc:provider', 'gravitas', '--send-id-token-hint=' + str(int(hint)),
        '--endsessionendpointuri=' + endpoint, '--postlogouturi=' + target)
    require(provider() == options, 'Nextcloud logout settings did not persist')


def get(url):
    return json.loads(run('curl', '-fsS', '--max-time', '6', '--retry', '6', '--retry-delay', '1',
                          '--retry-connrefused', url))


def healthy():
    health = get('https://graviquest.com/api/health/')
    cloud = get(CLOUD + '/status.php')
    require(health.get('status') == health.get('database') == 'ok' and cloud.get('installed')
            and cloud.get('maintenance') is False, 'Core or Nextcloud unavailable')


def install_env(data, group):
    with tempfile.NamedTemporaryFile(dir=ENV.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            os.fchown(handle.fileno(), 0, group)
            os.fchmod(handle.fileno(), 0o640)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
            os.replace(temp, ENV)
        finally:
            temp.unlink(missing_ok=True)
    run('systemctl', 'restart', SERVICE)


def activate(revision):
    require(re.fullmatch('[a-f0-9]{40}', revision) and MARKER.read_text().strip() == revision,
            'Deploy the reviewed main revision first')
    require(run('systemctl', 'show', SERVICE, '-p', 'WorkingDirectory', '--value') == '/opt/gravitas-backend',
            'Unexpected Core service')
    run('systemctl', 'is-active', '--quiet', 'graviquest-forum-logouts.timer')
    require(Path('/opt/gravitas-backend/core/nextcloud_oidc_logout.py').is_file(), 'Core logout code missing')
    require(ENV.is_file() and not ENV.is_symlink() and ENV.stat().st_uid == 0
            and ENV.stat().st_mode & 0o7777 == 0o640, 'Unexpected Core environment')
    group = ENV.stat().st_gid
    original = ENV.read_bytes()
    require(not any(line.strip().startswith(FLAG) for line in original.splitlines()),
            'Existing logout configuration requires review')
    previous = provider()
    require(previous[1] in ('', END) and previous[2] in ('', CLOUD + '/'),
            'Custom logout URLs require review')
    options = occ('user_oidc:provider', '--help')
    require(all(key in options for key in ('--send-id-token-hint', '--endsessionendpointuri', '--postlogouturi')),
            'Installed Nextcloud provider lacks logout settings')
    single_logout = occ('config:system:get', 'user_oidc', 'single_logout', '--default-value=true')
    require(single_logout in ('true', '1'),
            'Single logout disabled')
    healthy()
    require(ENV.read_bytes() == original and MARKER.read_text().strip() == revision,
            'Release changed during preflight')
    updated = original.rstrip(b'\n') + b'\n' + FLAG + b'=1\n'
    provider_changed = False
    try:
        install_env(updated, group)
        discovery = get(ISSUER + '/.well-known/openid-configuration')
        require(discovery.get('issuer') == ISSUER and discovery.get('end_session_endpoint') == END
                and discovery.get('backchannel_logout_session_supported') is True, 'Logout discovery inactive')
        provider_changed = True
        configure(TARGET)
        healthy()
    except BaseException:
        try:
            if provider_changed:
                configure(previous)
        finally:
            current = ENV.read_bytes()
            require(current in (original, updated), 'Concurrent environment change, operator review required')
            if current == updated:
                install_env(original, group)
            healthy()
        raise
    print('Production Nextcloud logout configured and verified for', revision)


if __name__ == '__main__':
    os.umask(0o077)
    require(os.geteuid() == 0, 'Protected maintenance account required')
    with open('/run/lock/gravitas-nextcloud-logout.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        activate(sys.argv[1])
