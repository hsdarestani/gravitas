import re
import secrets
from time import monotonic, sleep

import requests
from django.conf import settings
from django.contrib.auth import get_user_model
from django.utils import timezone

from core.annotation_forum import enabled
from core.annotation_forum_models import AnnotationForumCategory, AnnotationForumEvent, AnnotationForumPost
from core.annotation_forum_worker import Forum
from core.email_verification import mark_email_verified
from core.models import Comment, ContentItem


origin = 'https://staging.graviquest.com'
assert settings.PUBLIC_BASE_URL == origin
assert settings.GRAVITAS_FORUM_URL == 'https://forum-staging.graviquest.com'
assert str(settings.DATABASES['default']['PORT']) == '15432'
assert enabled()
prefix = 'annotation-qa-' + secrets.token_hex(5)
users = get_user_model()
forum = Forum()
accounts = []
topic = None
guest = requests.Session()


def wait_for(label, check):
    started = monotonic()
    while monotonic() - started < 12:
        value = check()
        if value:
            print(f'{label}_ms={(monotonic() - started) * 1000:.0f}', flush=True)
            return value
        sleep(.2)
    failures = list(AnnotationForumEvent.objects.filter(
        updated_at__gte=started_at, error__gt='',
    ).values_list('kind', 'error')[:12])
    assert all(re.fullmatch(r'[a-z0-9_]{1,64}', item[1]) for item in failures)
    raise RuntimeError(f'{label} did not complete in 12 seconds. Worker states: {failures}')


def send(session, method, path, status, data=None):
    token = session.cookies.get(settings.CSRF_COOKIE_NAME, '')
    response = session.request(method, origin + path, json=data, timeout=7, allow_redirects=False,
                               headers={'Referer': origin + '/', 'X-CSRFToken': token})
    assert response.status_code == status, (method, path, response.status_code)
    return response.json()


def member(role):
    email = f'{prefix}-{role}@example.com'
    password = secrets.token_urlsafe(27) + '2!aB'
    user = users.objects.create_user(username=email, email=email, password=password,
                                    is_staff=role == 'moderator', is_superuser=role == 'moderator')
    accounts.append(user)
    mark_email_verified(user)
    session = requests.Session()
    send(session, 'GET', '/api/auth/csrf/', 200)
    send(session, 'POST', '/api/auth/login/', 200, {'email': email, 'password': password, 'keep': False})
    return user, session


started_at = timezone.now()
try:
    author, browser = member('author')
    respondent, _ = member('respondent')
    _, moderator = member('moderator')
    topic = ContentItem.objects.create(kind='topic', status='published', slug=prefix,
                                       title=f'Annotation verification {prefix[-10:]}', published_at=timezone.now(),
                                       topic_data={'essay_intro': 'A synthetic passage and its source context.'})
    key = prefix + '-essay-1-annotations'
    path = f'/api/community/comments/{key}/'
    wait_for('topic_and_essay_provision', lambda: AnnotationForumCategory.objects.filter(
        topic_id=topic.pk, section='essay',
    ).exists())
    started = monotonic()
    created = send(browser, 'POST', path, 201, {'body': 'Synthetic annotation for staging synchronization.',
                   'anchor': {'kind': 'passage', 'quote': 'A synthetic passage', 'heading': 'Source context'}})
    print(f'website_create_confirmation_ms={(monotonic() - started) * 1000:.0f}', flush=True)
    pk = created['comment']['id']
    assert created['moderation'] == 'pending'
    assert send(guest, 'GET', path, 200)['comments'] == []
    assert not AnnotationForumPost.objects.filter(comment_id=pk).exists()
    send(moderator, 'PATCH', f'/api/platform/admin/site/comments/{pk}/', 200, {'status': 'published'})
    root = wait_for('website_to_forum', lambda: AnnotationForumPost.objects.filter(comment_id=pk).first())
    native = forum.request('GET', f'/posts/{root.discourse_post_id}.json')
    assert native['username'] == forum.actor(author.pk)
    assert 'A synthetic passage' in native['raw'] and 'Source context' in native['raw']
    assert f'annotation={pk}' in native['raw']
    assert forum.request('GET', f'/t/{root.discourse_topic_id}.json', public=True)['visible']
    assert any(row.get('discourse_url') for row in send(guest, 'GET', path, 200)['comments'])
    reply = forum.request('POST', '/posts.json', actor=forum.actor(respondent.pk), payload={
        'topic_id': root.discourse_topic_id,
        'reply_to_post_number': root.post_number,
        'raw': 'Synthetic reply written on the isolated staging forum.',
    })
    assert reply.get('id'), 'Discourse put the reply into native moderation.'
    imported = wait_for('forum_to_website', lambda: AnnotationForumPost.objects.filter(
        discourse_post_id=reply['id'],
    ).first())
    assert Comment.objects.filter(pk=imported.comment_id, parent_id=pk, author=respondent).count() == 1
    assert any(row['id'] == imported.comment_id for row in send(guest, 'GET', path, 200)['comments'])
    send(browser, 'DELETE', path + f'{pk}/', 200)
    wait_for('website_deletion_to_forum', lambda: forum.request(
        'GET', f'/t/{root.discourse_topic_id}.json', public=True, missing=True,
    ) is None)
    print('Stage smoke verified pending privacy, identity, source anchor, both write directions, and deletion.', flush=True)
finally:
    if topic:
        Comment.objects.filter(content_key=prefix + '-essay-1-annotations').delete()
        topic.delete()
    for account in reversed(accounts):
        account.delete()
    guest.close()
    forum.close()
