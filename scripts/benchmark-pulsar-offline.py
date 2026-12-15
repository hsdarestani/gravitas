"""Replay the authored public bank against a disposable Django test database."""
import json
from time import monotonic
from unittest.mock import patch

import django
from django.conf import settings
from django.test import Client, override_settings

django.setup()

from core.pulsar_public_evalset import public_questions


if not settings.SETTINGS_MODULE.endswith('test_settings'):
    raise SystemExit('Use disposable Django test settings.')

rows = []
lab_cases = []
with override_settings(GQ_PULSAR_V11_PUBLIC=True), patch('core.pulsar_api.configured', return_value=False):
    for case in public_questions():
        if case['category'] == 'lab':
            lab_cases.append(case['id'])
            continue
        client = Client()
        started = monotonic()
        response = client.post('/api/pulsar/ask/', {
            'message': case['question'], 'page': case['page'], 'section': case.get('section', ''),
        }, content_type='application/json', REMOTE_ADDR=case['id'], HTTP_HOST='localhost')
        payload = response.json()
        rows.append({
            'id': case['id'], 'category': case['category'], 'status': response.status_code,
            'provider': payload.get('provider'), 'error': payload.get('error'),
            'latency_ms': round((monotonic() - started) * 1000, 3),
            'links': [link['href'] for link in payload.get('links', [])],
        })
print(json.dumps({'bank': len(rows) + len(lab_cases), 'public_requests': rows, 'browser_cases': lab_cases},
                 ensure_ascii=False, indent=2))
