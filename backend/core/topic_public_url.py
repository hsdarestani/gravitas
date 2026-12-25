"""Public address for the dedicated Topic 01; its legacy integration key stays stable."""
import re
from pathlib import Path

from django.conf import settings
from django.http import Http404, HttpResponse, HttpResponsePermanentRedirect
from django.views.decorators.http import require_safe

from .models import ContentItem

INTERNAL_SLUG = 'answer-that-looked-right'
DEFAULT_PUBLIC_SLUG = 'is-ai-reliable-in-research'
SLUG_PATTERN = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*\Z')


def is_dedicated_topic(item):
    return item.kind == ContentItem.Kind.TOPIC and item.slug == INTERNAL_SLUG


def public_slug(item):
    return item.topic_data.get('public_slug', DEFAULT_PUBLIC_SLUG) if is_dedicated_topic(item) else item.slug


def public_data(item):
    data = dict(item.topic_data) if isinstance(item.topic_data, dict) else {}
    if is_dedicated_topic(item):
        data['page_url'] = '/topic-' + public_slug(item)
    return data


def apply_public_slug(item, data, previous):
    """Called under the admin update transaction; never trust submitted alias history."""
    if not is_dedicated_topic(item):
        return
    old_slug = previous.get('public_slug', DEFAULT_PUBLIC_SLUG)
    new_slug = str(data.get('public_slug', old_slug)).strip()
    if len(new_slug) > 180 or not SLUG_PATTERN.fullmatch(new_slug):
        raise ValueError('invalid_public_slug')
    if ContentItem.objects.exclude(pk=item.pk).filter(slug=new_slug).exists():
        raise ValueError('slug_exists')
    aliases = set(previous.get('public_slug_aliases', []))
    aliases.update((INTERNAL_SLUG, old_slug))
    aliases.discard(new_slug)
    item.topic_data = dict(item.topic_data, public_slug=new_slug,
                           public_slug_aliases=sorted(aliases), page_url='/topic-' + new_slug)


def published_dedicated_topic():
    return ContentItem.objects.filter(kind=ContentItem.Kind.TOPIC,
                                      slug=INTERNAL_SLUG,
                                      status=ContentItem.Status.PUBLISHED).first()


def topic_public_path(item):
    return '/topic-' + public_slug(item)


def rewrite_topic_href(value, item):
    """Rewrite exact topic routes, retaining queries and section anchors."""
    if not isinstance(value, str) or item is None:
        return value
    aliases = set(item.topic_data.get('public_slug_aliases', [])) | {INTERNAL_SLUG, DEFAULT_PUBLIC_SLUG}
    paths = '|'.join(re.escape('topic-' + alias) for alias in sorted(aliases))
    pattern = r'^(https://graviquest\.com/|/)?(?:' + paths + r')(?:\.html)?(?=$|[?#])'
    return re.sub(pattern, lambda match: ('https://graviquest.com' if match.group(1) == 'https://graviquest.com/' else '') + topic_public_path(item), value)


def _site_file(name):
    # Source checkout for tests; static document root on the native deployment.
    root = Path(getattr(settings, 'GRAVITAS_PUBLIC_ROOT', '/var/www/gravitas'))
    candidate = root / name
    if not candidate.is_file():
        candidate = Path(settings.BASE_DIR).parent / name
    return candidate.read_text(encoding='utf-8')


@require_safe
def public_topic_link_page(request, page):
    """Render only the three known public navigation pages, without a template interpreter."""
    if page not in {'index', 'topics', 'about'}:
        raise Http404
    html = _site_file(page + '.html')
    item = published_dedicated_topic()
    if item is not None:
        # Keep the source filenames and private identifiers unchanged; only
        # replace actual HTML navigation attributes.
        html = re.sub(r'(\b(?:href|data-public-featured-topic)=")([^"]+)(")',
                      lambda match: match.group(1) + rewrite_topic_href(match.group(2), item) + match.group(3), html)
    response = HttpResponse(html, content_type='text/html; charset=utf-8')
    response['Cache-Control'] = 'no-store'
    return response


def _version_topic_preview(html, item):
    """Pin crawler metadata to the published revision, avoiding stale CDN snapshots."""
    stamp = int((item.updated_at or item.published_at).timestamp()) if (item.updated_at or item.published_at) else 0
    image = 'https://graviquest.com/assets/img/topic-01/og-topic.jpg?v=production-' + str(stamp)
    html = re.sub(r'(property=\"og:image\"\s+content=\")[^\"]+', r'\1' + image, html)
    if 'property=\"og:image:type\"' not in html:
        html = html.replace('</head>', '<meta property=\"og:image:type\" content=\"image/jpeg\">\n<meta property=\"og:image:width\" content=\"1200\">\n<meta property=\"og:image:height\" content=\"630\">\n</head>', 1)
    if 'name=\"twitter:image\"' not in html:
        html = html.replace('</head>', '<meta name=\"twitter:card\" content=\"summary_large_image\">\n<meta name=\"twitter:image\" content=\"' + image + '\">\n</head>', 1)
    else:
        html = re.sub(r'(name=\"twitter:image\"\s+content=\")[^\"]+', r'\1' + image, html)
    return html

@require_safe
def dedicated_topic_page(request, slug):
    item = published_dedicated_topic()
    if item is None:
        raise Http404
    canonical = public_slug(item)
    aliases = set(item.topic_data.get('public_slug_aliases', [])) | {INTERNAL_SLUG}
    if slug != canonical:
        if slug not in aliases:
            raise Http404
        query = request.META.get('QUERY_STRING', '')
        response = HttpResponsePermanentRedirect('/topic-' + canonical + ('?' + query if query else ''))
    else:
        html = _site_file('topic-answer-that-looked-right.html')
        html = html.replace('https://graviquest.com/topic-' + INTERNAL_SLUG,
                            'https://graviquest.com/topic-' + canonical)
        html = _version_topic_preview(html, item)
        response = HttpResponse(html, content_type='text/html; charset=utf-8')
    response['Cache-Control'] = 'no-store'
    return response


@require_safe
def public_sitemap(request):
    xml = _site_file('sitemap.xml')
    item = published_dedicated_topic()
    if item:
        xml = xml.replace('https://graviquest.com/topic-' + INTERNAL_SLUG,
                          'https://graviquest.com/topic-' + public_slug(item))
    response = HttpResponse(xml, content_type='application/xml; charset=utf-8')
    response['Cache-Control'] = 'no-cache'
    return response
