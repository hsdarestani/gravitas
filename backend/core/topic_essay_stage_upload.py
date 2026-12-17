"""One-bundle, staging-only private intake for the reviewed operator import.

No DAV credentials, project contents, publication operations, or download route
are exposed. The protected operator creates and removes the private spool.
"""
import hashlib
import os
import stat
import tempfile
from pathlib import Path

from django.conf import settings
from django.db import connection
from django.http import Http404, HttpResponse
from django.middleware.csrf import get_token
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods

from .models import ResearchProject
from .platform_access import can_manage, downloads_allowed

BUNDLE_SHA = 'e409e9c7981c6ac20ca324bf9d4830cb432910bfeb7ed40d2830c8f31f189283'
BUNDLE_SIZE = 11824592
SPOOL = Path('/var/lib/gravitas-workspace-staging/topic01-private-intake')


def _verified_spool(path):
    try:
        info = path.lstat()
        return (stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid()
                and stat.S_IMODE(info.st_mode) == 0o700)
    except OSError:
        return False


def _receive(upload, spool):
    if upload is None or upload.size != BUNDLE_SIZE:
        return False
    sha = hashlib.sha256()
    length = 0
    fd, temp = tempfile.mkstemp(prefix='.topic01-', dir=spool)
    try:
        with os.fdopen(fd, 'wb') as out:
            for chunk in upload.chunks():
                length += len(chunk)
                if length > BUNDLE_SIZE:
                    return False
                sha.update(chunk)
                out.write(chunk)
            out.flush()
            os.fsync(out.fileno())
        if length != BUNDLE_SIZE or sha.hexdigest() != BUNDLE_SHA:
            return False
        target = spool / 'bundle.zip'
        try:
            os.link(temp, target)
        except FileExistsError:
            return False
        return True
    finally:
        os.unlink(temp)


@never_cache
@csrf_protect
@require_http_methods(['GET', 'POST'])
def topic_essay_stage_upload(request):
    if (settings.SETTINGS_MODULE != 'gravitas_backend.workspace_staging_settings'
            or connection.settings_dict['NAME'] != 'gravitas_workspace_staging'
            or settings.PUBLIC_BASE_URL != 'https://staging.graviquest.com'
            or getattr(settings, 'TOPIC_ESSAY_SHARED_NEXTCLOUD_READER', None)
            or settings.TOPIC_01_RESEARCH_PROJECT_ID != 17
            or not request.user.is_authenticated or not _verified_spool(SPOOL)):
        raise Http404
    project = ResearchProject.objects.filter(pk=17, title='Essay Topic 01', archived=False).first()
    if not project or not can_manage(request.user, project) or not downloads_allowed(project):
        raise Http404
    if request.method == 'POST':
        if not _receive(request.FILES.get('bundle'), SPOOL):
            return HttpResponse('The reviewed ZIP was not accepted. No content was published.', status=400)
        return HttpResponse('Reviewed ZIP received privately. Await operator import.')
    if (SPOOL / 'bundle.zip').exists():
        return HttpResponse('Reviewed ZIP received privately. Await operator import.')
    token = get_token(request)
    return HttpResponse(f"""<!doctype html><html lang="en"><meta charset="utf-8">
<title>Private Topic 01 intake — staging</title><h1>Private Topic 01 intake — staging</h1>
<p>Choose the approved Topic 1 editorial ZIP. Upload does not publish or change project access.</p>
<form method="post" enctype="multipart/form-data">
<input type="hidden" name="csrfmiddlewaretoken" value="{token}">
<label>Editorial ZIP <input type="file" name="bundle" accept=".zip" required></label>
<button type="submit">Upload privately</button></form></html>""")
