"""Crawler metadata from the same public content records as the Topic UI.

Do not dereference arbitrary URLs or Nextcloud paths. The only image sources
are the existing public media volume and deployed public image assets.
"""
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import re
from urllib.parse import urlencode, urlsplit

from django.conf import settings
from django.http import FileResponse, Http404
from django.utils.html import escape, strip_tags
from django.views.decorators.http import require_safe
from PIL import Image, UnidentifiedImageError

from .models import ContentItem, TopicEssayPublication

DEFAULT_IMAGE = '/assets/img/brand/og-home-v2.png'
MEDIA_PATH = re.compile(r'/api/content/media/([0-9a-f]{32}\.[a-z0-9]{1,10})/?\Z')
STATIC_PATH = re.compile(r'/?assets/img/[a-zA-Z0-9_./-]+\Z')
MIME = {'JPEG': 'image/jpeg', 'PNG': 'image/png', 'WEBP': 'image/webp', 'GIF': 'image/gif'}


def public_root():
    configured = getattr(settings, 'GRAVITAS_PUBLIC_ROOT', None)
    if configured:
        return Path(configured)
    checkout = Path(settings.BASE_DIR).parent
    if (checkout / 'assets' / 'img').is_dir():
        return checkout
    # Never read the Production document root from a Staging process.
    if settings.PUBLIC_BASE_URL == 'https://graviquest.com':
        return Path('/var/www/gravitas')
    return checkout


def _dict(value):
    return value if isinstance(value, dict) else {}


def _rows(data, plural, singular=None):
    value = data.get(plural)
    if isinstance(value, list):
        return [_dict(row) for row in value if isinstance(row, dict)]
    if isinstance(data.get(singular), dict):
        return [data[singular]]
    return []


def _plain(value, limit=300):
    from html import unescape
    return re.sub(r'\s+', ' ', unescape(strip_tags(str(value or '')))).strip()[:limit]


def _safe_file(root, relative):
    root = root.resolve()
    target = (root / relative).resolve()
    return target if target.is_relative_to(root) and target.is_file() else None


def _image_file(value):
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        url = urlsplit(value.strip())
    except ValueError:
        return None
    base = urlsplit(settings.PUBLIC_BASE_URL)
    if url.netloc and (url.scheme != 'https' or url.netloc != base.netloc):
        return None
    if url.scheme and not url.netloc:
        return None
    # Reject credentials, explicit ports, fragments and encoded traversal.
    if url.fragment or url.username or url.password or '%' in url.path or '\\' in url.path:
        return None
    match = MEDIA_PATH.fullmatch(url.path)
    if match:
        name = match[1]
        return (_safe_file(Path(settings.TOPIC_MEDIA_ROOT), name)
                or _safe_file(Path(__file__).parent / 'topic_seed' / 'media', name))
    if STATIC_PATH.fullmatch(url.path) and '..' not in Path(url.path).parts:
        return _safe_file(public_root() / 'assets' / 'img', url.path.lstrip('/').removeprefix('assets/img/'))
    return None


@dataclass(frozen=True)
class ImageInfo:
    path: Path
    digest: str
    mime: str
    width: int
    height: int


@lru_cache(maxsize=256)
def _inspect(path, identity):
    # The upload name is immutable; stat identity additionally catches a
    # replacement of a deployed static asset without hashing it on every page.
    try:
        with path.open('rb') as handle:
            with Image.open(handle) as picture:
                mime = MIME.get(picture.format)
                width, height = picture.size
                if not mime or not width or not height:
                    return None
                picture.verify()
            handle.seek(0)
            digest = sha256()
            for chunk in iter(lambda: handle.read(128 * 1024), b''):
                digest.update(chunk)
        return ImageInfo(path, digest.hexdigest(), mime, width, height)
    except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError):
        return None


def image_info(value):
    try:
        path = _image_file(value)
        if path:
            stat = path.stat()
            return _inspect(path, (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))
    except (OSError, ValueError, RuntimeError):
        pass
    return None


def _published_essay(item, data, number):
    from .topic_public_url import is_dedicated_topic
    if is_dedicated_topic(item):
        from .topic_essay_sources import SLOTS
        from .topic_essay_render import render_essay
        # The UI takes its title from the fullest published reading level.
        preference = ['researcher', 'undergrad', 'curious']
        slots = {level: slot for slot, (n, level) in SLOTS.items() if n == number}
        published = {p.depth: p for p in TopicEssayPublication.objects.filter(depth__in=slots.values())}
        publication = next((published[slots[level]] for level in preference if slots.get(level) in published), None)
        if publication is None:
            raise Http404
        title, html = render_essay(publication.markdown, f'essay-{publication.depth}')
        covers = data.get('essay_covers')
        cover = _dict(covers[number - 1]) if isinstance(covers, list) and 0 < number <= len(covers) else {}
        return title, _plain(html), cover.get('image_url')
    essays = _rows(data, 'essays', 'essay')
    if not 0 < number <= len(essays):
        raise Http404
    essay = essays[number - 1]
    return essay.get('title'), _plain(essay.get('overview_html') or essay.get('indepth_html')), essay.get('image_url')


def resolve(item, essay=0):
    """Select only the environment-local published projection, never a draft."""
    from .topic_public_url import is_dedicated_topic, topic_public_path
    if item.status != ContentItem.Status.PUBLISHED:
        raise Http404
    data = _dict(item.topic_data)
    if item.kind == ContentItem.Kind.TOPIC:
        canonical = topic_public_path(item) if is_dedicated_topic(item) else '/topic?' + urlencode({'slug': item.slug})
        title, description = item.title, item.summary or data.get('hero_lead')
        videos = _rows(data, 'videos', 'video')
        teaser = next((video for video in videos if video.get('role') == 'teaser'), None)
        poster = teaser if teaser is not None else (videos[0] if videos else {})
        source = poster.get('poster_url')
        if essay:
            title, description, source = _published_essay(item, data, essay)
            canonical += ('&' if '?' in canonical else '?') + urlencode({'essay': essay})
    else:
        if essay:
            raise Http404
        canonical = '/content/' + item.slug + '/'
        title, description = item.title, item.summary
        source = data.get('image_url')
    image = image_info(source) or image_info(DEFAULT_IMAGE)
    if image is None:
        raise Http404('Social image unavailable')
    base = settings.PUBLIC_BASE_URL.rstrip('/')
    return {
        'title': _plain(title or item.title), 'description': _plain(description or title or item.title),
        'url': base + canonical, 'image': image,
        'image_url': f'{base}/api/content/social-image/{item.slug}/{essay}/{image.digest}/',
    }


def essay_number(request):
    value = request.GET.get('essay', '')
    if not value:
        return 0
    if not re.fullmatch(r'[1-9][0-9]{0,3}', value):
        raise Http404
    return int(value)


def metadata_tags(meta):
    image = meta['image']
    tags = [
        ('property', 'og:title', meta['title']), ('property', 'og:description', meta['description']),
        ('property', 'og:image', meta['image_url']), ('property', 'og:image:type', image.mime),
        ('property', 'og:image:width', image.width), ('property', 'og:image:height', image.height),
        ('property', 'og:url', meta['url']), ('property', 'og:type', 'article'),
        ('property', 'og:site_name', 'GraviQuest'), ('name', 'twitter:card', 'summary_large_image'),
        ('name', 'twitter:title', meta['title']), ('name', 'twitter:description', meta['description']),
        ('name', 'twitter:image', meta['image_url']),
    ]
    return '\n'.join(f'<meta {attr}="{key}" content="{escape(value)}">' for attr, key, value in tags) + (
        f'\n<link rel="canonical" href="{escape(meta["url"])}">\n')


# Match only existing metadata tags and leave scripts, CSS and body unchanged.
_OLD_META = re.compile(r'<meta\b(?=[^>]*\b(?:property|name)\s*=\s*["\'](?:og:|twitter:))[^>]*>\s*', re.I)
_OLD_CANONICAL = re.compile(r'<link\b(?=[^>]*\brel\s*=\s*["\']canonical["\'])[^>]*>\s*', re.I)
_OLD_DESCRIPTION = re.compile(r'<meta\b(?=[^>]*\bname\s*=\s*["\']description["\'])[^>]*>', re.I)


def render_head(html, meta):
    head, separator, body = html.partition('</head>')
    if not separator:
        raise ValueError('Public page missing head')
    head = _OLD_META.sub('', head)
    head = _OLD_CANONICAL.sub('', head)
    head = _OLD_DESCRIPTION.sub(lambda _: f'<meta name="description" content="{escape(meta["description"])}">', head)
    head = re.sub(r'<title>.*?</title>', lambda _: f'<title>{escape(meta["title"])} · GraviQuest</title>', head, count=1, flags=re.S)
    return head + metadata_tags(meta) + separator + body


@require_safe
def social_image(request, slug, essay, digest):
    item = ContentItem.objects.filter(slug=slug, status=ContentItem.Status.PUBLISHED).first()
    if not item:
        raise Http404
    image = resolve(item, essay)['image']
    if digest != image.digest:
        raise Http404
    try:
        response = FileResponse(image.path.open('rb'), content_type=image.mime)
    except OSError:
        raise Http404
    # Revalidate against the published projection: old URLs must not serve a
    # draft/unpublished image. Equal image bytes retain their URL on text edits.
    response['Cache-Control'] = 'public, no-cache, must-revalidate'
    response['ETag'] = '"' + image.digest + '"'
    response['X-Content-Type-Options'] = 'nosniff'
    return response
