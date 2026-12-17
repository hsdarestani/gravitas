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


# An inline editorial example must not consume the next real figure's closing marker.
_FIGURE_EXAMPLE = re.compile(
    r'^:::[ \t]+figure[ \t]+id=\.\.\.[ \t]+src=\.\.\.[ \t]+:::[^\n]*', re.M,
)


def _figure_source(markdown):
    source = markdown.replace('\r\n', '\n').replace('\r', '\n')
    return _FIGURE_EXAMPLE.sub('', source)


FIGURE_BLOCK = re.compile(r'^:::[ \t]+figure[ \t]+([^\n]+)\n(.*?)^:::[ \t]*$', re.M | re.S)
ASSET_METADATA = {'Asset-Wide', 'Asset-Narrow', 'Asset-Image'}
MAX_JPEG = 10 * 1024 * 1024


def media_name(raw):
    import hashlib
    return hashlib.sha256(raw).hexdigest()[:32] + '.jpg'


def validate_jpeg(raw):
    """Reject malformed or oversized JPEGs before placing them on the media volume."""
    if len(raw) > MAX_JPEG or not raw.startswith(b'\xff\xd8') or not raw.endswith(b'\xff\xd9'):
        raise ValueError('invalid_jpeg')
    position = 2
    while position + 4 <= len(raw):
        if raw[position] != 0xff:
            break
        while position < len(raw) and raw[position] == 0xff:
            position += 1
        if position + 3 > len(raw):
            break
        marker = raw[position]
        position += 1
        size = int.from_bytes(raw[position:position + 2], 'big')
        if size < 2 or position + size > len(raw):
            break
        if marker in {0xc0, 0xc1, 0xc2, 0xc3} and size >= 8:
            height = int.from_bytes(raw[position + 3:position + 5], 'big')
            width = int.from_bytes(raw[position + 5:position + 7], 'big')
            if width and height and width * height <= 20_000_000:
                return
            break
        if marker == 0xda:
            break
        position += size
    raise ValueError('invalid_or_oversized_jpeg')


def prepare_asset_markdown(markdown, read_asset):
    """Resolve figure assets from the canonical Nextcloud folder.

    read_asset(relative_path) returns (bytes, etag). The returned Markdown is a
    publication snapshot only; the canonical Markdown and binary files are
    never modified. Existing embedded Asset-* metadata is replaced on every
    poll so a changed SVG/JPG cannot be masked by an old database snapshot.
    """
    import base64
    import hashlib

    markdown = _figure_source(markdown)
    manifest = {}
    media = {}
    resolved = 0

    def replace(match):
        nonlocal resolved
        argument, body = match.groups()
        args = FIGURE_ARGS.fullmatch(argument.strip())
        if args is None:
            if re.search(r'\bsrc=', argument):
                raise ValueError('invalid_figure_asset_reference')
            return match.group(0)

        alt_match = re.search(r'(?m)^Alt:[ \t]*(.+?)\s*$', body)
        if not alt_match or not alt_match.group(1).strip():
            raise ValueError('figure_alt_text_required')
        alt = alt_match.group(1).strip()
        clean_lines = []
        for line in body.splitlines():
            key, sep, _value = line.partition(': ')
            if sep and key in ASSET_METADATA:
                continue
            clean_lines.append(line)
        clean_body = '\n'.join(clean_lines).rstrip()

        def read(name):
            asset_result = read_asset(name)
            if len(asset_result) == 3:
                raw, etag, file_id = asset_result
            else:
                raw, etag = asset_result
                file_id = ''
            if not isinstance(raw, bytes) or not raw or not isinstance(etag, str) or not etag:
                raise ValueError('figure_asset_unavailable')
            manifest[name] = {
                'etag': etag,
                'sha256': hashlib.sha256(raw).hexdigest(),
                'size': len(raw),
                'kind': 'svg' if name.endswith('.svg') else 'jpg',
                'file_id': str(file_id or ''),
            }
            return raw

        wide_name = args['src']
        wide = read(wide_name)
        if wide_name.endswith('.svg'):
            narrow_name = args['narrow']
            if not narrow_name:
                raise ValueError('responsive_svg_variant_required')
            narrow = read(narrow_name)
            safe_svg(wide, alt)
            safe_svg(narrow, alt)
            metadata = (
                'Asset-Wide: ' + base64.b64encode(wide).decode('ascii') + '\n'
                'Asset-Narrow: ' + base64.b64encode(narrow).decode('ascii') + '\n'
            )
        else:
            if args['narrow']:
                raise ValueError('unexpected_narrow_jpg_variant')
            validate_jpeg(wide)
            name = media_name(wide)
            media[name] = wide
            metadata = f'Asset-Image: /api/content/media/{name}/\n'
            manifest[wide_name]['media_name'] = name

        resolved += 1
        return f'::: figure {argument.strip()}\n{clean_body}\n{metadata}:::'

    prepared = FIGURE_BLOCK.sub(replace, markdown)
    if re.search(r'^:::[ \t]+figure[ \t]+[^\n]*\bsrc=', markdown, re.M) and resolved == 0:
        raise ValueError('figure_asset_blocks_not_parsed')
    return prepared, manifest, media, resolved


def figure_dependencies(markdown):
    """Return canonical relative paths referenced by editorial figure blocks."""
    dependencies = set()
    for match in FIGURE_BLOCK.finditer(_figure_source(markdown or '')):
        args = FIGURE_ARGS.fullmatch(match.group(1).strip())
        if not args:
            continue
        dependencies.add(args['src'])
        if args['narrow']:
            dependencies.add(args['narrow'])
    return dependencies
