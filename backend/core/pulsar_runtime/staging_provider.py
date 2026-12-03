"""Opt-in provider lane for staging's public surfaces.

Requests use a staging-only key with a fixed vendor endpoint. The budget is
shared across workers and restarts, and a failed provider call consumes a slot.
"""
from datetime import datetime, timezone
import fcntl
import json
import re
import time

import requests
from pathlib import Path

from django.conf import settings

from .errors import PulsarError, PulsarProviderError
from .providers import ManagedGeminiProvider, ModelGateway, _response


class StagingPublicGemini(ManagedGeminiProvider):
    name = 'gemini'

    def configured(self):
        return bool(getattr(settings, 'GQ_STAGING_PULSAR_ENABLED', False)
                    and getattr(settings, 'GQ_STAGING_PULSAR_GEMINI_KEY', '')
                    and getattr(settings, 'GQ_STAGING_PULSAR_GEMINI_MODEL', ''))

    def configuration(self, tier):
        return (settings.GQ_STAGING_PULSAR_GEMINI_KEY, settings.GQ_STAGING_PULSAR_GEMINI_MODEL,
                'https://generativelanguage.googleapis.com', 18)

    def complete(self, **kwargs):
        _consume_budget(self.name)
        return super().complete(**kwargs)


def _consume_budget(provider):
    now = datetime.now(timezone.utc)
    path = Path(settings.STAGING_STATE) / 'pulsar-public-budget.json'
    try:
        with path.open('a+', encoding='utf-8') as budget:
            fcntl.flock(budget, fcntl.LOCK_EX)
            budget.seek(0)
            data = json.loads(budget.read() or '{}')
            day, minute = now.strftime('%Y-%m-%d'), now.strftime('%Y-%m-%dT%H:%M')
            daily = data['daily'] if data.get('day') == day else 0
            burst = data['burst'] if data.get('minute') == minute else 0
            if daily >= settings.GQ_STAGING_PULSAR_DAILY_CALLS or burst >= 8:
                raise PulsarProviderError('staging_ai_budget_exhausted', provider=provider, http_status=429)
            budget.seek(0)
            budget.truncate()
            budget.write(json.dumps({'day': day, 'daily': daily + 1,
                                     'minute': minute, 'burst': burst + 1}))
            budget.flush()
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise PulsarProviderError('staging_ai_budget_unavailable', provider=provider) from exc


class StagingCloudflareGateway:
    """Cloudflare's unified Workers AI / AI Gateway endpoint, staging only.

    The token and model selection are isolated from the normal provider settings.
    Only operator-approved model IDs can be sent. Third-party billing is opt-in.
    """
    name = 'cloudflare-ai-gateway'

    def _models(self):
        return {tier: str(getattr(settings, 'GQ_STAGING_PULSAR_CF_MODEL_' + tier.upper(), '') or '').strip()
                for tier in ('fast', 'general', 'deep')}

    def _allowed(self, model):
        if not model or model not in self._models().values():
            return False
        if not re.fullmatch(r'(?:@cf/)?[A-Za-z0-9._-]+/[A-Za-z0-9._-]+', model):
            return False
        return model.startswith('@cf/') or getattr(settings, 'GQ_STAGING_PULSAR_CF_ALLOW_THIRD_PARTY', False)

    def configured(self):
        return bool(getattr(settings, 'GRAVIQUEST_STAGING', False)
                    and getattr(settings, 'GQ_STAGING_PULSAR_ENABLED', False)
                    and re.fullmatch(r'[a-f0-9]{32}', getattr(settings, 'GQ_STAGING_PULSAR_CF_ACCOUNT_ID', ''))
                    and getattr(settings, 'GQ_STAGING_PULSAR_CF_TOKEN', '')
                    and re.fullmatch(r'[A-Za-z0-9_-]{1,64}', getattr(settings, 'GQ_STAGING_PULSAR_CF_GATEWAY', ''))
                    and self._allowed(self._models()['general']))

    def complete(self, *, system, user, max_tokens=900, temperature=0.2,
                 tier='general', model_override=None):
        if not self.configured():
            raise PulsarProviderError('staging_cloudflare_not_configured', provider=self.name)
        models = self._models()
        model = model_override or models.get(tier) or models['general']
        if not self._allowed(model):
            raise PulsarProviderError('staging_cloudflare_model_not_allowed', provider=self.name)
        _consume_budget(self.name)
        started = time.monotonic()
        account = settings.GQ_STAGING_PULSAR_CF_ACCOUNT_ID
        headers = {
            'Authorization': 'Bearer ' + settings.GQ_STAGING_PULSAR_CF_TOKEN,
            'Content-Type': 'application/json',
        }
        options = {
            'gateway': {'id': settings.GQ_STAGING_PULSAR_CF_GATEWAY, 'skipCache': True},
            'extraHeaders': {
                'cf-aig-collect-log': 'false',
                'cf-aig-collect-log-payload': 'false',
                'cf-aig-max-attempts': '1',
            },
        }
        try:
            response = requests.post(
                'https://api.cloudflare.com/client/v4/accounts/' + account + '/ai/run',
                headers=headers,
                json={'model': model, 'input': {
                    'messages': [{'role': 'system', 'content': str(system)},
                                 {'role': 'user', 'content': str(user)}],
                    'max_tokens': min(2400, max(512, int(max_tokens))),
                    'temperature': float(temperature),
                }, 'options': options},
                timeout=(8, 40), allow_redirects=False)
        except requests.Timeout:
            raise PulsarProviderError('staging_cloudflare_timeout', provider=self.name) from None
        except requests.RequestException:
            raise PulsarProviderError('staging_cloudflare_network_error', provider=self.name) from None
        try:
            payload = response.json()
        except ValueError:
            raise PulsarProviderError('staging_cloudflare_invalid_response', provider=self.name,
                                      http_status=response.status_code) from None
        if not isinstance(payload, dict) or not 200 <= response.status_code < 300 or payload.get('success') is False:
            errors = payload.get('errors', []) if isinstance(payload, dict) else []
            codes = [row['code'] for row in errors[:4] if isinstance(row, dict) and 'code' in row] if isinstance(errors, list) else []
            code = ('cloudflare_ai_quota_exhausted' if 4006 in codes else
                    'staging_cloudflare_authentication_failed' if response.status_code in (401, 403) else
                    'staging_cloudflare_rate_limited' if response.status_code == 429 else
                    'staging_cloudflare_failed')
            raise PulsarProviderError(code, provider=self.name, http_status=response.status_code,
                                      provider_codes=codes)
        result = payload.get('result', payload)
        if not isinstance(result, dict):
            raise PulsarProviderError('staging_cloudflare_invalid_result', provider=self.name)
        choices = result.get('choices')
        first = choices[0] if isinstance(choices, list) and choices and isinstance(choices[0], dict) else {}
        message = first.get('message')
        text = message.get('content') if isinstance(message, dict) else None
        if not isinstance(text, str) or not text.strip():
            text = result.get('response')
        if not isinstance(text, str) or not text.strip():
            raise PulsarProviderError('staging_cloudflare_empty_response', provider=self.name)
        # Never pass reasoning traces to users or accept an incomplete JSON plan.
        if first.get('finish_reason') == 'length':
            raise PulsarProviderError('staging_cloudflare_truncated_response', provider=self.name)
        return _response(text, provider=self.name, model=model, started=started, usage=result.get('usage'))


def models_for_surface(default, surface):
    if getattr(settings, 'GRAVIQUEST_STAGING', False) and surface in ('public', 'lab_controller'):
        return ModelGateway(providers=[StagingCloudflareGateway()])
    return default
