import hashlib
import json
import mimetypes
import re
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.db.models import Prefetch
from django.http import FileResponse, JsonResponse
from django.shortcuts import get_object_or_404, render

from .models import ContentItem, ContentTranslation, TopicPollVote
from .topic_progress import mark_topic_progress
from .topic_public_url import public_data, public_slug


SUPPORTED_LOCALES = {'en', 'de', 'fa'}
MEDIA_NAME_RE = re.compile(r'^[0-9a-f]{32}\.[a-z0-9]{1,10}$')
# Pictures a seeded Topic was published with ship beside the code under the same
# content-hash names uploads use, so the seed needs no write to the media volume
# and an admin replaces one simply by uploading another.
SEED_MEDIA_ROOT = Path(__file__).resolve().parent / 'topic_seed' / 'media'
mimetypes.add_type('image/webp', '.webp')


def _requested_locale(request):
    locale = str(request.GET.get('lang', 'en')).strip().lower()
    return locale if locale in SUPPORTED_LOCALES else None


def _translation_for(item, locale):
    if locale == 'en':
        return None
    prefetched = getattr(item, 'published_translations', None)
    if prefetched is not None:
        return prefetched[0] if prefetched else None
    return item.translations.filter(locale=locale, status=ContentTranslation.Status.PUBLISHED).first()


def _content_json(item, locale='en', include_body=False):
    translation = _translation_for(item, locale)
    effective_locale = translation.locale if translation else 'en'
    data = {
        'id': item.pk,
        'kind': item.kind,
        'slug': item.slug,
        'locale': effective_locale,
        'requested_locale': locale,
        'fallback_to_english': bool(locale != 'en' and translation is None),
        'title': translation.title if translation else item.title,
        'summary': translation.summary if translation else item.summary,
        'published_at': (
            translation.published_at.isoformat()
            if translation and translation.published_at
            else item.published_at.isoformat() if item.published_at else None
        ),
        'updated_at': translation.updated_at.isoformat() if translation else item.updated_at.isoformat(),
    }
    if item.kind == ContentItem.Kind.TOPIC:
        data['topic_data'] = public_data(item)
        data['public_slug'] = public_slug(item)
    if include_body:
        data['body'] = translation.body if translation else item.body
    return data


def _with_locale(queryset, locale):
    if locale == 'en':
        return queryset
    published = ContentTranslation.objects.filter(locale=locale, status=ContentTranslation.Status.PUBLISHED)
    return queryset.prefetch_related(Prefetch('translations', queryset=published, to_attr='published_translations'))


def content_list(request):
    if request.method != 'GET':
        return JsonResponse({'ok': False, 'error': 'method_not_allowed'}, status=405)
    locale = _requested_locale(request)
    if locale is None:
        return JsonResponse({'ok': False, 'error': 'invalid_language'}, status=400)
    queryset = ContentItem.objects.filter(status=ContentItem.Status.PUBLISHED)
    kind = str(request.GET.get('kind', '')).strip()
    if kind:
        valid_kinds = {value for value, _label in ContentItem.Kind.choices}
        if kind not in valid_kinds:
            return JsonResponse({'ok': False, 'error': 'invalid_kind'}, status=400)
        queryset = queryset.filter(kind=kind)
    try:
        limit = int(request.GET.get('limit', '50'))
    except (TypeError, ValueError):
        limit = 50
    limit = max(1, min(limit, 100))
    queryset = _with_locale(queryset, locale)
    items = list(queryset.order_by('-published_at', '-created_at')[:limit])
    return JsonResponse({'ok': True, 'language': locale, 'count': len(items), 'items': [_content_json(item, locale=locale) for item in items]})


def content_detail(request, slug):
    if request.method != 'GET':
        return JsonResponse({'ok': False, 'error': 'method_not_allowed'}, status=405)
    locale = _requested_locale(request)
    if locale is None:
        return JsonResponse({'ok': False, 'error': 'invalid_language'}, status=400)
    item = _with_locale(
        ContentItem.objects.filter(slug=slug, status=ContentItem.Status.PUBLISHED),
        locale,
    ).first()
    if item is None:
        return JsonResponse({'ok': False, 'error': 'not_found'}, status=404)
    payload = _content_json(item, locale=locale, include_body=True)
    if (getattr(settings, 'GRAVIQUEST_STAGING', False) and getattr(settings, 'RELEASE_CENTER_ENABLED', False)
            and item.kind == 'topic' and payload['locale'] == 'en'):
        from .release_center_api import copy_values
        payload['title'] = copy_values(f'topic-{item.pk}', live=True).get('heading', payload['title'])
    return JsonResponse({'ok': True, 'language': locale, 'item': payload})


def _normalized_poll_options(raw):
    raw = raw if isinstance(raw, list) else []
    options, seen = [], set()
    for index, option in enumerate(raw):
        if isinstance(option, dict):
            option_id = str(option.get('id') or f'option-{index + 1}').strip()[:80]
            label = str(option.get('label') or '').strip()[:300]
        else:
            option_id, label = f'option-{index + 1}', str(option).strip()[:300]
        if option_id and label and option_id not in seen:
            seen.add(option_id)
            options.append({'id': option_id, 'label': label})
    return options


def _poll_definitions(topic):
    data = topic.topic_data if isinstance(topic.topic_data, dict) else {}
    viewpoints = data.get('viewpoints') if isinstance(data.get('viewpoints'), dict) else {}
    configured = viewpoints.get('polls')
    if isinstance(configured, list):
        raw_polls = configured
    else:
        legacy_options = viewpoints.get('poll_options') if isinstance(viewpoints.get('poll_options'), list) else []
        raw_polls = [{
            'id': 'main',
            'question': viewpoints.get('poll_question') or '',
            'note': viewpoints.get('poll_note') or '',
            'options': legacy_options,
        }] if legacy_options or viewpoints.get('poll_question') else []

    polls, seen = [], set()
    for index, raw in enumerate(raw_polls):
        if not isinstance(raw, dict):
            continue
        default_id = 'main' if index == 0 and not isinstance(configured, list) else f'poll-{index + 1}'
        poll_id = str(raw.get('id') or default_id).strip()[:80]
        if not poll_id or poll_id in seen:
            continue
        seen.add(poll_id)
        polls.append({
            'id': poll_id,
            'question': str(raw.get('question') or raw.get('poll_question') or '').strip()[:500],
            'note': str(raw.get('note') or raw.get('poll_note') or '').strip()[:1000],
            # A scale's options are ordered steps (Never … Always), drawn as a
            # slider; a choice's are separate positions. Votes are stored the same.
            'kind': 'scale' if raw.get('kind') == 'scale' else 'choice',
            'options': _normalized_poll_options(raw.get('options') if 'options' in raw else raw.get('poll_options')),
        })
    return polls


def _poll_definition(topic, poll_id=''):
    polls = _poll_definitions(topic)
    if not polls:
        return None
    requested = str(poll_id or '').strip()[:80]
    if requested:
        return next((poll for poll in polls if poll['id'] == requested), None)
    return polls[0]


def _voter_key(request):
    if not request.session.session_key:
        request.session.create()
    raw = f'{settings.SECRET_KEY}:{request.session.session_key}'.encode('utf-8')
    return hashlib.sha256(raw).hexdigest()


# Before a guest signs in Django rotates their session ID. Retain the guest's
# pseudonymous vote key in session data so that the choice can follow the person
# without creating a second counted vote. This is kept separate from _voter_key,
# which is also used by legacy essay reactions.
ANONYMOUS_POLL_KEY = 'gravitas_poll_guest_voter_key'


def _poll_voter_key(request):
    session_key = _voter_key(request)
    if not request.user.is_authenticated:
        if request.session.get(ANONYMOUS_POLL_KEY) != session_key:
            request.session[ANONYMOUS_POLL_KEY] = session_key
        return session_key

    raw = f'{settings.SECRET_KEY}:viewpoints:member:{request.user.pk}'.encode('utf-8')
    member_key = hashlib.sha256(raw).hexdigest()
    legacy_key = request.session.pop(ANONYMOUS_POLL_KEY, '')
    # Upgrade old votes from this session, including votes cast before login
    # and ones made by logged-in users before account-scoped voting existed.
    # get_or_create is protected by the existing topic+poll+voter constraint:
    # simultaneous sign-ins cannot accidentally count the same user twice.
    candidate_keys = {session_key, legacy_key} - {'', member_key}
    if candidate_keys:
        with transaction.atomic():
            for prior in TopicPollVote.objects.filter(voter_key__in=candidate_keys).order_by('pk'):
                TopicPollVote.objects.get_or_create(
                    topic_id=prior.topic_id,
                    poll_id=prior.poll_id,
                    voter_key=member_key,
                    defaults={'option_id': prior.option_id},
                )
                prior.delete()
    return member_key


SEEN_KEY = 'gravitas_polls_seen'


def _seen_mark(topic, poll_id):
    return f'{topic.pk}:{poll_id}'


def _has_seen(request, topic, poll_id):
    return _seen_mark(topic, poll_id) in (request.session.get(SEEN_KEY) or [])


def _mark_seen(request, topic, poll_id):
    """The reader chose to see a question's results before answering it. On
    a page that seals results (the Topic's Viewpoints) that closes the vote
    for this session: answers given after seeing everyone else's are not the
    independent answers the counts claim to be. A reader who had already
    answered loses nothing, since they saw the results by answering."""
    seen = list(request.session.get(SEEN_KEY) or [])
    mark = _seen_mark(topic, poll_id)
    if mark not in seen:
        seen.append(mark)
        request.session[SEEN_KEY] = seen[-200:]


def _poll_json(request, topic, poll_id='', sealed=False):
    """A poll and its counts. With `sealed`, the per-answer counts are
    withheld until the reader has answered or has asked to see them, so the
    page cannot show them early by accident; the total is always given."""
    poll = _poll_definition(topic, poll_id)
    if poll is None:
        return None
    # A guest vote may be adopted into an existing member vote during this
    # request. Resolve identity before tallying, or the first response after
    # login can show a count that includes the now-removed duplicate.
    voter = _poll_voter_key(request)
    options = poll['options']
    valid = {item['id'] for item in options}
    counts = {item['id']: 0 for item in options}
    for option_id in topic.poll_votes.filter(poll_id=poll['id']).values_list('option_id', flat=True):
        if option_id in valid:
            counts[option_id] += 1
    selected = topic.poll_votes.filter(
        voter_key=voter,
        poll_id=poll['id'],
    ).values_list('option_id', flat=True).first()
    selected = selected if selected in valid else None
    seen = _has_seen(request, topic, poll['id'])
    open_counts = not sealed or bool(selected) or seen
    return {
        'id': poll['id'],
        'question': poll['question'],
        'note': poll['note'],
        'kind': poll['kind'],
        'options': [{'id': item['id'], 'label': item['label'], 'votes': counts[item['id']] if open_counts else None} for item in options],
        'total_votes': sum(counts.values()),
        'selected': selected,
        'seen_first': bool(seen and not selected),
        'sealed': not open_counts,
    }


def topic_poll(request, slug):
    topic = get_object_or_404(ContentItem, slug=slug, kind=ContentItem.Kind.TOPIC, status=ContentItem.Status.PUBLISHED)
    if request.method == 'GET':
        poll_id = request.GET.get('poll_id', '')
        definition = _poll_definition(topic, poll_id)
        if definition is not None and request.GET.get('reveal') == '1':
            _voter_key(request)
            _mark_seen(request, topic, definition['id'])
        poll = _poll_json(request, topic, poll_id, sealed=request.GET.get('sealed') == '1')
        if poll is None:
            return JsonResponse({'ok': False, 'error': 'poll_not_found'}, status=404)
        return JsonResponse({'ok': True, 'poll': poll})
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'method_not_allowed'}, status=405)
    try:
        payload = json.loads(request.body.decode('utf-8') or '{}')
    except (TypeError, ValueError, UnicodeDecodeError):
        return JsonResponse({'ok': False, 'error': 'invalid_json'}, status=400)
    poll = _poll_definition(topic, payload.get('poll_id', ''))
    if poll is None:
        return JsonResponse({'ok': False, 'error': 'poll_not_found'}, status=404)
    option_id = str(payload.get('option_id') or '').strip()
    if option_id not in {item['id'] for item in poll['options']}:
        return JsonResponse({'ok': False, 'error': 'invalid_option'}, status=400)
    voter = _poll_voter_key(request)
    if _has_seen(request, topic, poll['id']) and not topic.poll_votes.filter(voter_key=voter, poll_id=poll['id']).exists():
        return JsonResponse({'ok': False, 'error': 'results_seen_first',
                             'poll': _poll_json(request, topic, poll['id'])}, status=409)
    TopicPollVote.objects.update_or_create(
        topic=topic,
        voter_key=_poll_voter_key(request),
        poll_id=poll['id'],
        defaults={'option_id': option_id},
    )
    if request.user.is_authenticated:
        mark_topic_progress(request.user, topic, 'vote')
    return JsonResponse({'ok': True, 'poll': _poll_json(request, topic, poll['id'])})


def community_polls(request):
    if request.method != 'GET':
        return JsonResponse({'ok': False, 'error': 'method_not_allowed'}, status=405)
    topics = ContentItem.objects.filter(
        kind=ContentItem.Kind.TOPIC,
        status=ContentItem.Status.PUBLISHED,
    ).order_by('-published_at', '-created_at')
    result = []
    for topic in topics[:100]:
        for definition in _poll_definitions(topic):
            poll = _poll_json(request, topic, definition['id'])
            if not poll or not poll.get('options'):
                continue
            result.append({
                'topic_id': topic.pk,
                'poll_id': poll['id'],
                'slug': topic.slug,
                'title': topic.title,
                'summary': topic.summary,
                'url': f'/topic.html?slug={topic.slug}#views',
                'question': poll.get('question') or 'Where do you land?',
                'explanation': poll.get('note') or topic.summary or '',
                'options': poll.get('options', []),
                'total_votes': poll.get('total_votes', 0),
                'selected': poll.get('selected'),
            })
    return JsonResponse({'ok': True, 'polls': result})


def topic_media(request, name):
    if request.method != 'GET':
        return JsonResponse({'ok': False, 'error': 'method_not_allowed'}, status=405)
    if not MEDIA_NAME_RE.fullmatch(name or ''):
        return JsonResponse({'ok': False, 'error': 'not_found'}, status=404)
    target = Path(settings.TOPIC_MEDIA_ROOT) / name
    if not target.is_file():
        target = SEED_MEDIA_ROOT / name
    if not target.is_file():
        return JsonResponse({'ok': False, 'error': 'not_found'}, status=404)
    content_type = mimetypes.guess_type(str(target))[0] or 'application/octet-stream'
    response = FileResponse(target.open('rb'), content_type=content_type)
    response['Cache-Control'] = 'public, max-age=31536000, immutable'
    return response


def content_page(request, slug):
    item = get_object_or_404(ContentItem, slug=slug, status=ContentItem.Status.PUBLISHED)
    response = render(request, 'core/content_page.html', {'item': item})
    if item.kind != ContentItem.Kind.TOPIC:
        return response
    from .social_metadata import essay_number, resolve, render_head
    response.content = render_head(response.content.decode(response.charset), resolve(item, essay_number(request)))
    response['Cache-Control'] = 'no-store'
    return response
