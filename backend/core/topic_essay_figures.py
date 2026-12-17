"""Safe, self-contained publication format for the editorial figure bundle.

SVG markup is reconstructed from a restricted, non-interactive vocabulary.
Uploaded CSS is never emitted; palette and responsive behavior live in site CSS.
"""
import base64
import binascii
import re
from html import escape
from xml.etree import ElementTree as ET

SVG_NS = 'http://www.w3.org/2000/svg'
TAGS = {'svg', 'desc', 'style', 'rect', 'text', 'tspan', 'circle', 'line', 'path'}
ATTRS = set('class lang viewBox width height x y x1 y1 x2 y2 cx cy r rx d '
            'font-family font-size font-weight font-style text-anchor stroke-width '
            'stroke-linejoin shape-rendering paint-order direction unicode-bidi '
            'fill letter-spacing'.split())
CLASS = re.compile(r'gq-[a-z0-9-]+(?: gq-[a-z0-9-]+)*')
FIGURE_ARGS = re.compile(
    r'id=(?P<id>[a-z0-9-]+) src=(?P<src>figures/[a-z0-9_.-]+\.(?:svg|jpg))'
    r'(?: narrow=(?P<narrow>figures/[a-z0-9_.-]+\.svg))?\Z'
)
MEDIA = re.compile(r'/api/content/media/[a-f0-9]{32}\.jpg/\Z')
MAX_SVG = 128 * 1024


def safe_svg(raw, alt):
    if len(raw) > MAX_SVG or b'<!' in raw:
        raise ValueError('unsupported SVG document')
    root = ET.fromstring(raw)
    if root.tag != f'{{{SVG_NS}}}svg':
        raise ValueError('invalid SVG root')

    def convert(node, root_node=False):
        if not node.tag.startswith(f'{{{SVG_NS}}}'):
            raise ValueError('invalid SVG namespace')
        tag = node.tag.split('}', 1)[1]
        if tag not in TAGS or (tag == 'svg' and not root_node):
            raise ValueError('unsupported SVG element')
        if tag == 'style':
            # Untrusted CSS never becomes live document CSS.
            return None
        new = ET.Element(tag)
        for key, value in node.attrib.items():
            if key in {'id', 'aria-labelledby', 'role'}:
                continue
            if key == '{http://www.w3.org/XML/1998/namespace}space':
                key = 'xml:space'
            elif key not in ATTRS:
                raise ValueError('unsupported SVG attribute')
            if key == 'class' and not CLASS.fullmatch(value):
                raise ValueError('unsupported SVG class')
            if key == 'fill' and value != 'none':
                raise ValueError('unsupported SVG fill')
            if any(c in value for c in ('<', '>', '\\', ';', '{', '}')) or re.search(r'url\s*\(|javascript:', value, re.I):
                raise ValueError('unsupported SVG attribute value')
            new.set(key, value)
        new.text = node.text
        new.tail = node.tail
        for child in node:
            converted = convert(child)
            if converted is not None:
                new.append(converted)
        return new

    result = convert(root, True)
    if not re.fullmatch(r'0 0 [0-9]+(?:\.[0-9]+)? [0-9]+(?:\.[0-9]+)?', result.get('viewBox', '')):
        raise ValueError('invalid SVG viewBox')
    result.set('xmlns', SVG_NS)
    result.set('role', 'img')
    result.set('aria-label', alt)
    return ET.tostring(result, encoding='unicode')


def _decode_svg(value, alt):
    if len(value) > (MAX_SVG * 4 // 3 + 8):
        raise ValueError('encoded SVG too large')
    return safe_svg(base64.b64decode(value, validate=True), alt)


def asset_figure(argument, source, inline_markup):
    """Return None for legacy figure specs, otherwise safe publication HTML."""
    match = FIGURE_ARGS.fullmatch(argument)
    if not match:
        return None
    metadata = {}
    caption = []
    for line in source.strip().splitlines():
        key, sep, value = line.partition(': ')
        if sep and key in {'Alt', 'Asset-Wide', 'Asset-Narrow', 'Asset-Image'}:
            metadata[key] = value.strip()
        else:
            caption.append(line)
    alt = metadata.get('Alt', '')
    caption_html = '\n'.join(caption).strip()
    # Caption lines remain normal editorial text; technical metadata is hidden.
    markup = '<figcaption>' + inline_markup(caption_html) + '</figcaption>'
    try:
        if match['src'].endswith('.svg'):
            wide = _decode_svg(metadata['Asset-Wide'], alt)
            narrow = _decode_svg(metadata['Asset-Narrow'], alt)
            visual = ('<div class="ta-figure-wide">' + wide + '</div>'
                      '<div class="ta-figure-narrow">' + narrow + '</div>')
        else:
            url = metadata['Asset-Image']
            if not MEDIA.fullmatch(url):
                raise ValueError('invalid figure asset URL')
            visual = f'<img src="{escape(url)}" alt="{escape(alt)}" loading="lazy" decoding="async">'
    except (ValueError, KeyError, binascii.Error, ET.ParseError):
        # A draft without assets must never generate broken links or expose
        # technical metadata; the meaningful alternative is still available.
        visual = f'<p class="ta-figure-unavailable">{escape(alt)}</p>'
    return '<figure class="ta-essay-figure ta-essay-figure--asset">' + visual + markup + '</figure>'
