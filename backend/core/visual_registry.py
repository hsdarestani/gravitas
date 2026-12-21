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
    'home_label': ('Home link accessible label', 'text', 120),
    'navigation_label': ('Navigation accessible label', 'text', 120),
    'nav_topics': ('Topics navigation link', 'text', 40),
    'nav_lab': ('Lab navigation link', 'text', 40),
    'nav_learn': ('Learn navigation link', 'text', 40),
    'nav_community': ('Community navigation link', 'text', 40),
    'nav_support': ('Support navigation link', 'text', 40),
    'preview_label': ('Preview badge', 'text', 40),
    'theme_label': ('Theme switch accessible label', 'text', 120),
    'hero_kicker': ('Hero eyebrow', 'text', 220),
    'heading': ('Hero heading, first line', 'text', 220),
    'heading_second': ('Hero heading, second line', 'text', 220),
    'heading_accent': ('Hero heading, accent', 'text', 220),
    'hero_description': ('Hero description', 'text', 500),
    'orbit_label': ('Orbit illustration accessible label', 'text', 120),
    'orbit_caption': ('Orbit caption', 'text', 220),
    'panel_heading': ('Contribution panel heading', 'text', 220),
    'panel_description': ('Contribution panel description', 'text', 220),
    'frequency_label': ('Frequency group accessible label', 'text', 120),
    'monthly_label': ('Monthly frequency button', 'text', 50),
    'once_label': ('One-time frequency button', 'text', 50),
    'supporter_name': ('Supporter plan name', 'text', 50),
    'supporter_once': ('One-time €5 preset label', 'text', 50),
    'supporter_unit': ('Supporter billing interval label', 'text', 36),
    'contributor_name': ('Contributor plan name', 'text', 50),
    'contributor_once': ('One-time €10 preset label', 'text', 50),
    'contributor_unit': ('Contributor billing interval label', 'text', 36),
    'patron_name': ('Patron plan name', 'text', 50),
    'patron_once': ('One-time €25 preset label', 'text', 50),
    'patron_unit': ('Patron billing interval label', 'text', 36),
    'founding_patron_name': ('Founding Patron plan name', 'text', 50),
    'founding_patron_once': ('One-time €50 preset label', 'text', 50),
    'founding_patron_unit': ('Founding Patron billing interval label', 'text', 36),
    'custom_label': ('Custom amount form label', 'text', 90),
    'custom_placeholder': ('Custom amount placeholder', 'text', 120),
    'total_label': ('Contribution total label', 'text', 90),
    'total_unit': ('Contribution total billing interval', 'text', 220),
    'total_error': ('Invalid amount message', 'text', 220),
    'checkout_cta': ('Checkout button label', 'text', 220),
    'checkout_cta_unit': ('Checkout button billing interval', 'text', 220),
    'checkout_cta_error': ('Checkout button invalid amount label', 'text', 220),
    'payment_notice': ('Payment and privacy notice', 'text', 350),
    'impact_kicker': ('Impact eyebrow', 'text', 220),
    'impact_heading': ('Impact heading', 'text', 220),
    'approach_kicker': ('Approach eyebrow', 'text', 220),
    'approach_heading': ('Approach heading, first line', 'text', 220),
    'approach_heading_second': ('Approach heading, second line', 'text', 220),
    'faq_kicker': ('FAQ eyebrow', 'text', 220),
    'faq_heading': ('FAQ heading', 'text', 220),
    'impact_description': ('Impact description', 'text', 500),
    'plans_heading': ('Plan details section title', 'text', 220),
    'supporter_description': ('Supporter plan description', 'text', 500),
    'supporter_benefit': ('Supporter plan impact', 'text', 500),
    'contributor_description': ('Contributor plan description', 'text', 500),
    'contributor_benefit': ('Contributor plan impact', 'text', 500),
    'patron_description': ('Patron plan description', 'text', 500),
    'patron_benefit': ('Patron plan impact', 'text', 500),
    'founding_patron_description': ('Founding Patron plan description', 'text', 500),
    'founding_patron_benefit': ('Founding Patron plan impact', 'text', 500),
    'research_heading': ('Research title', 'text', 220),
    'research_description': ('Research description', 'text', 500),
    'communication_heading': ('Science communication title', 'text', 220),
    'communication_description': ('Science communication description', 'text', 500),
    'technology_heading': ('Lab & technology title', 'text', 220),
    'technology_description': ('Lab & technology description', 'text', 500),
    'community_heading': ('People & community title', 'text', 220),
    'community_description': ('People & community description', 'text', 500),
    'curiosity_statement': ('Curiosity statement', 'text', 220),
    'curiosity_description': ('Curiosity description', 'text', 220),
    'openness_statement': ('Openness statement', 'text', 220),
    'openness_description': ('Openness description', 'text', 220),
    'faq_once_question': ('One-time contributions FAQ question', 'text', 220),
    'faq_once_answer': ('One-time contributions FAQ answer', 'text', 650),
    'faq_use_question': ('Use of funds FAQ question', 'text', 220),
    'faq_use_answer': ('Use of funds FAQ answer', 'text', 650),
    'faq_access_question': ('Access FAQ question', 'text', 220),
    'faq_access_answer': ('Access FAQ answer', 'text', 650),
    'faq_cancel_question': ('Subscription management FAQ question', 'text', 220),
    'faq_cancel_answer': ('Subscription management FAQ answer', 'text', 650),
    'footer_statement': ('Footer brand statement', 'text', 220),
    'footer_link': ('Back-to-support link', 'text', 80),
    'summary_heading': ('Checkout summary heading', 'text', 220),
    'monthly_confirmation': ('Monthly checkout summary label', 'text', 220),
    'once_confirmation': ('One-time checkout summary label', 'text', 220),
    'summary_notice': ('Checkout mock payment notice', 'text', 500),
    'summary_close': ('Close checkout button', 'text', 80),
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


def fields_for(page):
    defaults = ('title', 'description', 'heading')
    defaults += tuple(copy_specs(page))
    if page == 'home':
        return (*defaults, *HOME_FIELDS)
    if page == 'support':
        return ('title', 'description', *SUPPORT_FIELDS)
    return defaults


def spec_for(page, field):
    if page == 'support' and field in SUPPORT_FIELDS:
        return SUPPORT_FIELDS[field]
    if field in copy_specs(page):
        return copy_specs(page)[field]
    return FIELDS[field]


def source(page):
    if page not in PAGES:
        raise ValueError('unknown_page')
    if page == 'support':
        return Path(__file__).parent / 'templates/core/copy_support.html'
    root = Path(getattr(settings, 'GRAVITAS_PUBLIC_ROOT', Path(settings.BASE_DIR).parent))
    return root / PAGES[page][1]


def document(page):
    return html.document_fromstring(source(page).read_text(encoding='utf-8'))


def element(root, field):
    matches = root.xpath('//*[@data-visual-field=$field]', field=field)
    if len(matches) != 1:
        raise ValueError('invalid_source_registry')
    return matches[0]


def values_for(page):
    root = document(page)
    result = {}
    for field in fields_for(page):
        node = element(root, field)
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
