import json
from django.views.decorators.cache import never_cache
from django.http import JsonResponse
from django.views.decorators.http import require_GET
from .pulsar_runtime.demonstrations import execute


@never_cache
@require_GET
def demonstration(request, slug):
    raw = request.GET.get('settings', '')
    try:
        if len(raw) > 400:
            raise ValueError
        args = {'settings': json.loads(raw)} if raw else {}
        return JsonResponse(execute('lab.plan', slug, args))
    except (ValueError, OverflowError, RecursionError):
        return JsonResponse({'error': 'invalid_simulation'}, status=400)
