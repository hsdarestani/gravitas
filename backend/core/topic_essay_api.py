"""Explicit publication of a reviewed Nextcloud Markdown revision."""
from difflib import SequenceMatcher
from pathlib import PurePosixPath
from urllib.parse import urlencode
from xml.etree import ElementTree

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import transaction
from django.http import HttpResponse, HttpResponseRedirect, JsonResponse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods
from lxml import html as lxml_html

from . import cloud, nextcloud_bridge
from .canonical_api import _project, body, clean_path
from .content_api import _voter_key
from .canonical_models import CanonicalFile
from .canonical_projects import acl_object, decode, object_for
from .models import ResearchProject, TopicEssayPublication, TopicEssayReaction
from .platform_access import can_edit, can_manage, can_view, downloads_allowed
from .topic_essay_sources import (
    ESSAYS, SLOTS, SOURCE_FILES, SOURCE_PATHS, is_topic_essay_source, shared_nextcloud_reader, slot_label,
)
from .topic_essay_render import render_essay
from .topic_essay_versions import record_publication

TOPIC_01_PAGE = '/topic-answer-that-looked-right'
MAX_SOURCE_BYTES = 1024 * 1024
MAX_CHANGE_NOTE = 1000


def published_essays():
    return {item.depth: item for item in TopicEssayPublication.objects.filter(depth__in=SLOTS)}


def public_essay_label(item, fallback):
    if item.source_path == SOURCE_PATHS.get(item.depth):
        return SOURCE_FILES[item.depth][1]
    return fallback


def _public_essay(item):
    title, body_html = render_essay(item.markdown, f'essay-{item.depth}')
    label = public_essay_label(item, '')
    if label and not title:
        title = SOURCE_FILES[item.depth][2]
    essay, level = SLOTS.get(item.depth, (0, ''))
    # The slot, not the label, says which essay and level this is: a slot can
    # be bound to a file outside the selected set, which carries no label.
    return {'title': title, 'label': label, 'html': body_html, 'essay': essay, 'level': level,
            'published_at': item.published_at.isoformat() if getattr(item, 'published_at', None) else ''}


def public_essay_context(item):
    essay = _public_essay(item)
    fragment = lxml_html.fragment_fromstring(essay['html'], create_parent=True)
    return f'{essay["title"]}\n{fragment.text_content()}'


@never_cache
@require_GET
def public_topic_essays(request):
    return JsonResponse({'ok': True, 'essays': {
        depth: _public_essay(item) for depth, item in published_essays().items()
    }})


@never_cache
@require_GET
def essay_editor(request, depth):
    """Keep editor capabilities out of the public, shared essay response."""
    try:
        project = _project(request, settings.TOPIC_01_RESEARCH_PROJECT_ID, edit=True)
        if depth not in SLOTS or not downloads_allowed(project):
            raise PermissionError
        item = TopicEssayPublication.objects.filter(project=project, depth=depth).first()
        if not item or item.source_path != SOURCE_PATHS[depth]:
            raise PermissionError
        canonical = CanonicalFile.objects.filter(project=project, path=item.source_path).first()
        if canonical:
            obj = object_for(canonical) if not canonical.deleted else None
            if not obj or not can_edit(request.user, acl_object(obj)) or not downloads_allowed(obj):
                raise PermissionError
        if request.GET.get('open') == 'source':
            if shared_nextcloud_reader():
                # Production independently authenticates the editor and resolves its own binding.
                return HttpResponseRedirect('https://graviquest.com/api/topics/answer-that-looked-right/'
                                            f'essays/{depth}/editor/?open=source')
            query = urlencode({'file': item.source_path})
            return HttpResponseRedirect(f'/workspace/research/projects/{project.pk}/structure?{query}')
        return JsonResponse({'ok': True, 'versions_url':
                             f'/api/platform/projects/{project.pk}/topic-essays/{depth}/versions/'})
    except PermissionError:
        return JsonResponse({'ok': False, 'error': 'essay_editor_required'}, status=403)


def read_essay_markdown(response):
    raw = bytearray()
    for chunk in response.iter_content(chunk_size=65536):
        raw.extend(chunk)
        if len(raw) > MAX_SOURCE_BYTES:
            raise ValueError('essay_file_too_large')
    return raw.decode('utf-8-sig')


def _source_markdown(project, user, path, expected_etag):
    canonical = CanonicalFile.objects.filter(project=project, path=path).first()
    obj = object_for(canonical) if canonical and not canonical.deleted else None
    if canonical and (not obj or getattr(obj, 'kind', '') != 'note'
                      or not can_edit(user, acl_object(obj)) or not downloads_allowed(obj)):
        raise PermissionError('essay_file_access_required')
    if not downloads_allowed(project):
        raise PermissionError('downloads_restricted')

    # Read using the editor's DAV identity, including for canonical notes.
    # Publication must never elevate private file access to service privileges.
    identity = nextcloud_bridge.ensure_user(user)
    full_path = f'{cloud.project_mountpoint(project)}/{path}'
    with cloud._request('GET', cloud._dav_url(identity, full_path), auth=cloud._auth(identity),
                        expected={200, 403, 404, 412}, headers={'If-Match': expected_etag},
                        stream=True) as response:
        if response.status_code == 403:
            raise PermissionError('essay_file_access_required')
        if response.status_code != 200 or response.headers.get('ETag') != expected_etag:
            return None
        markdown = read_essay_markdown(response)
    if obj:
        markdown = decode(obj, markdown)['body']
    if not markdown.strip() or '\x00' in markdown:
        raise ValueError('essay_markdown_required')
    return markdown


def _state(project, user, path):
    items = published_essays()
    return {
        'ok': True,
        'can_bind': not shared_nextcloud_reader() and can_manage(user, project),
        'slots': {
            depth: {
                'label': slot_label(depth),
                'linked': bool(depth in items and (items[depth].project_id, items[depth].source_path) == (project.pk, path)),
                'occupied': depth in items,
                'version': items[depth].published_at.isoformat() if depth in items else '',
            }
            for depth, _label in TopicEssayPublication.Depth.choices
            if not is_topic_essay_source(project, path) or SOURCE_PATHS[depth] == path
        },
    }


def _lock_editor_project(project_id, user):
    project = ResearchProject.objects.select_for_update().filter(pk=project_id, archived=False).first()
    if not project or not can_edit(user, project):
        raise PermissionError('project_access_required')
    return project


def _has_binding(publication, project, path):
    return bool(publication and (publication.project_id, publication.source_path) == (project.pk, path))


def _source_used_elsewhere(project, depth, path):
    return TopicEssayPublication.objects.filter(project=project, source_path=path).exclude(depth=depth).exists()


def _publication_token(publication):
    return publication.published_at.isoformat() if publication else ''


def _essay_conflict(error):
    return JsonResponse({'ok': False, 'error': error}, status=409)


def _change_note(data):
    note = data.get('change_note', '')
    if not isinstance(note, str) or len(note) > MAX_CHANGE_NOTE or '\x00' in note:
        raise ValueError('invalid_essay_change_note')
    return note.strip()


@never_cache
@require_http_methods(['GET', 'POST'])
def project_topic_essays(request, project_id):
    if project_id != settings.TOPIC_01_RESEARCH_PROJECT_ID:
        return JsonResponse({'ok': False, 'error': 'topic_essay_project_not_found'}, status=404)
    try:
        project = _project(request, project_id, edit=True)
        if request.method == 'GET':
            return JsonResponse(_state(project, request.user, clean_path(request.GET.get('path'))))
        if shared_nextcloud_reader():
            raise PermissionError('shared_essay_source_read_only')
        data = body(request)
        depth = data.get('depth')
        path = clean_path(data.get('path'))
        etag = data.get('etag')
        version = data.get('version')
        change_note = _change_note(data)
        if (depth not in TopicEssayPublication.Depth.values
                or (is_topic_essay_source(project, path) and path != SOURCE_PATHS[depth])
                or len(path) > 800 or path == 'project.md' or '//' in path
                or PurePosixPath(path).suffix.lower() != '.md'
                or not isinstance(etag, str) or not 0 < len(etag) <= 255
                or any(ord(char) < 32 for char in etag)
                or not isinstance(version, str) or len(version) > 40):
            raise ValueError('invalid_essay_publication')

        binding = TopicEssayPublication.objects.filter(depth=depth).first()
        if not _has_binding(binding, project, path) and not can_manage(request.user, project):
            raise PermissionError('essay_binding_requires_project_manager')
        markdown = _source_markdown(project, request.user, path, etag)
        if markdown is None:
            return JsonResponse({'ok': False, 'error': 'essay_source_changed'}, status=409)

        with transaction.atomic():
            project = _lock_editor_project(project.pk, request.user)
            binding = TopicEssayPublication.objects.filter(depth=depth).first()
            same_source = _has_binding(binding, project, path)
            same_markdown = binding and binding.project_id == project.pk and binding.markdown == markdown
            if not (same_source and same_markdown) and _publication_token(binding) != version:
                return _essay_conflict('essay_publication_changed')
            if _source_used_elsewhere(project, depth, path):
                return _essay_conflict('essay_file_already_linked')
            if not same_source and not can_manage(request.user, project):
                raise PermissionError('essay_binding_requires_project_manager')
            if not same_markdown:
                record_publication(binding, depth=depth, project=project, path=path, etag=etag,
                                   markdown=markdown, publisher=request.user, change_note=change_note)
            elif not same_source:
                # A manager can rebind an identical file. Keep the history of
                # the Markdown intact while invalidating other open previews.
                binding.source_path = path
                binding.source_etag = etag
                binding.published_at = timezone.now()
                binding.published_by = request.user
                binding.save(update_fields=['source_path', 'source_etag', 'published_at', 'published_by'])
            elif binding.source_etag != etag:
                binding.source_etag = etag
                binding.save(update_fields=['source_etag'])
        return JsonResponse({**_state(project, request.user, path), 'created_version': not same_markdown})
    except PermissionError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=403)
    except (ValueError, ValidationError) as exc:
        error = str(exc) if str(exc) in {'essay_file_too_large', 'essay_markdown_required', 'invalid_essay_change_note'} else 'invalid_essay_publication'
        return JsonResponse({'ok': False, 'error': error}, status=400)
    except (cloud.CloudError, ImproperlyConfigured):
        return JsonResponse({'ok': False, 'error': 'essay_source_unavailable'}, status=503)


def _version_metadata(version, publication, manager, current_number):
    return {
        'number': version.number,
        'published_at': version.published_at.isoformat(),
        'publisher': version.publisher_name,
        'source_path': version.source_path,
        'change_note': version.change_note,
        'restored_from': version.restored_from,
        'can_restore': version.number != current_number and (
            manager or version.source_path == publication.source_path
        ),
    }


def _comparison(before, after):
    old_lines = before.markdown.splitlines(keepends=True)
    new_lines = after.markdown.splitlines(keepends=True)
    matcher = SequenceMatcher(None, old_lines, new_lines)
    return [
        {'changes': [
            {'type': kind, 'old_line': old_start + 1, 'new_line': new_start + 1,
             'old': ''.join(old_lines[old_start:old_end]),
             'new': ''.join(new_lines[new_start:new_end]) if kind != 'equal' else ''}
            for kind, old_start, old_end, new_start, new_end in group
        ]}
        for group in matcher.get_grouped_opcodes()
    ]


def _open_version_source(project, user, path):
    path = clean_path(path)
    canonical = CanonicalFile.objects.filter(project=project, path=path).first()
    if canonical:
        obj = object_for(canonical) if not canonical.deleted else None
        if not obj or not can_view(user, acl_object(obj)) or not downloads_allowed(obj):
            raise PermissionError('essay_file_access_required')

    try:
        identity = nextcloud_bridge.ensure_user(user)
        full_path = f'{cloud.project_mountpoint(project)}/{path}'
        with cloud._request(
            'PROPFIND', cloud._dav_url(identity, full_path), auth=cloud._auth(identity),
            expected={207, 403, 404}, headers={'Depth': '0', 'Content-Type': 'application/xml'},
            data=b'<d:propfind xmlns:d="DAV:" xmlns:oc="http://owncloud.org/ns">'
                 b'<d:prop><d:resourcetype/><oc:fileid/></d:prop></d:propfind>',
        ) as response:
            if response.status_code == 403:
                raise PermissionError('essay_file_access_required')
            if response.status_code == 207:
                root = ElementTree.fromstring(response.content)
                file_id = root.findtext('.//{http://owncloud.org/ns}fileid', '').strip()
                if file_id.isascii() and file_id.isdecimal() and root.find('.//{DAV:}collection') is None:
                    query = urlencode({'next': f'/index.php/f/{file_id}'})
                    return HttpResponseRedirect(f'/api/platform/nextcloud/sso/?{query}')
    except (cloud.CloudError, ImproperlyConfigured, ElementTree.ParseError):
        return HttpResponse('Nextcloud is temporarily unavailable. Try opening the source again.',
                            content_type='text/plain', status=503)
    return HttpResponse('This version’s source file was not found in Nextcloud.',
                        content_type='text/plain', status=404)


@never_cache
@require_http_methods(['GET', 'POST'])
def project_topic_essay_versions(request, project_id, depth):
    if project_id != settings.TOPIC_01_RESEARCH_PROJECT_ID or depth not in SLOTS:
        return JsonResponse({'ok': False, 'error': 'topic_essay_version_not_found'}, status=404)
    try:
        project = _project(request, project_id, edit=True)
        if not downloads_allowed(project):
            raise PermissionError('downloads_restricted')
        if request.method == 'POST':
            data = body(request)
            number = data.get('number')
            token = data.get('version')
            if (data.get('confirm') is not True or type(number) is not int or not 0 < number <= 2147483647
                    or not isinstance(token, str) or not token or len(token) > 40):
                raise ValueError('invalid_essay_restore')
            change_note = _change_note(data)
            with transaction.atomic():
                project = _lock_editor_project(project_id, request.user)
                if not downloads_allowed(project):
                    raise PermissionError('downloads_restricted')
                publication = TopicEssayPublication.objects.filter(project=project, depth=depth).first()
                if not publication or _publication_token(publication) != token:
                    return _essay_conflict('essay_publication_changed')
                versions = publication.versions.filter(project=project)
                source = versions.filter(number=number).first()
                if not source:
                    return JsonResponse({'ok': False, 'error': 'topic_essay_version_not_found'}, status=404)
                if number == versions.values_list('number', flat=True).first():
                    return _essay_conflict('essay_version_is_current')
                if source.source_path != publication.source_path and not can_manage(request.user, project):
                    raise PermissionError('essay_binding_requires_project_manager')
                if _source_used_elsewhere(project, depth, source.source_path):
                    return _essay_conflict('essay_file_already_linked')
                from .topic_essay_covers import restore_cover
                try:
                    restore_cover(request, project, source)
                except ValueError as exc:
                    if str(exc) != 'essay_cover_unavailable':
                        raise
                    transaction.set_rollback(True)
                    return _essay_conflict('essay_cover_unavailable')
                restored = record_publication(
                    publication, depth=depth, project=project, path=source.source_path,
                    etag=source.source_etag, markdown=source.markdown, publisher=request.user,
                    change_note=change_note, restored_from=number,
                )
            return JsonResponse({'ok': True, 'number': restored.number})

        number, before, after = (request.GET.get(key) for key in ('number', 'from', 'to'))
        open_source = request.GET.get('open') == 'source'
        if open_source and number is None:
            raise ValueError('invalid_essay_version')
        publication = TopicEssayPublication.objects.filter(project=project, depth=depth).first()
        if not publication:
            if any(value is not None for value in (number, before, after)):
                return JsonResponse({'ok': False, 'error': 'topic_essay_version_not_found'}, status=404)
            return JsonResponse({'ok': True, 'versions': [], 'version': '', 'current': None})
        versions = publication.versions.filter(project=project)
        if before is not None or after is not None:
            if number is not None:
                raise ValueError('invalid_essay_version')
            before, after = int(before or ''), int(after or '')
            pair = {row.number: row for row in versions.filter(number__in=[before, after])}
            if before not in pair or after not in pair:
                return JsonResponse({'ok': False, 'error': 'topic_essay_version_not_found'}, status=404)
            return JsonResponse({'ok': True, 'groups': _comparison(pair[before], pair[after])})
        if number is not None:
            selected = versions.filter(number=int(number))
            item = selected.only('source_path').first() if open_source else selected.first()
            if not item:
                return JsonResponse({'ok': False, 'error': 'topic_essay_version_not_found'}, status=404)
            if open_source:
                return _open_version_source(project, request.user, item.source_path)
            return JsonResponse({'ok': True, 'number': item.number, 'markdown': item.markdown})

        items = list(versions.defer('markdown', 'source_etag'))
        current = items[0].number if items else None
        manager = can_manage(request.user, project)
        return JsonResponse({
            'ok': True, 'version': _publication_token(publication), 'current': current,
            'versions': [_version_metadata(item, publication, manager, current) for item in items],
        })
    except PermissionError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=403)
    except ValueError as exc:
        error = str(exc) if str(exc) in {'invalid_essay_restore', 'invalid_essay_change_note'} else 'invalid_essay_version'
        return JsonResponse({'ok': False, 'error': error}, status=400)


def _reaction_json(request, essay):
    counts = {value: 0 for value in TopicEssayReaction.Value.values}
    for value in TopicEssayReaction.objects.filter(essay=essay).values_list('value', flat=True):
        if value in counts:
            counts[value] += 1
    selected = TopicEssayReaction.objects.filter(
        essay=essay, voter_key=_voter_key(request),
    ).values_list('value', flat=True).first()
    return {'essay': essay, 'useful': counts['useful'], 'not_useful': counts['not_useful'], 'selected': selected or ''}


@never_cache
@require_http_methods(['GET', 'POST'])
def topic_essay_reaction(request, essay):
    """"Was this essay useful to you?", answered once per reader and changeable.

    POST {"value": "useful" | "not_useful" | ""}; an empty value withdraws the
    answer. Only an essay that is published at some level can be answered.
    """
    published = {SLOTS[depth][0] for depth in published_essays() if depth in SLOTS}
    if essay not in ESSAYS or essay not in published:
        return JsonResponse({'ok': False, 'error': 'essay_not_found'}, status=404)
    if request.method == 'POST':
        try:
            value = body(request).get('value') or ''
        except ValueError:
            return JsonResponse({'ok': False, 'error': 'invalid_json'}, status=400)
        if value and value not in TopicEssayReaction.Value.values:
            return JsonResponse({'ok': False, 'error': 'invalid_value'}, status=400)
        key = _voter_key(request)
        if value:
            TopicEssayReaction.objects.update_or_create(essay=essay, voter_key=key, defaults={'value': value})
        else:
            TopicEssayReaction.objects.filter(essay=essay, voter_key=key).delete()
    return JsonResponse({'ok': True, 'reaction': _reaction_json(request, essay)})
