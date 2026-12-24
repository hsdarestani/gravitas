"""The contract between versioned presentation fields and source markup."""
from pathlib import Path
import re
from functools import lru_cache

from django.conf import settings
from lxml import etree, html


PAGES = {
    'home': ('Homepage', 'index.html'),
    'topics': ('Topics', 'topics.html'),
    'lab': ('Lab', 'lab.html'),
    'education': ('Education', 'education.html'),
    'community': ('Community', 'community.html'),
    'learn': ('Learn', 'learn.html'),
    'about': ('About', 'about.html'),
    'support': ('Support GraviQuest', 'support.html'),
}
SUPPORT_FIELDS = {
    'heading_accent': ('Hero heading, emphasis', 'text', 220),
    'hero_description': ('Hero description', 'text', 500),
    'panel_heading': ('Contribution panel heading', 'text', 220),
    'frequency_label': ('Frequency legend', 'text', 120),
    'monthly_label': ('Monthly frequency button', 'text', 50),
    'once_label': ('One-time frequency button', 'text', 50),
    'custom_label': ('Custom amount form label', 'text', 90),
    'total_label': ('Contribution total label', 'text', 90),
    'total_unit': ('Contribution total billing interval', 'text', 220),
    'checkout_cta': ('Checkout button label', 'text', 220),
    'payment_notice': ('Payment and privacy notice', 'text', 350),
    'impact_heading': ('Impact heading', 'text', 220),
    'faq_heading': ('FAQ heading', 'text', 220),
    'research_heading': ('Research title', 'text', 220),
    'research_description': ('Research description', 'text', 500),
    'communication_heading': ('Science communication title', 'text', 220),
    'communication_description': ('Science communication description', 'text', 500),
    'technology_heading': ('Lab & technology title', 'text', 220),
    'technology_description': ('Lab & technology description', 'text', 500),
    'community_heading': ('People & community title', 'text', 220),
    'community_description': ('People & community description', 'text', 500),
}
FIELDS = {
    'title': ('Page title', 'text', 160),
    'description': ('Search description', 'text', 300),
    'heading': ('Main heading', 'text', 220),
    'summary': ('Hero description', 'text', 400),
    'cta_label': ('Topics button label', 'text', 72),
    'cta_link': ('Topics button destination', 'link', 100),
    'hero_spacing': ('Hero spacing', 'spacing', 16),
}
HOME_FIELDS = ('summary', 'cta_label', 'cta_link', 'hero_spacing')
TEXT_ATTRIBUTES = ('aria-label', 'placeholder')
LINKS = ('/topics', '/lab', '/learn', '/education', '/community', '/about',
         '/topic-answer-that-looked-right')


@lru_cache(maxsize=12)
def copy_specs(page):
    # Only explicit IDs in the shipped template qualify. Never derive keys
    # from translated text, DOM position or a user-submitted selector.
    specs = {}
    for node in document(page).xpath('//*[@data-visual-field]'):
        key = node.get('data-visual-field')
        if not re.fullmatch(r'(shared|copy)_[a-z0-9_]+', key):
            continue
        if key in specs or len(node):
            raise ValueError('invalid_copy_binding')
        label = key.removeprefix('copy_').replace('_', ' ').capitalize()
        short = node.tag in ('a', 'button') or key.startswith('shared_nav_')
        specs[key] = (label, 'text', 100 if short else 650)
    return specs


def staging_topics():
    from .models import ContentItem
    return ContentItem.objects.filter(kind='topic', status='published')


def topic_for(page):
    if not getattr(settings, 'GRAVIQUEST_STAGING', False) or not isinstance(page, str):
        return None
    if not re.fullmatch(r'topic-[1-9][0-9]{0,17}', page):
        return None
    return staging_topics().filter(pk=int(page[6:])).first()


def registered(page):
    return page in PAGES or topic_for(page) is not None


def fields_for(page):
    if page.startswith('topic-'):
        return ('heading',)

    defaults = ('title', 'description', 'heading')
    defaults += tuple(copy_specs(page))
    if page == 'home':
        return (*defaults, *HOME_FIELDS)
    if page == 'support':
        return (*defaults, *SUPPORT_FIELDS)
    return defaults


def spec_for(page, field):
    if page == 'support' and field in SUPPORT_FIELDS:
        return SUPPORT_FIELDS[field]
    if field == 'heading':
        return FIELDS[field]
    if field in copy_specs(page):
        return copy_specs(page)[field]
    return FIELDS[field]


def source(page):
    if page not in PAGES:
        raise ValueError('unknown_page')
    return Path(settings.BASE_DIR).parent / PAGES[page][1]


def document(page):
    if page.startswith('topic-'):
        item = topic_for(page)
        if not item:
            raise ValueError('unknown_page')
        dedicated = item.slug == 'answer-that-looked-right'
        template = 'topic-answer-that-looked-right.html' if dedicated else 'topic.html'
        root = html.document_fromstring((Path(settings.BASE_DIR).parent / template).read_text())
        if dedicated:
            heading = root.xpath('//h1[@data-t1="title"]')[0]
            for status in root.xpath('//*[@data-t1-status]'):
                status.drop_tree()
        else:
            main = root.xpath('//*[@data-topic-shell]')[0]
            for child in list(main):
                main.remove(child)
            section = etree.SubElement(main, 'section', {'class':'page-head'})
            container = etree.SubElement(section, 'div', {'class':'g-container'})
            heading = etree.SubElement(container, 'h1')
            etree.SubElement(container, 'p', {'class':'g-lead'}).text = item.topic_data.get('hero_lead') or item.summary
        heading.set('data-visual-field', 'heading')
        heading.text = item.title
        return root
    return html.document_fromstring(source(page).read_text(encoding='utf-8'))


def element(root, field):
    matches = root.xpath('//*[@data-visual-field=$field]', field=field)
    if len(matches) != 1:
        raise ValueError('invalid_source_registry')
    return matches[0]


def values_for(page, *, available_only=False):
    root = document(page)
    result = {}
    for field in fields_for(page):
        try:
            node = element(root, field)
        except ValueError:
            if available_only:
                continue
            raise
        if field == 'description':
            value = node.get('content')
        elif field == 'cta_link':
            value = node.get('href')
        elif field == 'hero_spacing':
            value = node.get('data-visual-spacing', 'standard')
        elif node.get('data-visual-attribute') in TEXT_ATTRIBUTES:
            value = node.get(node.get('data-visual-attribute'))
        else:
            value = ' '.join(node.text_content().split())
        if available_only and not isinstance(value, str):
            continue
        result[field] = value
    return result


def validate_edits(page, edits):
    if not isinstance(edits, dict) or not edits or set(edits) - set(fields_for(page)):
        raise ValueError('unsupported_visual_fields')
    clean = {}
    for field, value in edits.items():
        _, kind, limit = spec_for(page, field)
        if not isinstance(value, str) or not value.strip() or len(value) > limit or re.search(r'[<>\x00-\x1f\x7f]', value):
            raise ValueError('invalid_visual_value')
        value = value.strip()
        if ((kind == 'link' and value not in LINKS)
                or (kind == 'spacing' and value not in ('standard', 'compact', 'roomy'))):
            raise ValueError('unsupported_visual_value')
        clean[field] = value
    return clean


def rendered_document(page, overrides):
    root = document(page)
    if overrides:
        for field, value in validate_edits(page, overrides).items():
            node = element(root, field)
            if field == 'description':
                node.set('content', value)
            elif field == 'cta_link':
                node.set('href', value)
            elif field == 'hero_spacing':
                node.set('data-visual-spacing', value)
            elif node.get('data-visual-attribute') in TEXT_ATTRIBUTES:
                node.set(node.get('data-visual-attribute'), value)
            else:
                for child in list(node):
                    node.remove(child)
                node.text = value
                for reference in root.xpath('//*[@data-visual-ref=$field]', field=field):
                    reference.text = value
    return root


def serialize_document(root):
    return html.tostring(root, encoding='unicode', doctype='<!doctype html>')


def preview(page, overrides):
    root = rendered_document(page, overrides)
    if page == 'support':
        # The public script reveals these controls. Previews never run checkout.
        for node in root.xpath('//*[@id="give-form" or @id="gift-summary" or @id="gift-copy"]'):
            node.attrib.pop('hidden', None)
        for node in root.xpath('//details'):
            node.set('open', '')
    # Scripts in the published website are permitted only outside this editor.
    for node in root.xpath('//script|//iframe|//object|//embed|//base|//meta[@http-equiv]'):
        node.drop_tree()
    for node in root.xpath('//*[@src or @href or @srcset or @poster]'):
        for name in ('src', 'href', 'srcset', 'poster'):
            value = node.get(name)
            if value:
                node.set(name, re.sub(r'(^|[ ,])(?:\./)?(assets/)', r'\1/\2', value))
    stylesheet = etree.SubElement(root.find('head'), 'link', rel='stylesheet')
    stylesheet.set('href', '/assets/ws/ws-release-center.css')
    return serialize_document(root)
