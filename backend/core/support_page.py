"""Render only published donation copy on the isolated staging site."""
from secrets import token_urlsafe

from django.conf import settings
from django.http import Http404, HttpResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from .release_center_api import copy_values
from .visual_registry import rendered_document, serialize_document


@never_cache
@require_safe
def support_page(request):
    if not getattr(settings, 'GRAVIQUEST_STAGING', False):
        raise Http404
    published = {}
    if getattr(settings, 'RELEASE_CENTER_ENABLED', False):
        published = copy_values('support', live=True)
    document = rendered_document('support', published)
    nonce = token_urlsafe(24)
    for node in document.xpath('//script[not(@src)]|//style'):
        node.set('nonce', nonce)
    response = HttpResponse(serialize_document(document))
    response['Content-Security-Policy'] = (
        f"default-src 'none'; script-src 'self' 'nonce-{nonce}'; "
        f"style-src 'self' 'nonce-{nonce}'; font-src 'self'; "
        "img-src 'self' data:; connect-src 'self'; form-action 'none'; "
        "base-uri 'none'; frame-ancestors 'none'"
    )
    response['X-Robots-Tag'] = 'noindex, nofollow'
    return response
