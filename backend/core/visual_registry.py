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

}

FIELDS = {
    'title': ('Page title', 'text', 160),
    'description': ('Search description', 'text', 300),
    'heading': ('Main heading', 'text', 220),
    'summary': ('Hero description', 'text', 400),
    'cta_label': ('Topics button label', 'text', 72),
}
TEXT_ATTRIBUTES = ('aria-label', 'placeholder')
LINKS = ()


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


def registered(page):
    return page in PAGES


def fields_for(page):
    return ('title', 'description', 'heading', *copy_specs(page), *(('summary',) if page == 'home' else ()))


def spec_for(page, field):
    return FIELDS[field] if field in FIELDS else copy_specs(page)[field]


def source(page):
    if page not in PAGES:
        raise ValueError('unknown_page')
    repo = Path(settings.BASE_DIR).parent / PAGES[page][1]
    return repo if repo.is_file() else Path('/var/www/gravitas') / PAGES[page][1]


def document(page):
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
