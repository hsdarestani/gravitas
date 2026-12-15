"""Production public inference using the existing Workers AI credentials."""

import re

from django.conf import settings
from django.db import DatabaseError, transaction
from django.utils import timezone

from .errors import PulsarProviderError
from .providers import ManagedCloudflareProvider, ModelGateway


def _budget_counts(row, now):
    minute = now.replace(second=0, microsecond=0)
    return (
        row.daily_calls if row and row.day == now.date() else 0,
        row.minute_calls if row and row.minute == minute else 0,
    )


def production_budget_status():
    from core.pulsar_observation_models import PulsarProductionBudget

    daily, burst = _budget_counts(PulsarProductionBudget.objects.filter(pk='public').first(), timezone.now())
    limit = settings.GQ_PULSAR_DAILY_CALLS
    return {'daily': daily, 'limit': limit, 'remaining': max(0, limit - daily), 'burst': burst,
            'burst_remaining': max(0, settings.GQ_PULSAR_BURST_CALLS - burst)}


def reserve_call(provider, *, evaluation=False):
    from core.pulsar_observation_models import PulsarProductionBudget

    try:
        with transaction.atomic():
            row, _ = PulsarProductionBudget.objects.select_for_update().get_or_create(pk='public')
            now = timezone.now()
            daily, burst = _budget_counts(row, now)
            daily_limit = settings.GQ_PULSAR_DAILY_CALLS - (12 if evaluation else 0)
            if daily >= daily_limit or burst >= settings.GQ_PULSAR_BURST_CALLS:
                raise PulsarProviderError('pulsar_production_budget_exhausted', provider=provider, http_status=429)
            row.day = now.date()
            row.minute = now.replace(second=0, microsecond=0)
            row.daily_calls = daily + 1
            row.minute_calls = burst + 1
            row.save(update_fields=['day', 'minute', 'daily_calls', 'minute_calls'])
    except DatabaseError as exc:
        raise PulsarProviderError('pulsar_production_budget_unavailable', provider=provider) from exc


class ProductionPublicCloudflare(ManagedCloudflareProvider):
    """Keep the V1.1 public route on approved Workers AI models."""

    def configured(self):
        return super().configured() and all(
            re.fullmatch(r'@cf/[A-Za-z0-9._-]+/[A-Za-z0-9._-]+', model)
            for model in settings.GQ_PULSAR_CF_MODELS.values()
        )

    def complete(self, *, tier='general', model_override=None, evaluation=False, **kwargs):
        if not self.configured():
            raise PulsarProviderError('cloudflare_ai_not_configured', provider=self.name)
        models = settings.GQ_PULSAR_CF_MODELS
        model = model_override or models.get(tier, models['general'])
        if model not in models.values():
            raise PulsarProviderError('cloudflare_ai_model_not_allowed', provider=self.name)
        reserve_call(self.name, evaluation=evaluation)
        kwargs['max_tokens'] = min(2400, max(1, int(kwargs.get('max_tokens', 900))))
        return super().complete(tier=tier, model_override=model, **kwargs)


def public_model_gateway():
    return ModelGateway(provider=ProductionPublicCloudflare())
