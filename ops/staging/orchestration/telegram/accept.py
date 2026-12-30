"""One Telegram canary. No deployed bot config, webhook or user preference mutation."""
import os
import re
import sys
from unittest.mock import patch

import requests

ORIGIN = 'https://staging.graviquest.com'
INBOX = ORIGIN + '/api/workspace-v2/studio/#page=inbox'
REVISION = '1e8ff95dc78db88abacaa3532ee5958561f1a931'
SUBJECT = '[STAGING · QA901] Work Studio Inbox delivery test'
BODY = 'Release pr/920 · Check the reminder title and unread indicator in Work Studio.\n\n' + INBOX


def require(condition):
    if not condition:
        raise ValueError('Predicate failed')


def live(email, password, deployment):
    """Use a fresh session. Read only the protected receipt and the Inbox destination."""
    require(email and password and re.fullmatch('[1-9][0-9]{0,18}', deployment))
    with requests.Session() as session:
        def call(path, data=None):
            headers = {}
            if data is not None:
                csrf = session.cookies.get('gravitas_staging_csrftoken', domain='staging.graviquest.com')
                require(csrf)
                headers = {'Origin': ORIGIN, 'Referer': ORIGIN + '/login', 'X-CSRFToken': csrf}
            result = session.request('POST' if data is not None else 'GET', ORIGIN + path,
                                     json=data, headers=headers, allow_redirects=False, timeout=(5, 15))
            require(result.status_code == 200 and result.headers.get('X-GraviQuest-Environment') == 'staging')
            return result
        call('/api/auth/csrf/')
        require(call('/api/auth/login/', {'email': email, 'password': password, 'keep': False}).json()['ok'])
        try:
            meta = call('/api/staging/release/').json()
            require((meta['environment'], meta['ref'], meta['revision'], str(meta['run_id']), meta['status'])
                    == ('staging', 'pr/920', REVISION, deployment, 'healthy'))
            require('text/html' in call('/api/workspace-v2/studio/').headers['Content-Type'])
        finally:
            require(call('/api/auth/logout/', {}).json()['ok'])
        require(call('/api/auth/me/').json()['authenticated'] is False)


def target(chat, expected):
    require(type(expected) is int and expected < 0 and chat['id'] == expected)
    require(chat['type'] in ('group', 'supergroup') and not chat.get('username')
            and not chat.get('active_usernames') and not chat.get('linked_chat_id'))


def issue(token, chat_id, post=requests.post):
    require(re.fullmatch(r'[1-9][0-9]{4,15}:[A-Za-z0-9_-]{30,100}', token))
    require(re.fullmatch('-[1-9][0-9]{1,15}', chat_id))
    cid = int(chat_id)

    def api(method, payload):
        require(method in ('getChat', 'sendMessage'))
        response = post('https://api.telegram.org/bot' + token + '/' + method, json=payload,
                        allow_redirects=False, timeout=(5, 12))
        require(response.status_code == 200)
        result = response.json()
        require(result.get('ok') is True)
        return result['result']

    target(api('getChat', {'chat_id': cid}), cid)
    receipt = []

    def send(method, payload):
        require(not receipt and method == 'sendMessage')
        require(payload == {'chat_id': cid, 'text': SUBJECT + '\n\n' + BODY, 'disable_web_page_preview': True})
        receipt.append(None)  # No retry after an ambiguous transport failure.
        result = api(method, {**payload, 'disable_notification': True})
        target(result['chat'], cid)
        require(type(result['message_id']) is int and result['message_id'] > 0
                and result['text'] == payload['text'] and result['from']['is_bot'] is True
                and str(result['from']['id']) == token.split(':')[0])
        receipt[0] = result['message_id']
        return {'ok': True}

    outbox(cid, send)
    require(len(receipt) == 1 and receipt[0])
    return receipt[0]


def outbox(cid, send):
    """Use the exact candidate's queue, claim, rendering and delivery logic with only synthetic rows."""
    import django
    from django.conf import settings
    from django.core.management import call_command
    os.environ['DJANGO_SETTINGS_MODULE'] = 'gravitas_backend.test_settings'
    settings.DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'}}
    settings.MIGRATION_MODULES = {'core': None}
    settings.PUBLIC_BASE_URL = ORIGIN
    settings.GRAVIQUEST_STAGING = True
    settings.WORKSPACE_STUDIO_ENABLED = True
    django.setup()
    from django.contrib.auth import get_user_model
    from django.db import connection
    from django.utils import timezone
    from core import task_notifications as notices
    from core.operating_models import TaskInAppNotification, TaskNotificationOutbox, TaskNotificationPreference
    require(connection.vendor == 'sqlite' and connection.settings_dict['NAME'] == ':memory:')
    call_command('migrate', run_syncdb=True, interactive=False, verbosity=0)
    user = get_user_model().objects.create_user('workspace-staging-qa-901@example.test')
    TaskNotificationPreference.objects.update_or_create(user=user, defaults={
        'telegram_chat_id': cid, 'telegram_enabled': True, 'email_enabled': False})
    def enqueue():
        return notices._enqueue_for_user(user, None, 'qa901:920:inbox', 'qa901.inbox',
                                         SUBJECT, BODY, {'url': INBOX}, reminder=True)
    require(enqueue() == 2)
    item = TaskInAppNotification.objects.get()
    item.read_at = seen = timezone.now()
    item.save(update_fields=['read_at'])
    require(enqueue() == 0 and TaskNotificationOutbox.objects.count() == 1)
    with patch.object(notices, '_telegram_api', send):
        require(notices.deliver_pending()['sent'] == 1)
        require(enqueue() == 0 and notices.deliver_pending()['sent'] == 0)
    require(TaskNotificationOutbox.objects.get().attempts == 1)
    require(TaskInAppNotification.objects.get().read_at == seen)


if __name__ == '__main__':
    try:
        if sys.argv[1:] == ['receipt']:
            live(os.environ.pop('QA_EMAIL'), os.environ.pop('QA_PASSWORD'), os.environ['STAGING_DEPLOYMENT_RUN'])
            print('Healthy #920 verified. Studio reachable. Temporary Staging session closed.')
        elif sys.argv[1:] == ['send']:
            receipt = issue(os.environ.pop('QA_TOKEN'), os.environ.pop('QA_GROUP'))
            print('Telegram accepted one silent QA message, message_id=%d. Fixture read state preserved.' % receipt)
        else:
            raise ValueError()
    except Exception:
        sys.exit('Staging check stopped. No automatic retry. Verify any ambiguous delivery in the QA group.')
