"""Short-lived server-to-server references for staging-hosted Copy Studio.

The browser keeps its staging session while production is changed by the
staging backend. Production never accepts the browser's claim about who is
signed in: it asks staging to resolve the signed reference, then maps that
identity to a production account and checks production Core Admin access and
all copy, conflict and confirmation rules again. No shared deployment secret
is introduced, and the browser never receives a production credential.
"""
from django.conf import settings
from django.core import signing
import requests


HEADER = 'X-Copy-Transfer'
SALT = 'copy-production-v1'
MAX_AGE = 300
MAX_BODY = 128_000


class TransferError(Exception):
    def __init__(self, error, status=502):
        super().__init__(error)
        self.error = error
        self.status = status


def staging_base():
    return getattr(settings, 'COPY_STAGING_URL', 'https://staging.graviquest.com').rstrip('/')


def production_base():
    return getattr(settings, 'COPY_PRODUCTION_URL', 'https://graviquest.com').rstrip('/')


def sign_transfer(claims):
    return signing.dumps(claims, salt=SALT, compress=True)


def load_transfer(token):
    try:
        if not isinstance(token, str) or not token or len(token) > 4096:
            raise ValueError('invalid_token')
        claims = signing.loads(token, salt=SALT, max_age=MAX_AGE)
        if not isinstance(claims, dict):
            raise ValueError('invalid_payload')
    except Exception as exc:
        raise TransferError('invalid_transfer', 403) from exc
    return claims


def _payload(response):
    if len(response.content) > MAX_BODY:
        raise ValueError('response_too_large')
    data = response.json()
    if not isinstance(data, dict):
        raise ValueError('invalid_response')
    return data


def verify_on_staging(token):
    try:
        response = requests.get(
            staging_base() + '/api/release-center/production-transfer/',
            headers={HEADER: token}, timeout=(3, 6), allow_redirects=False)
    except requests.RequestException as exc:
        raise TransferError('staging_unavailable', 502) from exc
    try:
        data = _payload(response)
    except (ValueError, TypeError) as exc:
        raise TransferError('invalid_transfer_response', 502) from exc
    if response.status_code != 200 or data.get('ok') is not True:
        error = data.get('error', 'invalid_transfer')
        if not isinstance(error, str):
            error = 'invalid_transfer'
        status = response.status_code if 400 <= response.status_code < 500 else 502
        raise TransferError(error, status)
    return data


def call_production(path, token, method='POST'):
    url = production_base() + path
    try:
        if method == 'GET':
            response = requests.get(url, headers={HEADER: token}, timeout=(5, 15), allow_redirects=False)
        else:
            response = requests.post(
                url, headers={HEADER: token}, json={}, timeout=(5, 15), allow_redirects=False)
    except requests.RequestException as exc:
        raise TransferError('production_unavailable', 502) from exc
    try:
        payload = _payload(response)
    except (ValueError, TypeError) as exc:
        raise TransferError('invalid_production_response', 502) from exc
    return payload, response.status_code
