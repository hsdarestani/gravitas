"""Acceptance of the reported publication, run only after a protected switch."""
import json
from time import monotonic, sleep

import requests
from django.conf import settings
from django.core.management import call_command
from django.db import connection, transaction

from core.annotation_forum import content_target, enabled
from core.annotation_forum_models import AnnotationForumEvent, AnnotationForumPost
from core.annotation_forum_worker import Forum, _marker, _post, _test_category, _topic, _visible
from core.models import Comment

origin = 'https://staging.graviquest.com'
key = 'answer-that-looked-right-essay-1-annotations'
assert settings.PUBLIC_BASE_URL == origin and enabled()
assert settings.GRAVITAS_FORUM_URL == 'https://forum.graviquest.com'
assert connection.settings_dict['NAME'] == 'gravitas_workspace_staging'
assert str(connection.settings_dict['PORT']) == '15432'
item = Comment.objects.select_related('author').get(pk=11, content_key=key, parent=None, status='published')
import hashlib
fingerprint = chr(0).join((item.author.first_name or item.author.get_username(), item.anchor.get('quote', ''), item.body))
assert hashlib.sha256(fingerprint.encode()).hexdigest() == '277f35348762b998ede1e6dd5317a207056b15e787c31016d6b77f41739dae32'
assert item.anchor.get('level') == 'researcher'
topic, section = content_target(key)
assert topic and section == 'essay'
api = Forum()
try:
    category = _test_category(api, topic, section)
    call_command('inspect_annotation', '11', expected_origin=origin, expected_key=key)
    with transaction.atomic():
        current = Comment.objects.select_for_update().get(pk=item.pk)
        if (current.author_id, current.content_key, current.status, current.anchor, current.body, current.parent_id) != (
                item.author_id, key, 'published', item.anchor, item.body, None):
            raise SystemExit('Publication changed before retry.')
        event = AnnotationForumEvent.objects.select_for_update().filter(key='post:11').first()
        mapping = AnnotationForumPost.objects.filter(comment_id=11).first()
        if not mapping:
            if not (event and event.kind == 'post' and event.pk == 117 and event.finished_at and event.attempts == 15
                    and event.error == 'website_author_unavailable' and not event.publication_started_at
                    and not event.lease_until and event.payload.get('id') == item.pk):
                raise SystemExit('Delivery state changed since protected inspection. Reconcile before retry.')
            if api.actor(item.author_id) != 'gq_staging_bridge':
                raise SystemExit('Unverified staging actor. No retry.')
            call_command('process_annotation_forum', retry_event=event.pk, expected_origin=origin)
    deadline = monotonic() + 60
    while monotonic() < deadline:
        mapping = AnnotationForumPost.objects.filter(comment_id=11, shared_test=True, root=True, withdrawn=False).first()
        if mapping:
            break
        sleep(2)
    if not mapping:
        call_command('inspect_annotation', '11', expected_origin=origin, expected_key=key)
        raise RuntimeError('No verified shared Forum mapping. Inspect native moderation before another submission.')
    native = _topic(api, mapping.discourse_topic_id)
    post = _post(api, mapping.discourse_post_id)
    assert native and native['category_id'] == category and not native.get('deleted_at')
    assert _visible(post) and post['topic_id'] == native['id'] and post['post_number'] == 1
    assert post['username'] == 'gq_staging_bridge' and _marker(11) in post['raw']
    assert item.body in post['raw'] and '> reviewers' in post['raw']
    assert not _topic(api, native['id'], public=True)
    identity = api.request('GET', '/t/external_id/gq-staging-annotation-11.json', redirect=True)
    assert identity['id'] == native['id']
    response = requests.get(f'{origin}/api/community/comments/{key}/', timeout=12, allow_redirects=False)
    assert response.status_code == 200
    row, = [c for c in response.json()['comments'] if c['id'] == 11]
    assert row['discourse_url'] == f'{api.base}/t/{native["id"]}/1'
    print(json.dumps({'comment': item.pk, 'native_topic': native['id'], 'category': category,
                      'private': True, 'api_link_verified': True}))
finally:
    api.close()
