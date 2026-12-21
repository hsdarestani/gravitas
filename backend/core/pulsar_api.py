import hashlib
import json
import logging
import re
import time
from uuid import uuid4

from django.core.cache import cache
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from . import topic_01
from .models import TopicEssayPublication
from .pulsar_legacy_public_api import public_pulsar_ask as legacy_public_pulsar_ask
from .topic_essay_api import TOPIC_01_PAGE
from .topic_public_url import published_dedicated_topic, rewrite_topic_href, topic_public_path
from .topic_essay_sources import SLOTS
from .pulsar import PulsarError, configured, run_text
from .pulsar_runtime.errors import PulsarProviderError
from .pulsar_runtime.observation import current, feedback_enabled, observe_view, safe_code
from .pulsar_public_guide import PUBLIC_SYSTEM, destinations, present_answer, recent_history, progression_answer, public_thread_context
from .pulsar_public_knowledge import published_labs, records, retrieve, topic_href, topic_inventory
from .pulsar_public_pages import public_pages
from .pulsar_public_routing import answer_tokens, model_operation, public_intent
from .pulsar_public_context import (
    clean_text,
    public_page,
    public_topic_catalog,
    short_public_answer,
)

logger = logging.getLogger(__name__)


def _unavailable(error, started):
    # Follow the provider cause through the shared gateway without exposing
    # exception text, user content, URLs, credentials or private thread IDs.
    seen = set()
    cause = error
    while cause is not None and id(cause) not in seen:
        seen.add(id(cause))
        if isinstance(cause, PulsarProviderError):
            break
        cause = cause.__cause__
    info = cause.diagnostics() if isinstance(cause, PulsarProviderError) else {
        'code': 'pulsar_unavailable', 'provider': 'unavailable',
        'http_status': None, 'provider_codes': [], 'retry_after': None,
    }
    trace = current.get()
    request_id = trace.row['request_id'] if trace else uuid4().hex
    logger.warning('pulsar_public_failure %s', json.dumps({
        **info, 'request_id': request_id, 'elapsed_ms': int((time.monotonic() - started) * 1000),
    }))
    code = info['code']
    reply = {
        'cloudflare_ai_quota_exhausted': 'Pulsar has reached its AI provider’s free usage limit. Live explanations are temporarily unavailable; please try later.',
        'cloudflare_ai_rate_limited': 'Pulsar’s AI provider is temporarily limiting requests. Please wait before trying again.',
        'cloudflare_ai_authentication_failed': 'Pulsar’s AI connection needs attention from the site team. Please try again later.',
        'cloudflare_ai_timeout': 'Pulsar’s AI provider took too long to respond. Please try again later.',
        'pulsar_production_budget_exhausted': 'Pulsar has reached its usage limit. Try again later.',
        'gemini_rate_limited': 'Pulsar’s AI provider is limiting requests. Try again later.',
    }.get(code, 'Pulsar could not answer just now. Please try your question again in a moment.')
    response = JsonResponse({'ok': False, 'reply': reply, 'links': [], 'provider': 'fallback',
        'retryable': code != 'cloudflare_ai_authentication_failed', 'error': code,
        'provider_codes': info['provider_codes'], 'request_id': request_id,
        'version': 'public-guide-v2'}, status=429 if info['http_status'] == 429 or code in (
            'cloudflare_ai_quota_exhausted', 'cloudflare_ai_rate_limited') else 503)
    if info.get('retry_after') is not None:
        response['Retry-After'] = str(info['retry_after'])
    return response


def _excerpts(text, question, *, limit):
    """Bound long pages without losing a relevant section near the end."""
    if len(text) <= limit:
        return text
    terms = set(re.findall(r'\w{4,}', question.casefold()))
    parts = [text[i:i + 900] for i in range(0, len(text), 900)]
    ranked = sorted(range(1, len(parts)), key=lambda i: -len(terms.intersection(re.findall(r'\w{4,}', parts[i].casefold()))))
    selected = sorted([0, *ranked[:max(0, limit // 920 - 1)]])
    return '\n…\n'.join(parts[i] for i in selected)[:limit]


def _synced_page_context(snapshot, message, anchor):
    if not snapshot:
        return ''
    sections = snapshot.get('sections', [])
    page_summary = bool(re.search(r'\b(summarize|summary of) (this |the )?page\b', message, re.I))
    if anchor and not page_summary:
        # A neighbouring section or Related card is not the current argument.
        # Keep the overview and actual section; add evidence only if requested.
        relevant_ids = {'', anchor}
        if re.search(r'\b(evidence|sources?|citations?)\b', message, re.I):
            relevant_ids.add('sources')
        scoped = [part for part in sections if part['id'] in relevant_ids]
        if any(part['id'] == anchor for part in scoped):
            sections = scoped
    terms = set(re.findall(r'\w{4,}', message.casefold()))

    def rank(section):
        title = section['title'] + ' ' + section['id']
        return (
            bool(anchor and section['id'] == anchor),
            len(terms.intersection(re.findall(r'\w{4,}', title.casefold()))),
            len(terms.intersection(re.findall(r'\w{4,}', section['text'].casefold()))),
        )

    selected = sorted(sections, key=rank, reverse=True)[:4]
    return '\n'.join(
        f'[{part["title"] or part["id"] or "Page"}] ' + _excerpts(part['text'], message, limit=1800 if part['id'] == anchor else 850)
        for part in selected
    )[:4200]


@csrf_exempt
@require_POST
def public_pulsar_ask(request):
    if feedback_enabled(request.user):
        response = public_pulsar_v11(request)
        if response.status_code == 200:
            dedicated = published_dedicated_topic()
            if dedicated:
                payload = json.loads(response.content)
                for link in payload.get('links', []):
                    link['href'] = rewrite_topic_href(link['href'], dedicated)
                response.content = json.dumps(payload, ensure_ascii=False).encode()
        return response
    return legacy_public_pulsar_ask(request)


@observe_view('public', feedback=True)
def public_pulsar_v11(request):
    started = time.monotonic()
    if len(request.body) > 24000:
        return JsonResponse({'ok': False, 'error': 'request_too_large'}, status=413)
    try:
        data = json.loads(request.body or '{}')
    except (json.JSONDecodeError, UnicodeDecodeError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    message = clean_text(data.get('message'), 4000)
    if not message:
        return JsonResponse({'ok': False, 'error': 'message_required'}, status=400)

    thread_id = clean_text(data.get('thread_id'), 160)
    request._public_feedback = {'thread_id': thread_id, 'strategy': 'verified-navigation'}
    trace = current.get()
    if trace:
        trace.private('question', data.get('message'))
        trace.step('input', started=started, question_chars=len(message),
                   section=safe_code(data.get('section'), None), language=safe_code(data.get('locale'), None))
    key = public_page(data.get('page')) if data.get('page') else ''
    dedicated = published_dedicated_topic()
    def stable_topic_href(href):
        if not dedicated or not isinstance(href, str):
            return href
        canonical = topic_public_path(dedicated)
        target = rewrite_topic_href(href, dedicated).removeprefix('https://graviquest.com')
        if target == canonical or target.startswith((canonical + '#', canonical + '?')):
            return TOPIC_01_PAGE + target[len(canonical):]
        return href

    key = stable_topic_href(key)
    if trace and key in ('/education', '/education-de'):
        trace.row['surface'] = 'education'
    pages = public_pages()
    topics = topic_inventory()
    labs = published_labs()
    from .pulsar_runtime.demonstrations import public_observation
    simulation = public_observation(data, key)
    snapshot = pages.get(key, {})
    slug = ''
    if key == '/topic':
        slug = clean_text(data.get('topic_slug'), 140)
        dynamic = topic_01.snapshot(slug) if re.fullmatch(r'[a-z0-9-]+', slug) else None
        if dynamic:
            snapshot = {'sections': dynamic['sections'], 'observation': {'heading': dynamic['title']}}
    observation = snapshot.get('observation', {})
    authoritative_links = {topic_href(slug): title for slug, title in topics.items()}
    static_catalog = public_topic_catalog(pages.get('/topics', {}).get('topic_catalog'))
    catalog = ([{'title': title, 'status': 'open', 'href': href}
                for href, title in authoritative_links.items()]
               + [row for row in static_catalog if row['status'] == 'planned'])
    history = recent_history(data.get('history'))
    for turn in history:
        for link in turn.get('links', []):
            link['href'] = stable_topic_href(link.get('href'))
    if not simulation and not snapshot and re.search(r'\b(summari[sz]e (?:this|the)(?: page)?|what (?:is|s) this page about)\b', message, re.I):
        if trace:
            trace.row['error_code'] = 'public_context_missing'
            trace.step('assembly', status='missing_knowledge', page=key)
        return JsonResponse({'ok': True,
            'reply': 'I do not have verified content for this page, so I cannot summarize it. You can ask about a specific concept or choose a published Topic.',
            'links': [], 'provider': 'public_context_missing', 'version': 'public-guide-v2'})
    allowed = destinations(pages, catalog, key)
    lab_links = {f'/lab?lab={lab.slug}': lab.title for lab in labs}
    allowed.update(authoritative_links)
    allowed.update(lab_links)
    if lab_links:
        allowed['/lab'] = 'Browse Labs'
    anchor = clean_text(data.get('section'), 90)
    intent_started = time.monotonic() if trace else None
    route = public_intent(message, anchor, history)
    if trace:
        trace.step('intent', started=intent_started, intent=route, page=key, section=safe_code(anchor, ''))
    q = message.casefold().strip(' .?!')
    lab_availability = re.fullmatch(
        r'(?:where (?:is|are|can i (?:find|open)) (?:the )?labs?|'
        r'can i (?:use|open|access) (?:the )?lab(?: now)?|(?:what|which) labs are available)', q,
    )
    if simulation:
        lab_links['/lab'] = 'Inclined plane'
    if lab_availability:
        links = [{'href': href, 'label': title} for href, title in list(lab_links.items())[:2]]
        if links and q.startswith('where'):
            links = [{'href': '/lab', 'label': 'Browse Labs'}, *links[:1]]
        return JsonResponse({'ok': True, 'reply': (
            'Published Labs include ' + ', '.join(lab_links.values()) + '.'
            if lab_links else 'Interactive Labs are not available in this environment right now.'
        ), 'links': links, 'provider': 'public_navigation', 'version': 'public-guide-v2'})
    essay_navigation = re.fullmatch(
        r'(?:where (?:is|can i (?:find|read))|(?:open|show me)) (?:the )?'
        r'(curious|undergrad(?:uate)?|researcher) (?:level )?essay(?: ([12]))?', q,
    )
    if essay_navigation and TOPIC_01_PAGE in allowed:
        level = essay_navigation[1].removesuffix('uate')
        number = essay_navigation[2]
        slots = {key for key, (essay, depth) in SLOTS.items()
                 if depth == level and (not number or str(essay) == number)}
        published = TOPIC_01_PAGE + '#essay' in allowed and TopicEssayPublication.objects.filter(depth__in=slots).exists()
        return JsonResponse({'ok': True, 'reply': (
            f'Open the Essays section and choose the {level.title()} reading level.'
            if published else 'That essay reading level is currently unavailable.'
        ), 'links': [{'href': TOPIC_01_PAGE + '#essay', 'label': 'Read the essays'}] if published else [],
            'provider': 'public_navigation', 'version': 'public-guide-v2'})
    suggested = []
    if isinstance(data.get('suggested'), list):
        suggested = [
            {**link, 'href': stable_topic_href(link.get('href'))}
            for link in data['suggested'][-10:] if isinstance(link, dict)
        ]
    progression = progression_answer(message, key, observation, catalog, pages, allowed, history, anchor, suggested[:10])
    if progression and not simulation:
        reply, links = progression
        return JsonResponse({'ok': True, 'reply': reply, 'links': links,
            'provider': 'public_progression', 'version': 'public-guide-v2'})
    answer = short_public_answer(message, page=key, observation=observation,
                                 catalog=catalog, history=history)
    if not simulation and answer is not None and route not in ('deep', 'evidence', 'science', 'page_explanation', 'follow_up'):
        reply, links = answer
        return JsonResponse({'ok': True, 'reply': reply,
            'links': [link for link in links if link['href'] in allowed],
            'provider': 'public_navigation', 'version': 'public-guide-v2'})

    reading = data.get('reading') if isinstance(data.get('reading'), dict) else {}
    # The essay picker is independent of the section URL.
    if anchor.startswith('essay') and str(reading.get('essay')) in ('1', '2'):
        anchor = 'essay-' + str(reading['essay'])
    section_key = 'essay' if anchor.startswith('essay-') else 'video' if anchor.startswith('video-') else anchor
    scoped_topic = topic_01.SLUG if key == TOPIC_01_PAGE else slug if snapshot else ''
    level = reading.get('level')
    level = level if level in ('curious', 'undergrad', 'researcher') else ''
    language = clean_text(data.get('locale'), 12).split('-')[0] or 'en'
    if re.search(r'[\u0600-\u06ff]', message):
        language = 'fa'
    peer = hashlib.sha256(request.META.get('REMOTE_ADDR', 'unknown').encode()).hexdigest()[:24]
    bucket = f'gq:pulsar-public:{peer}:{int(time.time() // 60)}'
    if not cache.add(bucket, 1, 120) and cache.incr(bucket) > 24:
        return JsonResponse({'ok': False, 'error': 'rate_limited', 'links': []}, status=429)
    retrieval_started = time.monotonic()
    brief = route in ('simple', 'navigation')
    recent = history[-2:] if brief else history[-4:]
    evidence = retrieve(records(pages, topics, labs), question=message, history=recent,
                        page=key, topic=scoped_topic, section=anchor, level=level, language=language,
                        limit=2 if brief else 5 if route == 'deep' else 4, with_scores=bool(trace))
    retrieval_ms = round((time.monotonic() - retrieval_started) * 1000, 2)
    if trace:
        trace.row['retrieval_ms'] = retrieval_ms
        trace.step('retrieval', started=retrieval_started, page=key, section=safe_code(anchor, ''),
                   locale=safe_code(language, None), topic=safe_code(scoped_topic, ''), level=level,
                   evidence=[{k: row[k] for k in ('source_id', 'revision', 'section', 'score', 'checksum', 'language')}
                             for row in evidence], status='recorded' if evidence else 'no_matches')
    assembly_started = time.monotonic() if trace else None
    same_page = any(row['url'].split('#')[0] == key or (
        scoped_topic and row['topic'] == scoped_topic
    ) for row in evidence)
    summarize = bool(re.search(r'\bsummari[sz]e\b', message, re.I))
    synced_context = _synced_page_context(snapshot, message, section_key) if (
        summarize or (snapshot and not same_page)
    ) else ''
    relevant = {href: label for href, label in allowed.items() if href.split('#')[0] == key}
    evidence_links = {row['url']: allowed[row['url']] for row in evidence if row['url'] in allowed}
    route_links = {**lab_links, **authoritative_links} if route in ('navigation', 'public') else {}
    offered = dict(list({**evidence_links, **route_links, **relevant}.items())[:12])
    depth = {
        'simple': 'Aim for 20–80 words.',
        'navigation': 'Aim for 20–80 words.',
        'public': 'Aim for 80–150 words when needed.',
        'follow_up': 'Aim for 80–150 words when needed.',
        'deep': 'Give the detail the question requests.',
    }.get(route, 'Use 150–300 words only if the explanation needs that depth.')
    context = {
        'Current page': {'route': key or '(unknown)', 'heading': observation.get('heading', ''),
                         'section': anchor, 'page_context_available': bool(snapshot)},
        'Intent': route,
        'Reply language hint': language,
        'Response depth': depth,
        'Visitor question': message,
    }
    if anchor.startswith('essay') or level:
        context['Current page']['reading'] = {'level': level, 'essay': clean_text(str(reading.get('essay', '')), 2)}
    if synced_context:
        context['Synchronized public page copy'] = synced_context
    if evidence:
        context['Retrieved published evidence'] = [
            {k: row[k] for k in ('source_id', 'revision', 'title', 'text', 'url', 'level', 'language')}
            for row in evidence if not synced_context or row['text'] not in synced_context
        ]
    if route in ('navigation', 'public') or key.startswith('/lab'):
        context['Verified availability'] = {'published_labs': [lab.slug for lab in labs],
                                            'current_interactive_preview': key.startswith(('/lab-', '/game-'))}
    if key == '/forum' and data.get('forum_topic'):
        context['Current public Forum thread'] = (
            public_thread_context(data.get('forum_topic')) or '(This thread is not available as an anonymous public read.)'
        )
    if recent:
        context['Recent conversation'] = recent
    if offered:
        context['Available destinations'] = offered
    if simulation:
        context['Live simulation'] = simulation
        context['Verified availability']['current_interactive_preview'] = True
    prompt = json.dumps(context, ensure_ascii=False, separators=(',', ':'))
    if trace:
        included = {row['source_id'] for row in context.get('Retrieved published evidence', [])}
        trace.step('selection', included=sorted(included), excluded=[
            {'source_id': row['source_id'], 'reason': 'duplicate_of_synchronized_page_context'}
            for row in evidence if row['source_id'] not in included],
            history_retained=len(recent), history_removed=len(history) - len(recent),
            synchronized_page_context=bool(synced_context))
        trace.step('assembly', started=assembly_started, context_chars=len(prompt), fields=list(context),
                   page=key, section=safe_code(anchor, ''), language=safe_code(language, None))
        if trace.capture:
            trace.private('selected_history', json.dumps(recent, ensure_ascii=False))
    if configured(surface='public_v11'):
        try:
            result = run_text(system=PUBLIC_SYSTEM, user=prompt,
                max_tokens=answer_tokens(route),
                surface='public_v11', skill='public', operation=model_operation(route),
                thread_id=thread_id or None,
                # Public continuity is the visitor's bounded local thread.
                # Never resolve an anonymous client-supplied thread to DB memory.
                locale=clean_text(data.get('locale'), 40) or None,
                metadata={'page': key, 'continuity': False})
            logger.info('pulsar_public_evidence %s', json.dumps({
                'run_id': result.run_id, 'route': route, 'retrieval_ms': retrieval_ms,
                'evidence': [(row['source_id'], row['revision']) for row in evidence],
            }))
            validation_started = time.monotonic() if trace else None
            reply, links = present_answer(result.text, offered, key)
            if trace:
                trace.step('tools', started=validation_started, status='validated' if reply else 'empty_response',
                           validated_links=len(links), rule='published_link_allowlist')
            if not reply:
                raise PulsarError('public_answer_empty')
            # The legacy simulator pages have no active Lab session or catalog entry.
            if key.startswith(('/lab-', '/game-')) and route == 'page_explanation' and language == 'en':
                reply = 'This preview is not publicly available as an interactive Lab. ' + reply
            if anchor.startswith('essay') and not links and key == TOPIC_01_PAGE and key + '#essay' in offered:
                links = [{'label': 'Read the essays', 'href': key + '#essay'}]
            request._public_feedback.update(result=result, strategy='public-structural-lexical',
                                            sources=context.get('Retrieved published evidence', []))
            return JsonResponse({'ok': True, 'reply': reply, 'links': links,
                'provider': result.provider, 'run_id': result.run_id, 'version': 'public-guide-v2',
                'metrics': {'latency_ms': int((time.monotonic() - started) * 1000),
                            'input_tokens': getattr(result, 'input_tokens', 0),
                            'output_tokens': getattr(result, 'output_tokens', 0),
                            'context_chars': len(prompt), 'retrieval_ms': retrieval_ms,
                            'provider_latency_ms': getattr(result, 'latency_ms', 0),
                            'model': getattr(result, 'model', ''), 'model_tier': getattr(result, 'model_tier', ''),
                            'page_context_available': bool(snapshot)}})
        except PulsarError as error:
            return _unavailable(error, started)
    # Honest transient failure, without a keyword index inventing capabilities.
    return _unavailable(PulsarProviderError('pulsar_provider_not_configured', provider='unavailable'), started)
