import base64
import hashlib
import secrets
import tempfile
from pathlib import PurePosixPath
from urllib.parse import quote, urlencode, urlparse
from xml.etree import ElementTree

import requests
import time
from cryptography.fernet import Fernet, InvalidToken
from django.contrib.auth import get_user_model
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction

from .models import NextcloudIdentity


class CloudError(Exception):
    pass


NC_PERMISSION_READ = 1
NC_PERMISSION_UPDATE = 2
NC_PERMISSION_CREATE = 4
NC_PERMISSION_DELETE = 8
NC_PERMISSION_SHARE = 16
NC_PERMISSION_ALL = 31
ROLE_PERMISSION_MAP = {
    'view': NC_PERMISSION_READ,
    'comment': NC_PERMISSION_READ,
    'edit': NC_PERMISSION_READ | NC_PERMISSION_UPDATE | NC_PERMISSION_CREATE | NC_PERMISSION_DELETE,
    'manage': NC_PERMISSION_ALL,
}


def _fernet():
    key = hashlib.sha256(settings.SECRET_KEY.encode('utf-8')).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def _encrypt(value):
    return _fernet().encrypt(value.encode('utf-8')).decode('ascii')


def _decrypt(value):
    try:
        return _fernet().decrypt(value.encode('ascii')).decode('utf-8')
    except InvalidToken as exc:
        raise CloudError('Stored cloud identity cannot be decrypted') from exc


def _admin_auth():
    username = settings.NEXTCLOUD_ADMIN_USER
    password = settings.NEXTCLOUD_ADMIN_PASSWORD
    if not username or not password:
        raise ImproperlyConfigured('Nextcloud service credentials are not configured')
    return username, password


def _request(method, url, *, auth, expected, **kwargs):
    headers = dict(kwargs.pop('headers', {}) or {})
    # DAV revisions must use one representation across GET and conditional
    # mutations. Compression changes the served ETag on the native endpoint.
    if '/remote.php/dav/' in urlparse(url).path:
        headers.setdefault('Accept-Encoding', 'identity')
    # Nextcloud is reached over loopback by Django, but its canonical hostname
    # is the public cloud subdomain. Supplying that Host avoids a redirect that
    # can strip Basic auth or change PUT/DELETE semantics on DAV requests.
    internal = settings.NEXTCLOUD_INTERNAL_URL
    if url.startswith(internal):
        public_host = urlparse(settings.NEXTCLOUD_PUBLIC_URL).netloc
        if public_host:
            headers.setdefault('Host', public_host)
            headers.setdefault('X-Forwarded-Proto', 'https')
    # Retrying a DAV conditional PUT/DELETE risks replaying an ambiguous
    # mutation. Only safe read methods can retry short transient outages.
    safe_read = str(method).upper() in {'GET', 'HEAD', 'PROPFIND'}
    attempts = 3 if safe_read else 1
    for attempt in range(attempts):
        try:
            response = requests.request(
                method,
                url,
                auth=auth,
                timeout=(settings.NEXTCLOUD_CONNECT_TIMEOUT, settings.NEXTCLOUD_READ_TIMEOUT),
                headers=headers,
                **kwargs,
            )
        except requests.RequestException as exc:
            if attempt + 1 == attempts:
                raise CloudError('Cloud storage is temporarily unavailable') from exc
            time.sleep(0.2 * (attempt + 1))
            continue
        if response.status_code in expected:
            return response
        if safe_read and response.status_code in {502, 503, 504} and attempt + 1 < attempts:
            response.close()
            time.sleep(0.2 * (attempt + 1))
            continue
        raise CloudError(f'Cloud storage returned HTTP {response.status_code}')
    raise CloudError('Cloud storage is temporarily unavailable')


def _ocs_data(response, message='Invalid response from Nextcloud', *, allow_created=False):
    try:
        payload = response.json()['ocs']
        meta = payload.get('meta') or {}
        statuscode = int(meta.get('statuscode', 100))
        # OCS v2 mirrors HTTP 201 for a newly created Talk room or message.
        created = (allow_created and statuscode == 201 and response.status_code == 201
                   and meta.get('status') == 'ok')
        if statuscode not in {100, 200} and not created:
            raise CloudError(str(meta.get('message') or message))
        return payload.get('data')
    except (KeyError, TypeError, ValueError, requests.JSONDecodeError) as exc:
        raise CloudError(message) from exc


@transaction.atomic
def ensure_identity(user, quota_bytes):
    # Reading an established identity must not retain an auth_user row lock
    # across a caller's canonical transaction and native HTTP callbacks.
    existing = NextcloudIdentity.objects.filter(user=user).first()
    if existing:
        return existing
    # Project/note sync workers can reach provisioning at the same time as the
    # foreground request. Lock the stable user row because an identity row does
    # not exist yet; without this lock, competing workers generate different
    # passwords for the same Nextcloud username and the last OCS reset wins.
    get_user_model().objects.select_for_update().only('pk').get(pk=user.pk)
    existing = NextcloudIdentity.objects.filter(user=user).first()
    if existing:
        return existing

    username = f'gravitas-u-{user.pk}'
    password = secrets.token_urlsafe(36)
    endpoint = f'{settings.NEXTCLOUD_INTERNAL_URL}/ocs/v1.php/cloud/users'
    headers = {'OCS-APIRequest': 'true', 'Accept': 'application/json'}
    response = _request(
        'POST',
        endpoint,
        auth=_admin_auth(),
        expected={200, 201},
        headers=headers,
        data={'userid': username, 'password': password, 'displayName': user.get_full_name() or user.first_name or user.email},
    )
    try:
        meta = response.json()['ocs']['meta']
        ocs_code = int(meta['statuscode'])
        ocs_message = str(meta.get('message', ''))
    except (KeyError, TypeError, ValueError, requests.JSONDecodeError) as exc:
        raise CloudError('Invalid response from cloud provisioning') from exc
    if ocs_code != 100 and 'already exists' not in ocs_message.lower():
        raise CloudError('Could not provision private cloud storage')
    # Re-assert the generated credential even after a successful create. This
    # closes a Nextcloud edge case where the OCS create succeeds but the first
    # DAV request races account initialization or password-policy processing.
    response = _request(
        'PUT',
        f'{endpoint}/{quote(username, safe="")}',
        auth=_admin_auth(),
        expected={200},
        headers=headers,
        data={'key': 'password', 'value': password},
    )
    _ocs_data(response, 'Could not activate cloud identity credentials')

    identity = NextcloudIdentity.objects.create(
        user=user,
        username=username,
        encrypted_password=_encrypt(password),
    )
    set_quota(identity, quota_bytes)
    make_folder(identity, 'Gravitas')
    return identity


def set_quota(identity, quota_bytes):
    response = _request(
        'PUT',
        f'{settings.NEXTCLOUD_INTERNAL_URL}/ocs/v1.php/cloud/users/{quote(identity.username, safe="")}',
        auth=_admin_auth(),
        expected={100, 200},
        headers={'OCS-APIRequest': 'true', 'Accept': 'application/json'},
        data={'key': 'quota', 'value': str(int(quota_bytes))},
    )
    if response.status_code == 200:
        _ocs_data(response, 'Could not apply cloud quota')


def delete_identity(identity):
    response = _request(
        'DELETE',
        f'{settings.NEXTCLOUD_INTERNAL_URL}/ocs/v1.php/cloud/users/{quote(identity.username, safe="")}',
        auth=_admin_auth(),
        expected={200},
        headers={'OCS-APIRequest': 'true', 'Accept': 'application/json'},
    )
    try:
        if int(response.json()['ocs']['meta']['statuscode']) not in {100, 101}:
            raise CloudError('Could not delete cloud identity')
    except (KeyError, TypeError, ValueError, requests.JSONDecodeError) as exc:
        raise CloudError('Invalid response while deleting cloud identity') from exc


def _auth(identity):
    return identity.username, _decrypt(identity.encrypted_password)


def safe_relative_path(value):
    value = str(value or '').replace('\\', '/').strip('/')
    path = PurePosixPath(value)
    if not value or path.is_absolute() or '..' in path.parts or any('\x00' in part for part in path.parts):
        raise CloudError('Invalid storage path')
    return '/'.join(path.parts)


def safe_filename(value):
    name = PurePosixPath(str(value or '').replace('\\', '/')).name.strip()
    if not name or name in {'.', '..'} or '\x00' in name:
        raise CloudError('Invalid filename')
    return name[:240]


def resource_path(resource_id, filename):
    return f'Gravitas/resources/{int(resource_id)}/{safe_filename(filename)}'


def drive_path(folder_parts, filename=None):
    parts = ['Gravitas', 'My Files']
    parts.extend(safe_filename(part) for part in folder_parts if str(part).strip())
    if filename:
        parts.append(safe_filename(filename))
    return '/'.join(parts)


def project_mountpoint(project):
    # Stable and deliberately independent of project title so renaming a
    # research project never breaks Desktop/Mobile sync roots.
    return f'GRV-{int(project.pk):06d}'


def project_group_id(project):
    return f'gravitas-project-{int(project.pk):06d}'


def native_files_url(path=''):
    clean = str(path or '').strip('/')
    query = urlencode({'dir': '/' + clean}) if clean else ''
    base = settings.NEXTCLOUD_PUBLIC_URL.rstrip('/')
    return f'{base}/index.php/apps/files/files' + (f'?{query}' if query else '')


def _dav_url(identity, path):
    clean = safe_relative_path(path)
    encoded = '/'.join(quote(part, safe='') for part in clean.split('/'))
    return f'{settings.NEXTCLOUD_INTERNAL_URL}/remote.php/dav/files/{quote(identity.username, safe="")}/{encoded}'


def _admin_dav_url(path):
    username, _password = _admin_auth()
    clean = safe_relative_path(path)
    encoded = '/'.join(quote(part, safe='') for part in clean.split('/'))
    return f'{settings.NEXTCLOUD_INTERNAL_URL}/remote.php/dav/files/{quote(username, safe="")}/{encoded}'


def make_folder(identity, path):
    clean = safe_relative_path(path)
    current = []
    for part in clean.split('/'):
        current.append(part)
        _request('MKCOL', _dav_url(identity, '/'.join(current)), auth=_auth(identity), expected={201, 405})


def upload(identity, path, uploaded_file):
    clean = safe_relative_path(path)
    parent = str(PurePosixPath(clean).parent)
    if parent and parent != '.':
        make_folder(identity, parent)
    uploaded_file.seek(0)
    _request(
        'PUT',
        _dav_url(identity, clean),
        auth=_auth(identity),
        expected={200, 201, 204},
        data=uploaded_file,
        headers={'Content-Type': uploaded_file.content_type or 'application/octet-stream'},
    )


def download(identity, path):
    return _request('GET', _dav_url(identity, path), auth=_auth(identity), expected={200}, stream=True)


def admin_make_folder(path):
    clean = safe_relative_path(path)
    current = []
    for part in clean.split('/'):
        current.append(part)
        _request(
            'MKCOL',
            _admin_dav_url('/'.join(current)),
            auth=_admin_auth(),
            expected={201, 405},
        )


def admin_upload(path, file_obj, content_type=None):
    clean = safe_relative_path(path)
    parent = str(PurePosixPath(clean).parent)
    if parent and parent != '.':
        admin_make_folder(parent)
    if hasattr(file_obj, 'seek'):
        file_obj.seek(0)
    return _request(
        'PUT',
        _admin_dav_url(clean),
        auth=_admin_auth(),
        expected={200, 201, 204},
        data=file_obj,
        headers={'Content-Type': content_type or getattr(file_obj, 'content_type', None) or 'application/octet-stream'},
    )


def admin_download(path):
    return _request('GET', _admin_dav_url(path), auth=_admin_auth(), expected={200}, stream=True)


def admin_delete(path):
    _request('DELETE', _admin_dav_url(path), auth=_admin_auth(), expected={200, 204, 404})


def admin_move(old_path, new_path):
    clean_old = safe_relative_path(old_path)
    clean_new = safe_relative_path(new_path)
    if clean_old == clean_new:
        return
    parent = str(PurePosixPath(clean_new).parent)
    if parent and parent != '.':
        admin_make_folder(parent)
    response = admin_download(clean_old)
    try:
        with tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024) as copied:
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                if chunk:
                    copied.write(chunk)
            copied.seek(0)
            copied.content_type = response.headers.get('Content-Type', 'application/octet-stream')
            admin_upload(clean_new, copied, content_type=copied.content_type)
    finally:
        response.close()
    try:
        admin_delete(clean_old)
    except CloudError:
        try:
            admin_delete(clean_new)
        except CloudError:
            pass
        raise


def delete(identity, path):
    _request('DELETE', _dav_url(identity, path), auth=_auth(identity), expected={200, 204, 404})


def folder_is_empty(identity, path):
    response = _request(
        'PROPFIND',
        _dav_url(identity, path),
        auth=_auth(identity),
        expected={207, 404},
        headers={'Depth': '1'},
    )
    if response.status_code == 404:
        return True
    try:
        root = ElementTree.fromstring(response.content)
    except ElementTree.ParseError as exc:
        raise CloudError('Invalid cloud folder response') from exc
    responses = root.findall('{DAV:}response')
    return len(responses) <= 1


def path_exists(identity, path):
    response = _request(
        'PROPFIND',
        _dav_url(identity, path),
        auth=_auth(identity),
        expected={207, 404},
        headers={'Depth': '0'},
    )
    return response.status_code == 207


def move(identity, old_path, new_path):
    clean_new = safe_relative_path(new_path)
    clean_old = safe_relative_path(old_path)
    if clean_old == clean_new:
        return
    if path_exists(identity, clean_new):
        raise CloudError('Destination already exists')

    # Some reverse-proxied Nextcloud deployments hold WebDAV MOVE requests
    # until the upstream timeout. A bounded copy/delete has the same user-facing
    # semantics, keeps Overwrite=F behavior, and gives us a rollback point.
    upstream = download(identity, clean_old)
    try:
        with tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024) as copied:
            for chunk in upstream.iter_content(chunk_size=1024 * 1024):
                if chunk:
                    copied.write(chunk)
            copied.seek(0)
            copied.content_type = upstream.headers.get('Content-Type', 'application/octet-stream')
            upload(identity, clean_new, copied)
    finally:
        upstream.close()
    try:
        delete(identity, clean_old)
    except CloudError:
        try:
            delete(identity, clean_new)
        except CloudError:
            pass
        raise


# ---------------------------------------------------------------------------
# Native Nextcloud / Team Folders bridge
# ---------------------------------------------------------------------------

def ensure_group(group_id):
    endpoint = f'{settings.NEXTCLOUD_INTERNAL_URL}/ocs/v1.php/cloud/groups'
    headers = {'OCS-APIRequest': 'true', 'Accept': 'application/json'}
    existing = _request('GET', endpoint, auth=_admin_auth(), expected={200}, headers=headers)
    groups = (_ocs_data(existing, 'Could not list cloud groups') or {}).get('groups', [])
    if group_id in groups:
        return group_id
    response = _request('POST', endpoint, auth=_admin_auth(), expected={200}, headers=headers, data={'groupid': group_id})
    try:
        meta = response.json()['ocs']['meta']
        if int(meta.get('statuscode', 100)) not in {100, 102} and 'exist' not in str(meta.get('message', '')).lower():
            raise CloudError('Could not create project group')
    except (KeyError, TypeError, ValueError, requests.JSONDecodeError) as exc:
        raise CloudError('Invalid response while creating project group') from exc
    return group_id


def user_groups(username):
    response = _request(
        'GET',
        f'{settings.NEXTCLOUD_INTERNAL_URL}/ocs/v1.php/cloud/users/{quote(username, safe="")}/groups',
        auth=_admin_auth(),
        expected={200},
        headers={'OCS-APIRequest': 'true', 'Accept': 'application/json'},
    )
    return (_ocs_data(response, 'Could not list user groups') or {}).get('groups', [])


def add_user_to_group(username, group_id):
    if group_id in user_groups(username):
        return
    response = _request(
        'POST',
        f'{settings.NEXTCLOUD_INTERNAL_URL}/ocs/v1.php/cloud/users/{quote(username, safe="")}/groups',
        auth=_admin_auth(),
        expected={200},
        headers={'OCS-APIRequest': 'true', 'Accept': 'application/json'},
        data={'groupid': group_id},
    )
    _ocs_data(response, 'Could not add user to project group')


def remove_user_from_group(username, group_id):
    if group_id not in user_groups(username):
        return
    response = _request(
        'DELETE',
        f'{settings.NEXTCLOUD_INTERNAL_URL}/ocs/v1.php/cloud/users/{quote(username, safe="")}/groups',
        auth=_admin_auth(),
        expected={200},
        headers={'OCS-APIRequest': 'true', 'Accept': 'application/json'},
        data={'groupid': group_id},
    )
    _ocs_data(response, 'Could not remove user from project group')


def list_team_folders():
    response = _request(
        'GET',
        f'{settings.NEXTCLOUD_INTERNAL_URL}/index.php/apps/groupfolders/folders',
        auth=_admin_auth(),
        expected={200},
        headers={'OCS-APIRequest': 'true', 'Accept': 'application/json'},
        params={'format': 'json'},
    )
    data = _ocs_data(response, 'Could not list Team Folders') or {}
    if isinstance(data, list):
        return data
    return list(data.values()) if isinstance(data, dict) else []


def ensure_team_folder(mountpoint, group_id, *, group_permissions=None):
    mountpoint = safe_filename(mountpoint)
    ensure_group(group_id)
    admin_username, _ = _admin_auth()
    add_user_to_group(admin_username, group_id)
    folders = list_team_folders()
    folder = next((item for item in folders if item.get('mount_point') == mountpoint), None)
    if folder is None:
        response = _request(
            'POST',
            f'{settings.NEXTCLOUD_INTERNAL_URL}/index.php/apps/groupfolders/folders',
            auth=_admin_auth(),
            expected={200},
            headers={'OCS-APIRequest': 'true', 'Accept': 'application/json'},
            json={'mountpoint': mountpoint, 'acl_default_no_permission': False},
        )
        folder = _ocs_data(response, 'Could not create Team Folder')
    folder_id = int(folder['id'])
    group_details = folder.get('groups') or {}
    if group_id not in group_details:
        response = _request(
            'POST',
            f'{settings.NEXTCLOUD_INTERNAL_URL}/index.php/apps/groupfolders/folders/{folder_id}/groups',
            auth=_admin_auth(),
            expected={200},
            headers={'OCS-APIRequest': 'true', 'Accept': 'application/json'},
            data={'group': group_id},
        )
        _ocs_data(response, 'Could not attach project group to Team Folder')
    # Project members can collaborate but cannot create arbitrary public shares
    # unless Gravitas explicitly grants that capability.
    response = _request(
        'POST',
        f'{settings.NEXTCLOUD_INTERNAL_URL}/index.php/apps/groupfolders/folders/{folder_id}/groups/{quote(group_id, safe="")}',
        auth=_admin_auth(),
        expected={200},
        headers={'OCS-APIRequest': 'true', 'Accept': 'application/json'},
        data={'permissions': group_permissions if group_permissions is not None else NC_PERMISSION_READ | NC_PERMISSION_UPDATE | NC_PERMISSION_CREATE | NC_PERMISSION_DELETE},
    )
    _ocs_data(response, 'Could not configure Team Folder group permissions')
    response = _request(
        'POST',
        f'{settings.NEXTCLOUD_INTERNAL_URL}/index.php/apps/groupfolders/folders/{folder_id}/acl',
        auth=_admin_auth(),
        expected={200},
        headers={'OCS-APIRequest': 'true', 'Accept': 'application/json'},
        data={'acl': 1},
    )
    _ocs_data(response, 'Could not enable Team Folder advanced permissions')
    return {'id': folder_id, 'mount_point': mountpoint, 'group_id': group_id}


def canonical_native_groups(project):
    group = project_group_id(project)
    return {'service': group + '-service', 'writers': group + '-writers'}


def group_users(group_id):
    response = _request('GET', f'{settings.NEXTCLOUD_INTERNAL_URL}/ocs/v1.php/cloud/groups/{quote(group_id, safe="")}/users',
        auth=_admin_auth(), expected={200}, headers={'OCS-APIRequest': 'true', 'Accept': 'application/json'})
    users = (_ocs_data(response, 'Could not read native group members') or {}).get('users')
    if not isinstance(users, list) or any(not isinstance(user, str) for user in users):
        raise CloudError('Invalid native group membership snapshot')
    return set(users)


def _attach_permission_ceiling(folder_id, group_id, permissions):
    endpoint = f'{settings.NEXTCLOUD_INTERNAL_URL}/index.php/apps/groupfolders/folders/{int(folder_id)}/groups'
    headers = {'OCS-APIRequest': 'true', 'Accept': 'application/json'}
    folder = next((row for row in list_team_folders() if int(row['id']) == int(folder_id)), None)
    if folder is None:
        raise CloudError('Native permission ceiling folder missing')
    existing = (folder.get('groups') or {}).get(group_id)
    if isinstance(existing, dict):
        existing = existing.get('permissions')
    if existing is not None and int(existing) == permissions:
        return
    if group_id not in (folder.get('groups') or {}):
        response = _request('POST', endpoint, auth=_admin_auth(), expected={200}, headers=headers, data={'group': group_id})
        _ocs_data(response, 'Could not attach native permission ceiling')
    response = _request('POST', endpoint + '/' + quote(group_id, safe=''), auth=_admin_auth(), expected={200},
        headers=headers, data={'permissions': permissions})
    _ocs_data(response, 'Could not configure native permission ceiling')
    folder = next((row for row in list_team_folders() if int(row['id']) == int(folder_id)), None)
    actual = (folder.get('groups') or {}).get(group_id) if folder else None
    if isinstance(actual, dict):
        actual = actual.get('permissions')
    if actual is None or int(actual) != permissions:
        raise CloudError('Native permission ceiling readback differs')


def prepare_canonical_service_access(project, folder_id):
    """Only the existing service identity may bootstrap private journals.

    Native group ceilings cap ACL allows. A separate exclusive service group
    avoids giving viewers write permissions to make journal creation possible.
    The writer group exists empty before root deny rules reference it.
    """
    groups = canonical_native_groups(project)
    admin, _ = _admin_auth()
    ensure_group(groups['service'])
    if group_users(groups['service']) - {admin}:
        raise CloudError('Canonical service group contains another user')
    add_user_to_group(admin, groups['service'])
    if group_users(groups['service']) != {admin}:
        raise CloudError('Canonical service group membership not verified')
    ensure_group(groups['writers'])
    _attach_permission_ceiling(folder_id, groups['service'], NC_PERMISSION_ALL)


def sync_canonical_writer_access(project, folder_id, roles, *, root_rules):
    """Apply ceilings only after verified root deny/explicit-user ACLs exist."""
    from .canonical_acl import read_acl
    if read_acl(project_mountpoint(project))['rules'] != root_rules:
        raise CloudError('Canonical root ACL changed before writer ceiling')
    group = canonical_native_groups(project)['writers']
    admin, _ = _admin_auth()
    eligible = {username for username, role in roles.items() if role in {'edit', 'manage'} and username != admin}
    current = group_users(group)
    for username in sorted(current - eligible):
        remove_user_from_group(username, group)
    for username in sorted(eligible - current):
        add_user_to_group(username, group)
    if group_users(group) != eligible:
        raise CloudError('Canonical writer group membership not verified')
    _attach_permission_ceiling(folder_id, group, NC_PERMISSION_READ | NC_PERMISSION_UPDATE | NC_PERMISSION_CREATE | NC_PERMISSION_DELETE)
    if read_acl(project_mountpoint(project))['rules'] != root_rules:
        raise CloudError('Canonical root ACL changed during writer ceiling')


def set_team_folder_acl(mountpoint, relative_path, group_id, user_roles, visibility='specific'):
    """Replace the advanced ACL list for one path in a Team Folder.

    For ``specific``/``private`` access the project group is denied at the
    path and explicitly granted users receive the exact role translated to
    Nextcloud permissions. For inherited/project access the ACL list is cleared
    so Team Folders naturally inherit its parent rule.
    """
    mountpoint = safe_filename(mountpoint)
    relative_path = str(relative_path or '').strip('/')
    path = mountpoint + (f'/{relative_path}' if relative_path else '')
    rules = []
    if visibility in {'specific', 'private'}:
        rules.append(('group', group_id, group_id, 0))
        for username, role in sorted(user_roles.items()):
            permissions = ROLE_PERMISSION_MAP.get(role, NC_PERMISSION_READ)
            rules.append(('user', username, username, permissions))

    acl_xml = ''.join(
        '<nc:acl>'
        f'<nc:acl-mapping-type>{mapping_type}</nc:acl-mapping-type>'
        f'<nc:acl-mapping-id>{mapping_id}</nc:acl-mapping-id>'
        f'<nc:acl-mapping-display-name>{display}</nc:acl-mapping-display-name>'
        f'<nc:acl-mask>{NC_PERMISSION_ALL}</nc:acl-mask>'
        f'<nc:acl-permissions>{permissions}</nc:acl-permissions>'
        '</nc:acl>'
        for mapping_type, mapping_id, display, permissions in rules
    )
    body = (
        '<?xml version="1.0" encoding="utf-8" ?>'
        '<d:propertyupdate xmlns:d="DAV:" xmlns:nc="http://nextcloud.org/ns">'
        '<d:set><d:prop><nc:acl-list>' + acl_xml + '</nc:acl-list></d:prop></d:set>'
        '</d:propertyupdate>'
    )
    _request(
        'PROPPATCH',
        _admin_dav_url(path),
        auth=_admin_auth(),
        expected={207},
        headers={'Content-Type': 'application/xml; charset=utf-8'},
        data=body.encode('utf-8'),
    )


def create_app_password(identity):
    """Issue a revocable Nextcloud app password for Desktop/Mobile clients."""
    response = _request(
        'POST',
        f'{settings.NEXTCLOUD_INTERNAL_URL}/ocs/v2.php/core/getapppassword',
        auth=_auth(identity),
        expected={200},
        headers={'OCS-APIRequest': 'true', 'Accept': 'application/json'},
        params={'format': 'json'},
    )
    data = _ocs_data(response, 'Could not create a Nextcloud app password')
    if isinstance(data, dict):
        password = data.get('apppassword') or data.get('appPassword')
    else:
        password = data
    if not password:
        raise CloudError('Nextcloud did not return an app password')
    return str(password)


def set_existing_team_folder_group_permission(folder_id, group_id, permissions):
    """Update an existing ceiling without implicitly adding a group or creating a folder."""
    endpoint = (f'{settings.NEXTCLOUD_INTERNAL_URL}/index.php/apps/groupfolders/folders/'
                f'{int(folder_id)}/groups/{quote(group_id, safe="")}')
    response = _request('POST', endpoint, auth=_admin_auth(), expected={200},
                        headers={'OCS-APIRequest': 'true', 'Accept': 'application/json'},
                        data={'permissions': permissions})
    _ocs_data(response, 'Could not change the retired Team Folder permissions')
    folder = next((row for row in list_team_folders() if int(row['id']) == int(folder_id)), None)
    actual = (folder.get('groups') or {}).get(group_id) if folder else None
    if isinstance(actual, dict):
        actual = actual.get('permissions')
    if actual is None or int(actual) != permissions:
        raise CloudError('Retired Team Folder permission readback differs')


def delete_team_folder(folder_id):
    response = _request('DELETE',
        f'{settings.NEXTCLOUD_INTERNAL_URL}/index.php/apps/groupfolders/folders/{int(folder_id)}',
        auth=_admin_auth(), expected={200}, headers={'OCS-APIRequest': 'true', 'Accept': 'application/json'})
    _ocs_data(response, 'Could not permanently remove the retired Team Folder')
