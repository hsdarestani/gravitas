"""Opt-in provider lane for staging's public surfaces.

Requests use a staging-only key with a fixed vendor endpoint. The budget is
shared across workers and restarts, and a failed provider call consumes a slot.
"""
from datetime import datetime, timezone
import fcntl
import json
from pathlib import Path

from django.conf import settings

from .errors import PulsarProviderError
from .providers import ManagedGeminiProvider, ModelGateway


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
                    raise PulsarProviderError('staging_ai_budget_exhausted', provider='gemini', http_status=429)
                budget.seek(0)
                budget.truncate()
                budget.write(json.dumps({'day': day, 'daily': daily + 1,
                                         'minute': minute, 'burst': burst + 1}))
                budget.flush()
        except (OSError, ValueError, TypeError, KeyError) as exc:
            raise PulsarProviderError('staging_ai_budget_unavailable', provider='gemini') from exc
        return super().complete(**kwargs)


def models_for_surface(default, surface):
    if getattr(settings, 'GRAVIQUEST_STAGING', False) and surface in ('public', 'lab_controller'):
        return ModelGateway(providers=[StagingPublicGemini()])
    return default
