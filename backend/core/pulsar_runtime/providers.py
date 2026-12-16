import json
import logging
import time
from urllib.parse import quote

import requests
from django.conf import settings

from .observation import current, dispatch
from .errors import PulsarError, PulsarProviderError
from .types import ProviderResponse


logger = logging.getLogger(__name__)


def _cloudflare_failure(*, response=None, payload=None, code=None):
    status = getattr(response, 'status_code', None)
    status = status if type(status) is int else None
    rows = payload.get('errors', []) if isinstance(payload, dict) else []
    codes = [row.get('code') for row in rows[:4] if isinstance(row, dict)] if isinstance(rows, list) else []
    if code is None:
        code = ('cloudflare_ai_quota_exhausted' if 4006 in codes else
                'cloudflare_ai_authentication_failed' if status in (401, 403) else
                'cloudflare_ai_rate_limited' if status == 429 else 'cloudflare_ai_failed')
    headers = getattr(response, 'headers', {}) or {}
    retry = headers.get('Retry-After')
    retry = int(retry) if isinstance(retry, str) and retry.isdecimal() else None
    error = PulsarProviderError(code, http_status=status, provider_codes=codes, retry_after=retry)
    # HTTPError.__str__ contains the account URL; provider bodies can echo user
    # content. Neither belongs in production logs or the public response.
    logger.warning('pulsar_provider_failure %s', json.dumps(error.diagnostics()))
    return error


def _clean_setting(name, default=''):
    return str(getattr(settings, name, default) or '').strip()


def _csv_setting(name, default=''):
    raw = _clean_setting(name, default)
    return [item.strip().lower() for item in raw.split(',') if item.strip()]


def _pricing():
    raw = _clean_setting('PULSAR_MODEL_PRICING_JSON')
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        logger.warning('Invalid PULSAR_MODEL_PRICING_JSON; cost telemetry disabled')
        return {}
    return value if isinstance(value, dict) else {}


def _estimate_cost(model, input_tokens, output_tokens):
    row = _pricing().get(model) if model else None
    if not isinstance(row, dict):
        return 0.0
    try:
        input_rate = float(row.get('input_per_million') or 0)
        output_rate = float(row.get('output_per_million') or 0)
    except (TypeError, ValueError):
        return 0.0
    return (
        (max(0, int(input_tokens or 0)) / 1_000_000) * input_rate
        + (max(0, int(output_tokens or 0)) / 1_000_000) * output_rate
    )


def _usage_value(payload, *names):
    if not isinstance(payload, dict):
        return 0
    for name in names:
        value = payload.get(name)
        if value not in (None, ''):
            try:
                return int(value)
            except (TypeError, ValueError):
                continue
    return 0


def _response(text, *, provider, model, started, usage=None):
    text = str(text or '').strip()
    if not text:
        raise PulsarError(f'{provider}_empty')
    usage = usage if isinstance(usage, dict) else {}
    input_tokens = _usage_value(
        usage,
        'input_tokens', 'prompt_tokens', 'promptTokenCount', 'inputTokens',
    )
    output_tokens = _usage_value(
        usage,
        'output_tokens', 'completion_tokens', 'candidatesTokenCount', 'outputTokens',
    )
    return ProviderResponse(
        text=text,
        provider=provider,
        model=model,
        latency_ms=max(0, int((time.monotonic() - started) * 1000)),
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        estimated_cost_usd=_estimate_cost(model, input_tokens, output_tokens),
    )


def _cloudflare_model(tier):
    tier = str(tier or 'general').strip().lower()
    setting_name = {
        'fast': 'PULSAR_MODEL_FAST',
        'general': 'PULSAR_MODEL_GENERAL',
        'deep': 'PULSAR_MODEL_DEEP',
    }.get(tier, 'PULSAR_MODEL_GENERAL')
    return (
        _clean_setting(setting_name)
        or _clean_setting('CLOUDFLARE_AI_MODEL')
        or '@cf/meta/llama-3.3-70b-instruct-fp8-fast'
    )


def _managed_model_configured(prefix):
    return any(
        _clean_setting(f'PULSAR_{prefix}_MODEL_{tier}')
        for tier in ('FAST', 'GENERAL', 'DEEP')
    )


def _provider_name(provider):
    return str(
        getattr(provider, 'name', '')
        or provider.__class__.__name__
    ).strip().lower()


def _provider_fallback_model(provider_name):
    prefix = {
        'cloudflare-workers-ai': 'CLOUDFLARE',
        'openai': 'OPENAI',
        'anthropic': 'ANTHROPIC',
        'gemini': 'GEMINI',
    }.get(str(provider_name or '').strip().lower())
    if prefix:
        specific = _clean_setting(f'PULSAR_{prefix}_MODEL_FALLBACK')
        if specific:
            return specific
    return _clean_setting('PULSAR_MODEL_FALLBACK')


def _provider_matches(provider, name):
    name = str(name or '').strip().lower()
    aliases = {
        'cloudflare': {'cloudflare', 'cloudflare-workers-ai'},
        'cloudflare-workers-ai': {'cloudflare', 'cloudflare-workers-ai'},
        'openai': {'openai'},
        'anthropic': {'anthropic'},
        'gemini': {'gemini'},
    }
    return _provider_name(provider) in aliases.get(name, {name})


def _managed_model(prefix, tier):
    tier = str(tier or 'general').strip().upper()
    return (
        _clean_setting(f'PULSAR_{prefix}_MODEL_{tier}')
        or _clean_setting(f'PULSAR_{prefix}_MODEL_GENERAL')
    )


class ManagedCloudflareProvider:
    name = 'cloudflare-workers-ai'

    def configured(self):
        return bool(
            _clean_setting('CLOUDFLARE_AI_ACCOUNT_ID')
            and _clean_setting('CLOUDFLARE_AI_API_TOKEN')
        )

    def complete(
        self,
        *,
        system,
        user,
        max_tokens=900,
        temperature=0.2,
        tier='general',
        model_override=None,
        response_format=None,
    ):
        account_id = _clean_setting('CLOUDFLARE_AI_ACCOUNT_ID')
        token = _clean_setting('CLOUDFLARE_AI_API_TOKEN')
        model = str(model_override or _cloudflare_model(tier)).strip()
        timeout = int(getattr(settings, 'CLOUDFLARE_AI_TIMEOUT', 45) or 45)
        if not account_id or not token:
            raise PulsarError('cloudflare_ai_not_configured')

        started = time.monotonic()
        request_body = {
            'messages': [
                {'role': 'system', 'content': str(system)},
                {'role': 'user', 'content': str(user)},
            ],
            'max_tokens': int(max_tokens),
            'temperature': float(temperature),
        }
        if model == '@cf/google/gemma-4-26b-a4b-it':
            request_body['chat_template_kwargs'] = {'enable_thinking': False}
        if response_format is not None:
            # Workers AI JSON Mode is opt-in; the caller still verifies the
            # returned structure and defaults to human review on any failure.
            request_body['response_format'] = response_format
        try:
            dispatch(self.name, model, system, user, max_tokens, temperature=temperature)
            response = requests.post(
                f'https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{model}',
                headers={
                    'Authorization': f'Bearer {token}',
                    'Content-Type': 'application/json',
                },
                json=request_body,
                timeout=(8, max(15, timeout)),
            )
        except requests.Timeout:
            raise _cloudflare_failure(code='cloudflare_ai_timeout') from None
        except requests.RequestException:
            raise _cloudflare_failure(code='cloudflare_ai_network_error') from None
        try:
            payload = response.json()
        except ValueError:
            raise _cloudflare_failure(response=response, code='cloudflare_ai_invalid_response') from None
        status = getattr(response, 'status_code', 200)
        if (type(status) is int and status >= 400) or not isinstance(payload, dict) or payload.get('success') is False:
            raise _cloudflare_failure(response=response, payload=payload)
        result = payload.get('result')
        usage = payload.get('usage') if isinstance(payload.get('usage'), dict) else {}
        if isinstance(result, dict):
            answer = result.get('response') or result.get('text') or result.get('answer')
            if not answer and isinstance(result.get('choices'), list) and result['choices']:
                choice = result['choices'][0]
                if isinstance(choice, dict) and isinstance(choice.get('message'), dict):
                    if choice.get('finish_reason') == 'length':
                        raise _cloudflare_failure(code='cloudflare_ai_truncated_response')
                    answer = choice['message'].get('content')
            if isinstance(result.get('usage'), dict):
                usage = result.get('usage')
        else:
            answer = result
        # Schema mode can return a native JSON object instead of a string.
        # A Python dict repr uses single quotes and is NOT valid JSON.
        if response_format is not None and isinstance(answer, (dict, list)):
            answer = json.dumps(answer, ensure_ascii=False)
        try:
            return _response(answer, provider=self.name, model=model, started=started, usage=usage)
        except PulsarError:
            raise _cloudflare_failure(response=response, code='cloudflare_ai_empty_response') from None


class ManagedOpenAIProvider:
    name = 'openai'

    def configured(self):
        return bool(
            _clean_setting('PULSAR_OPENAI_API_KEY')
            and _managed_model_configured('OPENAI')
        )

    def complete(
        self,
        *,
        system,
        user,
        max_tokens=900,
        temperature=0.2,
        tier='general',
        model_override=None,
    ):
        key = _clean_setting('PULSAR_OPENAI_API_KEY')
        model = str(model_override or _managed_model('OPENAI', tier)).strip()
        base_url = _clean_setting('PULSAR_OPENAI_BASE_URL', 'https://api.openai.com/v1').rstrip('/')
        timeout = int(getattr(settings, 'PULSAR_OPENAI_TIMEOUT', 45) or 45)
        if not key or not model:
            raise PulsarError('openai_not_configured')
        started = time.monotonic()
        try:
            dispatch(self.name, model, system, user, max_tokens, temperature=temperature)
            response = requests.post(
                base_url + '/chat/completions',
                headers={
                    'Authorization': f'Bearer {key}',
                    'Content-Type': 'application/json',
                },
                json={
                    'model': model,
                    'messages': [
                        {'role': 'system', 'content': str(system)},
                        {'role': 'user', 'content': str(user)},
                    ],
                    'max_tokens': int(max_tokens),
                    'temperature': float(temperature),
                },
                timeout=(8, max(15, timeout)),
            )
            response.raise_for_status()
            payload = response.json()
            answer = payload['choices'][0]['message']['content']
        except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as exc:
            logger.warning('Pulsar OpenAI request failed: %s', exc)
            raise PulsarError('openai_failed') from exc
        return _response(
            answer,
            provider=self.name,
            model=model,
            started=started,
            usage=payload.get('usage'),
        )


class ManagedAnthropicProvider:
    name = 'anthropic'

    def configured(self):
        return bool(
            _clean_setting('PULSAR_ANTHROPIC_API_KEY')
            and _managed_model_configured('ANTHROPIC')
        )

    def complete(
        self,
        *,
        system,
        user,
        max_tokens=900,
        temperature=0.2,
        tier='general',
        model_override=None,
    ):
        key = _clean_setting('PULSAR_ANTHROPIC_API_KEY')
        model = str(model_override or _managed_model('ANTHROPIC', tier)).strip()
        base_url = _clean_setting('PULSAR_ANTHROPIC_BASE_URL', 'https://api.anthropic.com').rstrip('/')
        timeout = int(getattr(settings, 'PULSAR_ANTHROPIC_TIMEOUT', 45) or 45)
        if not key or not model:
            raise PulsarError('anthropic_not_configured')
        started = time.monotonic()
        try:
            dispatch(self.name, model, system, user, max_tokens, temperature=temperature)
            response = requests.post(
                base_url + '/v1/messages',
                headers={
                    'x-api-key': key,
                    'anthropic-version': _clean_setting(
                        'PULSAR_ANTHROPIC_VERSION',
                        '2023-06-01',
                    ),
                    'Content-Type': 'application/json',
                },
                json={
                    'model': model,
                    'system': str(system),
                    'messages': [{'role': 'user', 'content': str(user)}],
                    'max_tokens': int(max_tokens),
                    'temperature': float(temperature),
                },
                timeout=(8, max(15, timeout)),
            )
            response.raise_for_status()
            payload = response.json()
            blocks = payload.get('content') or []
            answer = ''.join(
                str(block.get('text') or '')
                for block in blocks
                if isinstance(block, dict) and block.get('type') == 'text'
            )
        except (requests.RequestException, ValueError, TypeError) as exc:
            logger.warning('Pulsar Anthropic request failed: %s', exc)
            raise PulsarError('anthropic_failed') from exc
        return _response(
            answer,
            provider=self.name,
            model=model,
            started=started,
            usage=payload.get('usage'),
        )


class ManagedGeminiProvider:
    name = 'gemini'

    def configuration(self, tier):
        return (
            _clean_setting('PULSAR_GEMINI_API_KEY'),
            _managed_model('GEMINI', tier),
            _clean_setting('PULSAR_GEMINI_BASE_URL', 'https://generativelanguage.googleapis.com').rstrip('/'),
            int(getattr(settings, 'PULSAR_GEMINI_TIMEOUT', 45) or 45),
        )

    def configured(self):
        return bool(
            _clean_setting('PULSAR_GEMINI_API_KEY')
            and _managed_model_configured('GEMINI')
        )

    def complete(
        self,
        *,
        system,
        user,
        max_tokens=900,
        temperature=0.2,
        tier='general',
        model_override=None,
        public_url_context=False,
    ):
        key, model, base_url, timeout = self.configuration(tier)
        model = str(model_override or model).strip()
        if not key or not model:
            raise PulsarError('gemini_not_configured')
        started = time.monotonic()
        encoded_model = quote(model, safe='-_./')
        envelope = {
            'systemInstruction': {'parts': [{'text': str(system)}]},
            'contents': [{'role': 'user', 'parts': [{'text': str(user)}]}],
            'generationConfig': {'temperature': float(temperature), 'maxOutputTokens': int(max_tokens)},
        }
        if public_url_context:
            envelope['tools'] = [{'urlContext': {}}]
        try:
            dispatch(self.name, model, system, user, max_tokens, temperature=temperature)
            response = requests.post(
                f'{base_url}/v1beta/models/{encoded_model}:generateContent',
                headers={'Content-Type': 'application/json', 'x-goog-api-key': key},
                json=envelope,
                timeout=(8, max(15, timeout)),
            )
            response.raise_for_status()
            payload = response.json()
            candidate = payload['candidates'][0]
            if public_url_context and not any(
                row.get('urlRetrievalStatus') == 'URL_RETRIEVAL_STATUS_SUCCESS'
                for row in candidate.get('urlContextMetadata', {}).get('urlMetadata', [])
            ):
                raise ValueError('public_url_retrieval_failed')
            parts = candidate['content']['parts']
            answer = ''.join(str(part.get('text') or '') for part in parts if not part.get('thought'))
        except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as exc:
            status = getattr(getattr(exc, 'response', None), 'status_code', None)
            code = ('gemini_rate_limited' if status == 429 else
                    'gemini_authentication_failed' if status in (401, 403) else
                    'gemini_timeout' if isinstance(exc, requests.Timeout) else 'gemini_failed')
            error = PulsarProviderError(code, provider='gemini', http_status=status)
            logger.warning('pulsar_provider_failure %s', json.dumps(error.diagnostics()))
            raise error from None
        return _response(
            answer,
            provider=self.name,
            model=model,
            started=started,
            usage=payload.get('usageMetadata'),
        )


PROVIDER_FACTORIES = {
    'cloudflare': ManagedCloudflareProvider,
    'cloudflare-workers-ai': ManagedCloudflareProvider,
    'openai': ManagedOpenAIProvider,
    'anthropic': ManagedAnthropicProvider,
    'gemini': ManagedGeminiProvider,
}


class ModelGateway:
    """Multi-provider boundary used by the Pulsar Harness.

    Tier selection belongs to the DecisionRouter. The gateway then chooses the
    configured provider order for that tier and fails over without changing the
    Harness, Skills, tools or memory contracts.
    """

    def __init__(self, provider=None, providers=None):
        if provider is not None:
            self.providers = [provider]
        elif providers is not None:
            self.providers = list(providers)
        else:
            names = _csv_setting(
                'PULSAR_PROVIDER_ORDER',
                'cloudflare,openai,anthropic,gemini',
            )
            self.providers = []
            seen = set()
            for name in names:
                factory = PROVIDER_FACTORIES.get(name)
                canonical = getattr(factory, 'name', name) if factory else name
                if factory and canonical not in seen:
                    self.providers.append(factory())
                    seen.add(canonical)

    def configured(self):
        return any(provider.configured() for provider in self.providers)

    def status(self):
        return [
            {
                'provider': _provider_name(provider),
                'configured': bool(provider.configured()),
            }
            for provider in self.providers
        ]

    def _ordered(self, tier, provider_override=None):
        if provider_override:
            target = str(provider_override).strip().lower()
            matched = [
                provider for provider in self.providers
                if _provider_matches(provider, target)
            ]
            if not matched:
                raise PulsarError('pulsar_provider_not_available')
            return matched

        pin = _clean_setting(f'PULSAR_PROVIDER_{str(tier or "general").upper()}').lower()
        configured = [provider for provider in self.providers if provider.configured()]
        if not pin:
            return configured
        preferred = [provider for provider in configured if _provider_matches(provider, pin)]
        rest = [provider for provider in configured if not _provider_matches(provider, pin)]
        return preferred + rest

    def complete(self, *, provider_override=None, **kwargs):
        # Other providers and existing Pulsar surfaces never receive the
        # Cloudflare-specific structured output parameter.
        response_format = kwargs.pop('response_format', None)
        tier = kwargs.get('tier', 'general')
        providers = self._ordered(tier, provider_override=provider_override)
        if not providers:
            raise PulsarError('pulsar_no_model_provider_configured')

        trace = current.get()
        errors = []
        last_error = None
        for provider in providers:
            attempt = time.monotonic() if trace else None
            if trace and errors:
                trace.row['fallback'] = True
            provider_kwargs = dict(kwargs)
            if response_format is not None and isinstance(provider, ManagedCloudflareProvider):
                provider_kwargs['response_format'] = response_format
            try:
                return provider.complete(**provider_kwargs)
            except PulsarError as exc:
                last_error = exc
                provider_name = _provider_name(provider)
                errors.append(f'{provider_name}:{exc}')
                if trace:
                    trace.failure(exc)
                    trace.row.setdefault('provider', provider_name)
                    trace.step('inference', started=attempt, status='failed', provider=provider_name,
                               error=trace.row['error_code'], http_status=getattr(exc, 'http_status', None),
                               provider_codes=getattr(exc, 'provider_codes', ()))
                fallback = _provider_fallback_model(provider_name)
                if fallback:
                    if trace:
                        trace.row['fallback'] = True
                    fallback_started = time.monotonic() if trace else None
                    try:
                        retry_kwargs = dict(provider_kwargs)
                        retry_kwargs['model_override'] = fallback
                        return provider.complete(**retry_kwargs)
                    except PulsarError as fallback_exc:
                        last_error = fallback_exc
                        errors.append(f'{provider_name}:fallback:{fallback_exc}')
                        if trace:
                            trace.failure(fallback_exc)
                            trace.step('inference', started=fallback_started, status='fallback_failed',
                                       provider=provider_name, model=fallback, error=trace.row['error_code'],
                                       http_status=getattr(fallback_exc, 'http_status', None))
                if provider_override:
                    break
                logger.warning(
                    'Pulsar provider %s failed; trying next configured provider',
                    provider_name,
                )
        raise PulsarError('pulsar_all_model_providers_failed:' + '|'.join(errors)) from last_error
