"""Readly is a separate OIDC client. Its server receives no Core session cookie."""
import secrets
from django.conf import settings
from django.contrib.auth.signals import user_logged_out
from django.dispatch import receiver
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from .oidc_models import OIDCAccessToken, OIDCAuthorizationCode


def registration():
    site = settings.PUBLIC_BASE_URL.rstrip('/')
    staging = bool(getattr(settings, 'GRAVIQUEST_STAGING', False))
    expected = 'https://staging.graviquest.com' if staging else 'https://graviquest.com'
    secret = getattr(settings, 'READLY_OIDC_CLIENT_SECRET', '')
    if (site != expected or settings.GRAVITAS_OIDC_ISSUER.rstrip('/') != site + '/api/oidc'
            or len(secret) < 32 or secret == settings.GRAVITAS_OIDC_CLIENT_SECRET):
        return None
    origin = 'https://readly-staging.graviquest.com' if staging else 'https://readly.graviquest.com'
    return ('readly-staging' if staging else 'readly-web', origin + '/login/oidc/callback', secret)


@receiver(user_logged_out, dispatch_uid='readly.revoke')
def revoke(sender, user, **kwargs):
    if user is not None and (client := registration()):
        OIDCAccessToken.objects.filter(client_id=client[0], user=user).update(expires_at=timezone.now())
        OIDCAuthorizationCode.objects.filter(client_id=client[0], user=user, used_at=None).update(used_at=timezone.now())


def studio_scope(user):
    from .platform_runtime_v3 import _canonical_workspace, core_access
    from .platform_models import WorkspaceProfile
    from .platform_access import access_batch, access_flags
    from .workspace_studio_api import _projects_for_workspace, _board_read_tasks, WorkspaceStudioTrash
    if not getattr(settings, 'WORKSPACE_STUDIO_ENABLED', False) or not core_access(user):
        return []
    core = _canonical_workspace(WorkspaceProfile.Purpose.CORE)
    if core is None:
        return []
    from django.db.models import Q
    projects = list(_projects_for_workspace(core).filter(
        Q(owner=user) | Q(memberships__user=user), archived=False).distinct().prefetch_related('memberships__user'))
    visible = {}
    with access_batch(user, projects):
        for project in projects:
            flags = access_flags(user, project)
            if flags['role']:
                role = ('owner' if flags['can_manage'] else 'editor' if flags['can_edit'] else
                        'commenter' if flags['role'] == 'comment' else 'viewer')
                people = {f'gravitas:{m.user_id}': m.role for m in project.memberships.all() if m.user.is_active}
                if project.owner.is_active:
                    people[f'gravitas:{project.owner_id}'] = 'owner'
                visible[project.pk] = dict(id=project.pk, title=project.title, role=role, tasks=[], members=people)
    if visible:
        removed = set(WorkspaceStudioTrash.objects.filter(workspace=core, kind='task').values_list('object_id',flat=True))
        for task in _board_read_tasks(user, core):
            if task.project_id in visible and str(task.pk) not in removed:
                visible[task.project_id]['tasks'].append(dict(id=task.pk,title=task.title))
    return list(visible.values())


@csrf_exempt
@never_cache
@require_POST
def readly_scope(request):
    from .oidc_provider import _hash_token
    client = registration()
    if not client or not secrets.compare_digest(request.headers.get('Authorization','').encode(),
                                                 ('Bearer ' + client[2]).encode()):
        return JsonResponse({'error':'unauthorized_client'},status=401)
    session = request.POST.get('session','')
    token = OIDCAccessToken.objects.select_related('user').filter(
        token_hash=_hash_token(session), client_id=client[0], scope='readly_session',
        user__is_active=True, expires_at__gt=timezone.now()).first()
    if not token:
        return JsonResponse({'active':False})
    result = {'active':True,'sub':f'gravitas:{token.user_id}'}
    if request.POST.get('scope') == 'projects':
        result['projects'] = studio_scope(token.user)
    if request.POST.get('scope') == 'logout':
        token.expires_at = timezone.now()
        token.save(update_fields=['expires_at'])
    return JsonResponse(result)
