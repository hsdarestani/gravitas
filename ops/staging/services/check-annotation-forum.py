import io
import re
import secrets
from time import monotonic, sleep

import requests
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.utils import timezone

from core.annotation_forum import content_target, enabled, public_reply_chain
from core.annotation_forum_models import AnnotationForumCategory, AnnotationForumEvent, AnnotationForumPost, AnnotationForumVote
from core.annotation_forum_worker import Forum, _sections, _raw
from core.email_verification import mark_email_verified
from core.models import Comment, CommentLike, ContentItem
from core.pulsar_observation_models import PulsarObservation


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


# Spread independent simulated user actions over the native API window.
# Never sleep inside the measured delivery or relax the per-event deadline.
def pace_fixture():
    sleep(22)


def wait_for(label, check):
    started = monotonic()
    while monotonic() - started < 12:
        value = check()
        if value:
            print(f'{label}_ms={(monotonic() - started) * 1000:.0f}', flush=True)
            return value
        sleep(.5)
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


def approve_fixture(account, raw, native_topic=None):
    # Native moderation stays enabled. Only the exact per-run synthetic
    # author, category, topic and Markdown can be reviewed here.
    assert account in accounts and account.email.startswith(prefix + '-')
    actor = forum.actor(account.pk)
    category = AnnotationForumCategory.objects.get(topic_id=topic.pk, section='essay').discourse_id
    queue = forum.request('GET', f'/review.json?status=pending&category_id={category}')
    identities = {u['id'] for u in queue.get('users', []) if u['username'] == actor}
    matches = [r for r in queue['reviewables']
               if r['type'] == 'ReviewableQueuedPost' and r.get('target_created_by_id') in identities
               and r.get('topic_id') == native_topic and r.get('payload', {}).get('raw') == raw]
    assert len(matches) == 1, 'Expected one native pending post matching the synthetic fixture'
    item = matches[0]
    forum.request('PUT', f"/review/{int(item['id'])}/perform/approve_post.json",
                  payload={'version': item['version']})
    print('Reviewed isolated synthetic post via native Discourse moderation.', flush=True)


started_at = timezone.now()
try:
    author, browser = member('author')
    respondent, respondent_browser = member('respondent')
    admin, moderator = member('moderator')
    trace = PulsarObservation.objects.create(
        request_id=secrets.token_hex(16), surface='core', status='completed', started_at=timezone.now(),
        user=admin, capture='redacted', content={'question': ['Synthetic staging access check']},
    )
    trace_path = f'/api/platform/admin/pulsar/requests/{trace.pk}/'
    try:
        detail = send(moderator, 'GET', trace_path, 200)
        assert detail['content_state'] == 'available' and 'content' not in detail
        assert send(moderator, 'POST', trace_path + 'content/', 200)['content'] == trace.content
        send(browser, 'GET', trace_path, 403)
        send(browser, 'POST', trace_path + 'content/', 403)
        send(guest, 'GET', trace_path, 401)
        print('Staging Pulsar eligible administrator trace and ordinary member denial verified.', flush=True)
    finally:
        trace.delete()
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
    outcome = wait_for('website_submission', lambda: AnnotationForumPost.objects.filter(comment_id=pk).first()
                       or AnnotationForumEvent.objects.filter(key=f'post:{pk}',
                           error='forum_creation_requires_reconciliation').first())
    if isinstance(outcome, AnnotationForumEvent):
        approve_fixture(author, _raw(topic, Comment.objects.get(pk=pk), 'essay'))
    root = wait_for('website_to_forum', lambda: AnnotationForumPost.objects.filter(comment_id=pk).first())
    native = forum.request('GET', f'/posts/{root.discourse_post_id}.json')
    assert native['username'] == forum.actor(author.pk)
    assert 'A synthetic passage' in native['raw'] and 'Source context' in native['raw']
    assert f'annotation={pk}' in native['raw']
    assert forum.request('GET', f'/t/{root.discourse_topic_id}.json', public=True)['visible']
    assert any(row.get('discourse_url') for row in send(guest, 'GET', path, 200)['comments'])
    pace_fixture()
    reply = forum.request('POST', '/posts.json', actor=forum.actor(respondent.pk), payload={
        'topic_id': root.discourse_topic_id,
        'reply_to_post_number': root.post_number,
        'raw': 'Synthetic reply written on the isolated staging forum.',
    })
    if not reply.get('id'):
        approve_fixture(respondent, 'Synthetic reply written on the isolated staging forum.', root.discourse_topic_id)
        linked = wait_for('approved_reply_webhook', lambda: AnnotationForumPost.objects.filter(
            discourse_topic_id=root.discourse_topic_id, root=False).first())
        reply = forum.request('GET', f'/posts/{linked.discourse_post_id}.json')
        assert reply['username'] == forum.actor(respondent.pk)
    imported = wait_for('forum_to_website', lambda: AnnotationForumPost.objects.filter(
        discourse_post_id=reply['id'],
    ).first())
    assert Comment.objects.filter(pk=imported.comment_id, parent_id=pk, author=respondent).count() == 1
    assert any(row['id'] == imported.comment_id for row in send(guest, 'GET', path, 200)['comments'])
    pace_fixture()
    # Verify an ordinary page read and website edit independently from asynchronous
    # delivery. A website edit must go through its original moderation gate.
    started = monotonic()
    send(guest, 'GET', path, 200)
    print(f'website_read_ms={(monotonic() - started) * 1000:.0f}', flush=True)
    edited = 'Synthetic approved website edit for synchronization.'
    started = monotonic()
    response = send(browser, 'PATCH', path + f'{pk}/', 200, {'body': edited})
    print(f'website_edit_confirmation_ms={(monotonic() - started) * 1000:.0f}', flush=True)
    assert response['moderation'] == 'pending'
    assert send(guest, 'GET', path, 200)['comments'] == []
    send(moderator, 'PATCH', f'/api/platform/admin/site/comments/{pk}/', 200, {'status': 'published'})
    wait_for('website_edit_to_forum', lambda: edited in (forum.request(
        'GET', f'/posts/{root.discourse_post_id}.json', missing=True,
    ) or {}).get('raw', ''))

    # The native author can edit and delete the reply; identity and parent
    # mapping remain unchanged.
    pace_fixture()
    native_edit = 'Synthetic reply edited on the isolated staging forum.'
    forum.request('PUT', f"/posts/{reply['id']}.json", actor=forum.actor(respondent.pk),
                  payload={'post': {'raw': native_edit}, 'bypass_bump': True})
    wait_for('forum_edit_to_website', lambda: Comment.objects.filter(
        pk=imported.comment_id, parent_id=pk, author=respondent, body=native_edit,
    ).exists())

    # Native likes, unlike, and local likes are round-tripped using the same
    # mapped identity and one durable reaction row.
    def native_liked():
        post = forum.request('GET', f'/posts/{root.discourse_post_id}.json', actor=forum.actor(respondent.pk))
        return any(row.get('id') == 2 and row.get('acted') for row in post.get('actions_summary', []))

    pace_fixture()
    reaction_path = path + f'{pk}/reaction/'
    send(respondent_browser, 'POST', reaction_path, 200, {'value': 'like'})
    wait_for('website_like_to_forum', native_liked)
    forum.request('DELETE', f'/post_actions/{root.discourse_post_id}.json?post_action_type_id=2',
                  actor=forum.actor(respondent.pk))
    wait_for('forum_unlike_to_website', lambda: not CommentLike.objects.filter(
        comment_id=pk, user=respondent,
    ).exists())
    pace_fixture()
    forum.request('POST', '/post_actions.json', actor=forum.actor(respondent.pk),
                  payload={'id': root.discourse_post_id, 'post_action_type_id': 2})
    wait_for('forum_like_to_website', lambda: CommentLike.objects.filter(
        comment_id=pk, user=respondent, value=CommentLike.Value.LIKE,
    ).count() == 1)
    send(respondent_browser, 'POST', reaction_path, 200, {'value': ''})
    wait_for('website_unlike_to_forum', lambda: not native_liked())
    pace_fixture()
    # Voting is only presented where native topic voting is enabled.
    native_topic = forum.request('GET', f'/t/{root.discourse_topic_id}.json', actor=forum.actor(respondent.pk))
    if native_topic.get('can_vote') is True:
        wait_for('native_vote_capability', lambda: AnnotationForumPost.objects.filter(pk=root.pk, votable=True).exists())
        vote_path = f'/api/forum/annotations/{pk}/vote/'
        send(respondent_browser, 'POST', vote_path, 200, {'selected': True})
        wait_for('website_vote_to_forum', lambda: forum.request(
            'GET', f'/t/{root.discourse_topic_id}.json', actor=forum.actor(respondent.pk),
        ).get('user_voted') is True)
        forum.request('POST', '/voting/unvote', actor=forum.actor(respondent.pk),
                      payload={'topic_id': root.discourse_topic_id})
        wait_for('forum_unvote_to_website', lambda: not AnnotationForumVote.objects.filter(post=root, user=respondent).exists())
    else:
        print('Native topic voting is not available on the fixture.', flush=True)
    pace_fixture()
    forum.request('DELETE', f"/posts/{reply['id']}.json", actor=forum.actor(respondent.pk))
    wait_for('forum_deletion_to_website', lambda: not any(
        row['id'] == imported.comment_id for row in send(guest, 'GET', path, 200)['comments']
    ))
    assert AnnotationForumPost.objects.filter(comment_id=pk).count() == 1
    assert Comment.objects.filter(pk=imported.comment_id).count() <= 1

    pace_fixture()
    deletion_started = timezone.now()
    assert send(browser, 'DELETE', path + f'{pk}/', 200)['deleted']
    def confirmed_deletion():
        if not AnnotationForumPost.objects.filter(pk=root.pk, withdrawn=True).exists():
            return False
        if not AnnotationForumEvent.objects.filter(kind='webhook', payload__event='topic_destroyed',
                payload__topic=root.discourse_topic_id, updated_at__gte=deletion_started,
                finished_at__isnull=False, error='').exists():
            return False
        # Probe only after withdrawal and signed acknowledgment. Use a fresh
        # anonymous request, so a pre-delete response cannot be reused.
        response = requests.get(f'{settings.GRAVITAS_FORUM_URL}/t/{root.discourse_topic_id}.json',
            params={'qa': secrets.token_hex(8)}, headers={'Cache-Control': 'no-cache'},
            allow_redirects=False, timeout=3)
        return response.status_code in (404, 410)
    wait_for('website_deletion_to_forum', confirmed_deletion)
    print('Stage smoke verified pending privacy, identity, source anchor, both write directions, edits, reactions and deletion.', flush=True)
finally:
    if topic:
        Comment.objects.filter(content_key=prefix + '-essay-1-annotations').delete()
        topic.delete()
    for account in reversed(accounts):
        account.delete()
    guest.close()
    forum.close()

# Reuse the existing cursor-based management command, queuing historical public
# comments only after the isolated synthetic round trip passed. No remote calls
# or extra worker are made by this backfill command.
cursor = 0
for batch in range(1000):
    output = io.StringIO()
    call_command('process_annotation_forum', backfill=True, expected_origin=origin,
                 after=cursor, limit=100, stdout=output)
    match = re.fullmatch(r'Queued (\d+) comments\. Next cursor: (\d+)\. Exhausted: (True|False)\.', output.getvalue().strip())
    assert match, 'Unexpected historical reconciliation receipt'
    if match[3] == 'True':
        break
    next_cursor = int(match[2])
    assert next_cursor > cursor
    cursor = next_cursor
else:
    raise RuntimeError('Historical backfill exceeded its bounded cursor window')

# Reconciliation is complete only when published roots/replies retain unique
# mappings. Exclude private and hidden ancestry, never publish pending records.
eligible = []
for item in Comment.objects.filter(status=Comment.Status.PUBLISHED).iterator(chunk_size=100):
    if content_target(item.content_key)[0] and public_reply_chain(item):
        eligible.append(item.pk)
expected_categories = set()
outbound_keys = set()
for item in ContentItem.objects.filter(kind=ContentItem.Kind.TOPIC, status=ContentItem.Status.PUBLISHED).iterator(chunk_size=100):
    expected_categories.update((item.pk, section) for section in _sections(item) | {''})
    outbound_keys.add(f'topic:{item.pk}')
for item in Comment.objects.filter(pk__in=eligible).iterator(chunk_size=100):
    target, section = content_target(item.content_key)
    expected_categories.update(((target.pk, ''), (target.pk, section)))
    outbound_keys.add(f'post:{item.pk}')
for comment_id, user_id in CommentLike.objects.filter(comment_id__in=eligible).values_list('comment_id', 'user_id'):
    outbound_keys.add(f'reaction:{comment_id}:{user_id}')
deadline = monotonic() + 180
while monotonic() < deadline:
    missing = len(eligible) - AnnotationForumPost.objects.filter(comment_id__in=eligible, withdrawn=False).count()
    categories = set(AnnotationForumCategory.objects.values_list('topic_id', 'section'))
    missing_categories = len(expected_categories - categories)
    events = AnnotationForumEvent.objects.filter(key__in=outbound_keys)
    failed = events.filter(finished_at__isnull=False, error__gt='').count()
    pending = events.filter(finished_at__isnull=True).count()
    if failed:
        raise RuntimeError(f'Historical reconciliation has {failed} terminal outbound events')
    if not missing and not missing_categories and not pending:
        print(f'Historical annotation reconciliation: {len(eligible)} eligible, {len(expected_categories)} category mappings, zero missing/pending/failed.', flush=True)
        break
    sleep(2)
else:
    raise RuntimeError(f'Historical reconciliation incomplete: {missing} annotation mappings missing, {missing_categories} category mappings missing, {pending} events pending')
