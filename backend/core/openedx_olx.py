"""Prepare standard Studio OLX exports for private staging imports."""
import gzip
import io
import json
import re
import tarfile
from contextlib import contextmanager
from pathlib import PurePosixPath
from tempfile import SpooledTemporaryFile

from lxml import etree

OLX_MAX_BYTES = 20 * 1024 * 1024
OLX_MAX_UNPACKED = 128 * 1024 * 1024
_METADATA_MAX_BYTES = 4 * 1024 * 1024
_PRIVATE_COURSE = {
    'catalog_visibility': 'none',
    'course_visibility': 'private',
    'invitation_only': True,
    'allow_public_wiki_access': False,
}


def _entry_name(entry):
    name = PurePosixPath(entry.name)
    if name.is_absolute() or '..' in name.parts or '\\' in entry.name or not (entry.isfile() or entry.isdir()):
        raise ValueError('olx_unsupported_archive_entry')
    return name


def _metadata(archive, entry):
    if entry.size > _METADATA_MAX_BYTES:
        raise ValueError('olx_metadata_too_large')
    with archive.extractfile(entry) as source:
        return source.read()


def _policy(archive, files, name):
    if name not in files:
        return {}
    result = json.loads(_metadata(archive, files[name]))
    if not isinstance(result, dict):
        raise ValueError('olx_invalid_policy')
    return result


def _privacy_policies(archive, files, metadata=None):
    roots = [name for name in files if name.name == 'course.xml']
    if len(roots) != 1:
        raise ValueError('olx_course_xml_required')
    root = roots[0].parent
    if any(not name.is_relative_to(root) for name in files):
        raise ValueError('olx_multiple_course_roots')
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    pointer = etree.fromstring(_metadata(archive, files[roots[0]]), parser)
    run = pointer.get('url_name') or pointer.get('slug') or ''
    if (pointer.tag != 'course' or pointer.getroottree().docinfo.doctype
            or not re.fullmatch(r'[A-Za-z0-9_.-]+', run) or run in {'.', '..'}):
        raise ValueError('olx_invalid_course_xml')
    modern = root / 'policies' / run / 'policy.json'
    legacy = root / 'policies' / f'{run}.json'
    course_policy = _policy(archive, files, modern) or _policy(archive, files, legacy)
    course_id = f'course/{run}'
    course_settings = course_policy.get(course_id, {})
    if not isinstance(course_settings, dict):
        raise ValueError('olx_invalid_policy')
    course_policy[course_id] = {**course_settings, **_PRIVATE_COURSE}
    definition = root / 'course' / f'{run}.xml'
    course_xml = pointer
    if definition in files:
        course_xml = etree.fromstring(_metadata(archive, files[definition]), parser)
        if course_xml.tag != 'course' or course_xml.getroottree().docinfo.doctype:
            raise ValueError('olx_invalid_course_xml')
    if metadata is not None:
        title = course_settings.get('display_name') or course_xml.get('display_name') or pointer.get('display_name')
        code = pointer.get('course') or pointer.get('number') or run
        metadata.update(title=' '.join(str(title or code).split())[:240],
                        source_org=str(pointer.get('org') or '')[:120],
                        source_course=str(code)[:120], source_run=str(run)[:120],
                        summary=' '.join(str(course_settings.get('short_description') or course_xml.get('short_description') or '').split())[:1000],
                        code=re.sub(r'[^A-Za-z0-9_-]', '-', str(code)).strip('-_')[:60] or 'Course')
    # Both the pointer and the course definition may declare course settings.
    # Remove conflicting attributes so the normalized policy is authoritative.
    rewrites = {}
    for name, element in ((roots[0], pointer), (definition, course_xml)):
        if name in files and any(field in element.attrib for field in _PRIVATE_COURSE):
            for field in _PRIVATE_COURSE:
                element.attrib.pop(field, None)
            rewrites[name] = etree.tostring(element, encoding='utf-8')

    assets_policy_path = root / 'policies' / 'assets.json'
    assets_policy = _policy(archive, files, assets_policy_path)
    for name in files:
        parts = name.relative_to(root).parts
        if len(parts) < 2 or parts[0] not in {'static', 'static_import'}:
            continue
        # The importer flattens subdirectories before looking up the asset policy.
        asset_key = re.sub(r'[^\w.%-]', '_', '_'.join(parts[1:]))
        existing = assets_policy.get(asset_key, {})
        if not isinstance(existing, dict):
            raise ValueError('olx_invalid_policy')
        assets_policy[asset_key] = {**existing, 'locked': True}
    policies = {modern: course_policy, assets_policy_path: assets_policy}
    if legacy in files:
        legacy_policy = _policy(archive, files, legacy)
        legacy_settings = legacy_policy.get(course_id, {})
        if not isinstance(legacy_settings, dict):
            raise ValueError('olx_invalid_policy')
        legacy_policy[course_id] = {**legacy_settings, **_PRIVATE_COURSE}
        policies[legacy] = legacy_policy
    return policies, rewrites


@contextmanager
def private_olx_archive(upload, metadata=None):
    """Apply privacy settings before the archive reaches shared Studio."""
    with SpooledTemporaryFile(max_size=2 * 1024 * 1024) as raw:
        with gzip.GzipFile(fileobj=upload) as compressed:
            while chunk := compressed.read(1024 * 1024):
                if raw.tell() + len(chunk) > OLX_MAX_UNPACKED:
                    raise ValueError('olx_archive_too_large')
                raw.write(chunk)
        raw.seek(0)
        with tarfile.open(fileobj=raw, mode='r:') as archive:
            files = {}
            names = set()
            for entry in archive:
                name = _entry_name(entry)
                if name in names or len(names) >= 5000:
                    raise ValueError('olx_unsupported_archive_entry')
                names.add(name)
                if entry.isfile():
                    files[name] = entry
            policies, rewrites = _privacy_policies(archive, files, metadata)
            with SpooledTemporaryFile(max_size=2 * 1024 * 1024) as output:
                with tarfile.open(fileobj=output, mode='w:gz') as normalized:
                    for name, entry in files.items():
                        if name not in policies:
                            if name in rewrites:
                                data = rewrites[name]
                                entry.size = len(data)
                                normalized.addfile(entry, io.BytesIO(data))
                            else:
                                with archive.extractfile(entry) as source:
                                    normalized.addfile(entry, source)
                    for name, policy in policies.items():
                        data = json.dumps(policy).encode()
                        entry = tarfile.TarInfo(name.as_posix())
                        entry.size = len(data)
                        normalized.addfile(entry, io.BytesIO(data))
                if output.tell() > OLX_MAX_BYTES:
                    raise ValueError('olx_archive_too_large')
                output.seek(0)
                yield output
