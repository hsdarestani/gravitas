"""Install the Brain Map through the ordinary versioned Lab Studio entry points."""
import json

from django.conf import settings
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.views.decorators.http import require_POST

from .lab_api import _clean_config, _clean_files, _public, create_lab_draft, publish_lab_draft
from .models import InteractiveLab
from .pulsar_runtime.lab_commands import source_root


def isolated_staging():
    return (getattr(settings, 'GRAVIQUEST_STAGING', False)
            and settings.DATABASES['default']['NAME'] == 'gravitas_workspace_staging')


def bundle():
    path = source_root() / 'brain-map'
    payload = json.loads((path / 'manifest.json').read_text(encoding='utf-8'))
    capability = payload.pop('capabilities')
    payload['config']['command_manifest'] = capability['simulator_version']
    payload['files'] = [{'name': name, 'content': (path / name).read_text(encoding='utf-8')}
                        for name in ('index.html', 'styles.css', 'app.js')]
    payload['files'].append({'name': 'capabilities.js',
                             'content': 'window.BrainMapCapabilities = ' + json.dumps(capability) + ';'})
    _clean_config(payload['config'])
    _clean_files(payload['files'])
    return payload


def install(owner):
    payload = bundle()
    try:
        with transaction.atomic():
            if InteractiveLab.objects.filter(slug=payload['slug']).exists():
                return False
            draft = create_lab_draft(owner, payload)
            if draft.status_code != 201:
                raise ValueError('draft_rejected')
            lab = json.loads(draft.content)['lab']
            if publish_lab_draft(owner, lab['id'], lab['version']).status_code != 200:
                raise ValueError('publication_rejected')
    except IntegrityError:
        if InteractiveLab.objects.filter(slug=payload['slug']).exists():
            return False
        raise
    return True


@require_POST
def publish_staging_brain_map(request):
    if not isolated_staging():
        return JsonResponse({'ok': False, 'error': 'not_found'}, status=404)
    if not request.user.is_authenticated or not request.user.is_superuser:
        return JsonResponse({'ok': False, 'error': 'forbidden'}, status=403)
    try:
        created = install(request.user)
    except ValueError:
        return JsonResponse({'ok': False, 'error': 'publication_rejected'}, status=409)
    lab = InteractiveLab.objects.get(slug='brain-map')
    return JsonResponse({'ok': True, 'created': created, 'ready': _public(lab),
                         'url': '/lab?lab=brain-map'}, status=201 if created else 200)
