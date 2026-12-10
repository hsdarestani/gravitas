"""Exercise the live feedback API using two synthetic responses."""

from contextlib import ExitStack
from http.cookiejar import CookieJar
import json
import os
from time import monotonic, sleep
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener

from smoke import NoRedirect, ORIGIN


RATING = '/api/pulsar/feedback/'
CONTROL = '/api/workspace-v2/pulsar/'
RELEASE = '/api/staging/release/'


class StagingSession:
    def __init__(self):
        self.cookies = CookieJar()
        self.client = build_opener(NoRedirect(), HTTPCookieProcessor(self.cookies))
        self.call('/api/auth/csrf/')

    def call(self, path, *, post=None, expected=(200,)):
        assert path.startswith('/api/'), 'Expected a stage API path'
        headers = {'Accept': 'application/json'}
        if post is not None:
            headers.update({'Origin': ORIGIN, 'Referer': ORIGIN + '/workspace-v2',
                            'Content-Type': 'application/json', 'X-CSRFToken': next(
                                cookie.value for cookie in self.cookies if cookie.name == 'gravitas_staging_csrftoken')})
        request = Request(ORIGIN + path, json.dumps(post).encode() if post is not None else None, headers)
        try:
            response = self.client.open(request, timeout=20)
        except HTTPError as error:
            response = error
        with response:
            assert response.code in expected, f'{path} returned {response.code}'
            data = json.load(response)
        return data


def rate(session, receipt, action, *, expected=(200,), **details):
    return session.call(RATING, post={'token': receipt['token'], 'action': action, **details}, expected=expected)


def wait_for_observation(owner, response_id):
    deadline = monotonic() + 8
    while monotonic() < deadline:
        row = owner.call(CONTROL + 'requests/' + response_id + '/', expected=(200, 404))
        if row.get('ok'):
            return row
        sleep(0.25)
    raise AssertionError('The feedback observation was not recorded')


def remove_rating(owner, session, receipt, revision):
    release = owner.call(RELEASE)
    assert release['environment'] == 'staging' and release['revision'] == revision, 'Staging changed before feedback cleanup'
    assert rate(session, receipt, 'remove')['feedback'] is None
    assert rate(session, receipt, 'read')['feedback'] is None


def main():
    owner, visitor = StagingSession(), StagingSession()
    assert owner.call('/api/auth/login/', post={'email': os.environ['STAGE_OWNER_EMAIL'],
                      'password': os.environ['STAGE_OWNER_PASSWORD'], 'keep': False})['ok']
    with ExitStack() as cleanup:
        cleanup.callback(owner.call, '/api/auth/logout/', post={})
        revision = os.environ['STAGE_EXPECTED_REVISION']
        release = owner.call(RELEASE)
        assert release['environment'] == 'staging' and release['revision'] == revision
        assert visitor.call(CONTROL + 'feedback/', expected=(401,))['error']
        run = os.environ['GITHUB_RUN_ID']
        attempt = os.environ['GITHUB_RUN_ATTEMPT']
        assert run.isascii() and run.isdecimal() and attempt.isascii() and attempt.isdecimal()
        thread_id = f'staging-feedback-{run}-{attempt}'
        public = visitor.call('/api/pulsar/ask/', post={'message': 'Which labs are available?', 'page': '/lab',
                              'thread_id': thread_id})['feedback_receipt']
        cleanup.callback(remove_rating, owner, visitor, public, revision)
        print(json.dumps({'qa_thread': thread_id, 'public_response': public['response_id']}), flush=True)
        private = owner.call('/api/platform/ai/ask/', post={'question': 'Where is Research Intelligence?', 'surface': 'core',
                             'thread_id': thread_id})['feedback_receipt']
        cleanup.callback(remove_rating, owner, owner, private, revision)
        key = private['response_id']
        print(json.dumps({'qa_thread': thread_id, 'private_response': key}), flush=True)
        assert public['response_id'] != key
        assert rate(visitor, private, 'read', expected=(404,))['error'] == 'feedback_not_found'
        assert rate(owner, public, 'read', expected=(404,))['error'] == 'feedback_not_found'
        for session, receipt in ((visitor, public), (owner, private)):
            assert rate(session, receipt, 'read')['feedback'] is None
            for _ in range(2):
                assert rate(session, receipt, 'rate', rating='like')['feedback']['rating'] == 'like'
        reason = 'Synthetic QA missing citation fixture@example.test'
        redacted = 'Synthetic QA missing citation [redacted]'
        assert rate(owner, private, 'rate', rating='dislike', issue='sources', reason=reason)['feedback']['reason'] == redacted
        assert rate(owner, private, 'read')['feedback'] == {'rating': 'dislike', 'issue': 'sources', 'reason': redacted}
        assert rate(visitor, public, 'read')['feedback']['rating'] == 'like'
        observation = wait_for_observation(owner, key)
        analytics = owner.call(CONTROL + 'feedback/?provider=workspace_navigation&retrieval_strategy=navigation')
        assert any(row['response_id'] == key and row['can_inspect'] for row in analytics['recent_negative'])
        assert any(row['provider'] == 'workspace_navigation' and row['version'] == 'pulsar-runtime-v1'
                   and 'model' in row for row in analytics['models'])
        assert any(row['retrieval_strategy'] == 'navigation' for row in analytics['strategies'])
        assert redacted not in json.dumps(analytics) and redacted not in json.dumps(observation)
        detail = owner.call(CONTROL + 'requests/' + key + '/content/', post={}, expected=(200, 403))
        if observation.get('has_feedback_reason'):
            assert detail['content']['feedback_reason'] == [redacted]
        else:
            assert detail['error'] == 'content_permission_required'
        print(json.dumps({'pulsar_feedback_public_authenticated': True, 'persistence_and_retry': True,
                          'isolated_receipts': True, 'analytics_breakdown': True,
                          'permission_checked': True, 'reason_revealed_to_owner': bool(observation.get('has_feedback_reason'))}))


if __name__ == '__main__':
    main()
