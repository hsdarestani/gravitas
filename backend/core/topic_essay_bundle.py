"""Validate the editorial ZIP without extracting or publishing arbitrary files."""
import base64
import hashlib
import re
from zipfile import ZipFile

from .topic_essay_figures import FIGURE_ARGS, safe_svg

ESSAYS = {
    'overview': 'essay-1-the-reference-that-never-existed.md',
    'deep': 'essay-2-cheap-to-produce-costly-to-trust.md',
}
FIGURE = re.compile(r'^:::[ \t]+figure[ \t]+([^\n]+)\n(.*?)^:::[ \t]*$', re.M | re.S)
FILE = re.compile(r'figures/(?:png/)?[a-z0-9_.-]+\.(?:png|jpg|svg)\Z')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def media_name(data):
    return digest(data)[:32] + '.jpg'


def validate_jpeg(raw):
    # Require JPEG framing plus a bounded start-of-frame before any scan.
    if not raw.startswith(b'\xff\xd8') or not raw.endswith(b'\xff\xd9'):
        raise ValueError('invalid JPEG framing')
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
    raise ValueError('invalid or oversized JPEG frame')


def load_bundle(path):
    with ZipFile(path) as archive:
        files = {}
        total = 0
        for info in archive.infolist():
            if info.is_dir():
                continue
            name = info.filename
            if (name in files or (name not in ESSAYS.values() and name != 'figures/README.md'
                                 and not FILE.fullmatch(name))):
                raise ValueError('unexpected or duplicate bundle path')
            total += info.file_size
            if total > 24 * 1024 * 1024 or info.file_size > 2 * 1024 * 1024:
                raise ValueError('bundle exceeds limits')
            files[name] = archive.read(info)
        if not set(ESSAYS.values()) <= files.keys():
            raise ValueError('missing essay')
    media = {}
    sources = {}
    for slot, filename in ESSAYS.items():
        markdown = files[filename].decode('utf-8-sig').replace('\r\n', '\n').replace('\r', '\n')
        seen = set()

        def figure(match):
            argument, body = match.groups()
            args = FIGURE_ARGS.fullmatch(argument)
            if args is None or args['id'] in seen:
                raise ValueError('invalid or duplicate figure specification')
            seen.add(args['id'])
            alt_match = re.search(r'^Alt: (.+)$', body, re.M)
            if not alt_match or re.search(r'^Asset-', body, re.M):
                raise ValueError('missing alt text or reserved metadata')
            alt = alt_match[1]
            raw = files[args['src']]
            if args['src'].endswith('.svg'):
                narrow = files[args['narrow']]
                safe_svg(raw, alt)
                safe_svg(narrow, alt)
                metadata = ('Asset-Wide: ' + base64.b64encode(raw).decode() + '\n'
                            'Asset-Narrow: ' + base64.b64encode(narrow).decode() + '\n')
            else:
                if args['narrow']:
                    raise ValueError('unexpected narrow JPG asset')
                validate_jpeg(raw)
                name = media_name(raw)
                media[name] = raw
                metadata = f'Asset-Image: /api/content/media/{name}/\n'
            return f'::: figure {argument}\n{body.rstrip()}\n{metadata}:::'
        rendered_source = FIGURE.sub(figure, markdown)
        if not seen or len(rendered_source.encode()) > 1024 * 1024:
            raise ValueError('invalid essay size or no figures')
        sources[slot] = rendered_source
    # Keep every original asset, including PNG alternates and author README,
    # in the canonical project folder, not in the repository or public media.
    assets = {name: raw for name, raw in files.items() if name.startswith('figures/')}
    return sources, assets, media
