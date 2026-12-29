"""Authoritative anonymous HTML snapshots and their managed staging source."""
from functools import lru_cache
from hashlib import sha256

from django.conf import settings
from django.core.management.base import CommandError
from lxml import html

from . import topic_01
from .models import PublicPageSnapshot
from .pulsar_public_context import clean_text, public_topic_catalog, page_observation, public_href


# The workspace, account, preview templates and private research pack are
# deliberately outside the public editorial inventory.
PAGES = (
    'index', 'about', 'brand', 'community', 'education', 'education-de', 'forum', 'forum-thread',
    'impressum', 'lab', 'lab-prompt-bias', 'lab-protein-stability',
    'lab-scientific-visualization', 'learn', 'newsletter', 'privacy',
    'science-evidence', 'topics', 'topic-answer-that-looked-right',
)


def _text(node, limit=30000):
    return clean_text(' '.join(node.itertext()), limit)


def _class(node, name):
    return name in (node.get('class') or '').split()


def _page_content(document, name):
    areas = document.xpath('//body' if name == 'science-evidence' else '//main')
    if not areas:
        raise CommandError(f'{name}.html has no public main content')
    main = areas[0]
    for node in main.xpath('.//script|.//style|.//svg|.//template|.//noscript|.//*[@data-public-context-skip]'):
        node.drop_tree()
    heading = main.xpath('.//h1') or document.xpath('//title')
    featured = {}
    if name == 'index':
        href = next(iter(main.xpath('.//*[@data-public-featured-topic]/@data-public-featured-topic')), '')
        if public_href(href):
            featured = {'featured_href': href, 'featured_topic_key': href.lstrip('/').removesuffix('.html')}

    legacy_essays = {}
    for node in main.xpath('.//*[@data-public-context-essay]'):
        depth = node.get('data-public-context-essay')
        if depth in {'overview', 'deep'}:
            legacy_essays.setdefault(depth, []).append(_text(node))
        node.drop_tree()

    actions = [
        {'label': _text(node, 100), 'href': node.get('href')}
        for node in main.xpath('.//a[@href]|.//button')
        if _class(node, 'g-btn') or node.get('href', '').startswith('#')
    ]
    sections = []
    # Walk all text once and group it by the nearest named section. Inline
    # spans, source lists, tables and transcript lines remain in reading order.
    section = {'id': '', 'title': '', 'text': ''}
    parts = []

    def finish_section():
        if parts:
            section['text'] = clean_text(' '.join(parts), 60000)
            if section['text']:
                sections.append(section.copy())
            parts.clear()

    def walk(node):
        previous = None
        if node.tag == 'section':
            finish_section()
            previous = section.copy()
            titles = node.xpath('./h2|./*/h2|./*/h1')
            section.update(id=node.get('id', ''), title=_text(titles[0], 200) if titles else '', text='')
        if node.text:
            parts.append(node.text)
        for child in node:
            walk(child)
            if child.tail:
                parts.append(child.tail)
        if previous is not None:
            finish_section()
            section.update(previous)

    walk(main)
    finish_section()
    catalog = []
    if name == 'topics':
        # The shelf's cards (topics.html): an open Topic is a link, a planned
        # one is not a link at all.
        for node in main.xpath('.//*[@data-topic-live or @data-topic-planned][.//h3]'):
            catalog.append({
                'title': _text(node.xpath('.//h3')[0], 220),
                'status': 'planned' if _class(node, 'is-soon') else 'open',
                'href': next(iter(node.xpath('.//a/@href')), ''),
            })
    return {
        'observation': page_observation({'heading': _text(heading[0], 180) if heading else '', 'actions': actions}),
        'sections': sections, 'legacy_essays': legacy_essays,
        'topic_catalog': public_topic_catalog(catalog), **featured,
    }


OPTIONAL_PAGES = ('terms',)


def static_pages(source):
    """Parse only the anonymous editorial inventory from a deployed release."""
    pages = {}
    for name in (*PAGES, *OPTIONAL_PAGES):
        path = source / f'{name}.html'
        if name in OPTIONAL_PAGES and not path.is_file():
            continue
        try:
            body = path.read_bytes()
            document = html.document_fromstring(body, parser=html.HTMLParser(
                encoding='utf-8', remove_comments=True,
            ))
        except (OSError, ValueError, html.etree.ParserError) as exc:
            raise CommandError(f'Could not read public page {path.name}') from exc
        page = _page_content(document, name)
        page['revision'] = sha256(body).hexdigest()
        pages['/' if name == 'index' else f'/{name}'] = page
    return pages


def apply_published_topic(pages, topic):
    """Refresh the dynamic Topic and every featured reference to it on read."""
    pages = pages.copy()
    path = '/' + topic_01.PAGE
    if topic:
        prior = pages.get(path, {})
        pages[path] = {
            **prior, 'sections': topic['sections'], 'revision': topic['revision'],
            'updated': topic['revision'],
            'observation': {**prior.get('observation', {}), 'heading': topic['title']},
        }
    if '/' in pages:
        home = pages['/'].copy()
        featured_href = home.pop('featured_href', '')
        key = home.pop('featured_topic_key', '')
        if key or featured_href or 'featured_href' in home.get('observation', {}):
            observation = home.get('observation', {}).copy()
            href = featured_href or observation.get('featured_href', '')
            featured = pages.get('/' + key) if key else pages.get(href.split('#')[0])
            if href.split('#')[0] == path and not topic:
                featured = None
            observation.update(
                featured_topic=featured.get('observation', {}).get('heading', '') if featured else '',
                featured_href=href if featured else '',
            )
            home['observation'] = observation
            pages['/'] = home
    return pages


@lru_cache(maxsize=2)
def deployed_static_pages(source):
    # Nginx's prepared public tree is immutable for a managed release SHA.
    return static_pages(source)


def public_pages():
    source = getattr(settings, 'PULSAR_STAGING_PUBLIC_ROOT', None)
    if source and source.is_dir():
        pages = deployed_static_pages(source)
    else:
        pages = dict(PublicPageSnapshot.objects.values_list('path', 'content'))
    topic = topic_01.snapshot()
    projected = apply_published_topic(pages, topic)
    if not topic:
        projected.pop('/' + topic_01.PAGE, None)
    return projected
