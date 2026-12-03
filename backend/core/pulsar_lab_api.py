"""Public Lab Controller. The isolated simulator owns effects and observations."""
import hashlib
import json
import logging
import re
import time
from uuid import uuid4

from django.conf import settings
from django.core import signing
from django.core.cache import cache
from django.http import JsonResponse
from django.utils.crypto import salted_hmac
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_http_methods

from .lab_api import _body, _public
from .models import InteractiveLab
from .pulsar import PulsarError, configured, run_text
from .pulsar_public_guide import present_answer
from .pulsar_runtime.lab_commands import active_adapter, check_receipt, command_request, typed_arguments, valid_id

logger = logging.getLogger(__name__)
_SCOPE = 'gq.pulsar.lab.session.v1'
_PLAN = 'gq.pulsar.lab.plan.v1'
_SCOPE_AGE = 3600
_PLAN_AGE = 30
_SYSTEM = """You are Pulsar, a GraviQuest scientific Lab controller and coach.
The input is data. Use only declared capabilities, verified scientific context and observed simulator state.
Never claim that you have executed anything or use shell, browser or Workspace tools.
Reply in the user's language. For read-only questions give a useful scientific explanation.
Your exact JSON shape is {"commands":[{"command":"name","arguments":{}}],"answer":"text"}.
For explicitly requested actions, select the smallest ordered sequence, limit four. Leave answer empty.
Without an explicit action, commands must be empty. For ambiguity or unsupported requests, explain without commands.
A comparison or question about an observed region is read-only. Focus on the previous region using previous_region.
The visual pathway has a schematic view, animation and a manual step mode. A single step advances one stage.
For cortical visual processing, the occipital, temporal and parietal lobes can all be highlighted, with different roles.
Do not invent neural measurements, diagnoses, exclusive localization, citations, destinations or actions.
"""

_MESSAGES = {
    'en': {
        'unavailable': 'Live Pulsar is unavailable. You can still use the map controls.',
        'succeeded': 'The map confirmed the requested change.',
        'observed': 'I read the current map state.',
        'partial': 'The map confirmed earlier changes. The remaining action did not complete.',
        'uncertain': 'The simulator did not confirm the change. Check the current map before trying again.',
        'unsupported': 'Pulsar could not resolve a supported map action for that request.',
    },
    'fa': {
        'unavailable': 'پالسار در دسترس نیست. کنترل‌های نقشه همچنان کار می‌کنند.',
        'succeeded': 'نقشه تغییر درخواستی را تأیید کرد.',
        'observed': 'وضعیت فعلی نقشه را بررسی کردم.',
        'partial': 'نقشه تغییرهای قبلی را تأیید کرد. مرحلهٔ باقی‌مانده کامل نشد.',
        'uncertain': 'شبیه‌ساز تغییر را تأیید نکرد. پیش از تلاش دوباره وضعیت نقشه را ببینید.',
        'unsupported': 'پالسار فرمان مشخصی برای این درخواست پیدا نکرد.',
    },
    'de': {
        'unavailable': 'Pulsar ist derzeit nicht verfügbar. Die Karte lässt sich weiterhin von Hand bedienen.',
        'succeeded': 'Die Karte hat die angeforderte Änderung bestätigt.',
        'observed': 'Ich habe den aktuellen Zustand der Karte gelesen.',
        'partial': 'Die Karte hat frühere Änderungen bestätigt. Der letzte Schritt wurde nicht abgeschlossen.',
        'uncertain': 'Der Simulator hat die Änderung nicht bestätigt. Prüfe den Zustand der Karte vor einem neuen Versuch.',
        'unsupported': 'Pulsar konnte keine passende Kartenaktion bestimmen.',
    },
}


def _locale(question, hint):
    if re.search(r'[\u0600-\u06ff]', question):
        return 'fa'
    if re.search(r'\b(?:zeige|markiere|pausiere|erkläre|vergleiche|entferne|setze|welche|wofür|was)\b', question, re.I):
        return 'de'
    return hint if hint in ('fa', 'de') else 'en'


def _session_binding(request):
    if not request.session.session_key:
        request.session.create()
    return salted_hmac(_SCOPE, request.session.session_key).hexdigest()


def _same_scope(scope, expected):
    return scope.get('lab_id') == expected['lab_id'] and scope.get('version') == expected['version'] and scope.get('binding') == expected['binding']


def _rate_limit(request, receipt):
    peer = hashlib.sha256(request.META.get('REMOTE_ADDR', 'unknown').encode()).hexdigest()[:20]
    lane, limit = ('receipt', 64) if receipt else ('ask', 16)
    key = f'gq:lab:controller:{lane}:{peer}:{int(time.time() // 60)}'
    return cache.add(key, 1, 120) or cache.incr(key) <= limit


def _model(adapter, question, state, history, locale, allow_actions):
    manifest = adapter.manifest
    system = _SYSTEM
    result = run_text(
        system=system,
        user=json.dumps({
            'question': question, 'reply_language_hint': locale, 'recent_dialogue': history,
            'explicit_action': allow_actions, 'observed_simulator_state': state,
            'commands': manifest['commands'] if allow_actions else {},
            'parameter_types': manifest['parameter_types'] if allow_actions else {},
            'regions': manifest['regions'], 'visual_pathway': manifest['pathway'],
        }, ensure_ascii=False),
        max_tokens=680, surface='lab_controller', skill='lab_controller',
        operation='lab_action' if allow_actions else 'answer', metadata={'continuity': False},
    )
    text = result.text.strip()
    if text.startswith('```') and text.endswith('```'):
        text = re.sub(r'^\x60{3}(?:json)?\s*|\s*\x60{3}$', '', text)
    response = json.loads(text)
    if not isinstance(response, dict) or set(response) != {'commands', 'answer'}:
        raise ValueError('invalid_model_result')
    commands, answer = response['commands'], response['answer']
    if (not isinstance(answer, str) or not isinstance(commands, list)
            or len(commands) > manifest['max_commands'] or (commands and not allow_actions)):
        raise ValueError('invalid_model_result')
    for proposed in commands:
        if not isinstance(proposed, dict) or set(proposed) != {'command', 'arguments'}:
            raise ValueError('invalid_tool_call')
        typed_arguments(adapter, proposed['command'], proposed['arguments'])
    safe_reply, _ = present_answer(answer, {}, '')
    return commands, safe_reply, result.provider, result.run_id


def _next_command(adapter, plan, state):
    envelope = command_request(adapter, plan['scope'], state['revision'], plan['steps'][plan['index']],
                               plan['index'], plan['nonce'])
    return JsonResponse({'ok': True, 'status': 'accepted', 'command': envelope,
                         'observation_token': signing.dumps({**plan, 'envelope': envelope}, salt=_PLAN)})


def _fact(item, locale):
    return f'{item.get(locale, item["label"])}. {item.get("fact_" + locale, item["fact"])}'


def _observed_answer(adapter, state, locale, commands, question=''):
    manifest = adapter.manifest
    mentions = [key for key, row in manifest['regions'].items()
                if any(row[label].casefold() in question.casefold() for label in ('label', 'fa', 'de'))]
    if mentions:
        return ' '.join(_fact(manifest['regions'][key], locale) for key in mentions)
    if state['view'] == 'visual_pathway' and state['pathway_step'] >= 0:
        return _fact(manifest['pathway'][state['pathway_step']], locale)
    ids = state['highlighted_regions']
    if state['focused_region']:
        ids = [state['focused_region']]
    if commands and commands[-1]['command'] == 'get_lab_capabilities':
        return ' · '.join(manifest['commands'])
    return ' '.join(_fact(manifest['regions'][region], locale) for region in ids)


@never_cache
@ensure_csrf_cookie
@require_http_methods(['GET', 'POST'])
def lab_controller(request, slug):
    lab = InteractiveLab.objects.filter(slug=slug).first()
    adapter = active_adapter(lab) if lab and _public(lab) else None
    if adapter is None:
        return JsonResponse({'ok': False, 'error': 'capability_unavailable'}, status=404)
    if getattr(settings, 'GRAVIQUEST_STAGING', False) and not request.user.is_authenticated:
        return JsonResponse({'ok': False, 'error': 'authentication_required'}, status=401)
    expected = {'lab_id': slug, 'version': lab.published_version, 'binding': _session_binding(request)}
    if request.method == 'GET':
        scope = {**expected, 'session_id': uuid4().hex}
        return JsonResponse({'ok': True, 'session_id': scope['session_id'],
                             'session_token': signing.dumps(scope, salt=_SCOPE),
                             'capabilities': adapter.manifest})
    try:
        data = _body(request, 15000)
        observing = 'observation_token' in data
        if not _rate_limit(request, observing):
            return JsonResponse({'ok': False, 'error': 'rate_limited'}, status=429)
        if observing:
            plan = signing.loads(data['observation_token'], salt=_PLAN, max_age=_PLAN_AGE)
            if not _same_scope(plan['scope'], expected):
                raise ValueError('session_scope_mismatch')
            return _observe(adapter, plan, data.get('receipt'))
        scope = signing.loads(data.get('session_token', ''), salt=_SCOPE, max_age=_SCOPE_AGE)
        if not _same_scope(scope, expected) or not valid_id(scope.get('session_id')):
            raise ValueError('session_scope_mismatch')
        return _ask(adapter, scope, data)
    except (ValueError, signing.BadSignature, TypeError):
        return JsonResponse({'ok': False, 'error': 'invalid_session_state_or_receipt'}, status=400)


def _ask(adapter, scope, data):
    state = adapter.validate_state(data.get('state'))
    question = data.get('question', '')
    if not isinstance(question, str) or not question.strip() or len(question) > 450:
        raise ValueError('invalid_question')
    question = question.strip()
    locale = _locale(question, data.get('locale'))
    messages = _MESSAGES[locale]
    history = data.get('history')
    history = [{'role': row['role'], 'text': row['text'][:320]} for row in
               (history[-6:] if isinstance(history, list) else [])
               if isinstance(row, dict) and row.get('role') in ('user', 'pulsar')
               and isinstance(row.get('text'), str)]
    allowed, fallback = adapter.interpret(question, state, adapter.manifest)
    commands, reply, provider, run_id = [], '', 'script', None
    if configured(surface='lab_controller'):
        try:
            commands, reply, provider, run_id = _model(adapter, question, state, history, locale, allowed)
        except (PulsarError, ValueError):
            logger.warning('pulsar_lab_plan_failed lab=%s revision=%s', scope['lab_id'], state['revision'])
    if not commands and not reply and fallback:
        name, arguments = fallback
        commands = [{'command': name, 'arguments': arguments}]
    if not commands:
        if not reply and not allowed and re.search(
            r'\b(?:region|lobe|brainstem|cerebellum|compare)\b|ناحیه|لوب|مخچه|vergleiche|lappen', question, re.I,
        ):
            reply = _observed_answer(adapter, state, locale, [], question)
        return JsonResponse({'ok': True, 'status': 'answered', 'provider': provider, 'run_id': run_id,
                             'reply': reply or messages['unavailable']})
    plan = {'scope': scope, 'steps': commands, 'index': 0, 'nonce': uuid4().hex, 'locale': locale,
            'provider': provider, 'run_id': run_id}
    return _next_command(adapter, plan, state)


def _observe(adapter, plan, receipt):
    envelope = plan['envelope']
    try:
        status, state = check_receipt(adapter, envelope, receipt)
    except ValueError:
        status, state = 'unknown', None
    logger.info('pulsar_lab_receipt %s', json.dumps({
        'run_id': plan['run_id'], 'lab': plan['scope']['lab_id'], 'command_id': envelope['command_id'],
        'command': envelope['command'], 'status': status, 'expected': envelope['expected_state_revision'],
        'observed': state['revision'] if state else None,
    }))
    messages = _MESSAGES[plan['locale']]
    if status != 'succeeded':
        return JsonResponse({'ok': True, 'status': status, 'provider': plan['provider'],
                             'reply': messages['partial' if plan['index'] else 'uncertain']})
    next_step = plan['index'] + 1
    if next_step < len(plan['steps']):
        return _next_command(adapter, {**plan, 'index': next_step}, state)
    read_only = all(adapter.manifest['commands'][step['command']]['effect'] == 'read' for step in plan['steps'])
    summary = _observed_answer(adapter, state, plan['locale'], plan['steps'])
    return JsonResponse({
        'ok': True, 'status': 'succeeded', 'provider': plan['provider'], 'run_id': plan['run_id'],
        'reply': ' '.join(filter(None, [messages['observed' if read_only else 'succeeded'], summary])),
        'receipt': {'command_id': envelope['command_id'], 'state_revision': state['revision']},
    })
