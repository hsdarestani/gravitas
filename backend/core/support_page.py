"""Render reviewed Support copy on the isolated staging site."""
from django.conf import settings
from django.http import Http404, HttpResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe
from lxml import etree

from .release_models import VisualRehearsalPage
from .visual_registry import rendered_document, serialize_document


@never_cache
@require_safe
def support_page(request):
    if not getattr(settings, 'GRAVIQUEST_STAGING', False):
        raise Http404
    published = {}
    if getattr(settings, 'RELEASE_CENTER_ENABLED', False):
        page = VisualRehearsalPage.objects.filter(page='support').first()
        if page:
            published = page.values
    document = rendered_document('support', published)
    banner = etree.Element('aside', {
        'aria-label': 'Environment', 'class': 'support-environment', 'data-staging-support': '',
    })
    banner.text = 'Staging'
    document.find('body').insert(0, banner)
    response = HttpResponse(serialize_document(document))
    response['Content-Security-Policy'] = (
        "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; "
        "img-src 'self' data:; connect-src 'self'; form-action 'none'; "
        "base-uri 'none'; frame-ancestors 'none'"
    )
    response['X-Robots-Tag'] = 'noindex, nofollow'
    return response
