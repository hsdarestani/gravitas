"""Exercise the OCS response boundary without contacting Nextcloud."""
import json
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings
from requests import Response

from . import cloud, workspace_studio_talk as talk


def ocs(http, code, data, status='ok'):
    response = Response()
    response.status_code = http
    response._content = json.dumps({
        'ocs': {'meta': {'status': status, 'statuscode': code}, 'data': data},
    }).encode()
    return response


@override_settings(NEXTCLOUD_INTERNAL_URL='http://cloud.test', NEXTCLOUD_PUBLIC_URL='https://cloud.test',
                   NEXTCLOUD_CONNECT_TIMEOUT=1, NEXTCLOUD_READ_TIMEOUT=1)
class TalkCreationTests(SimpleTestCase):
    def create(self, response):
        identity = SimpleNamespace(username='gravitas-u-10')
        with patch.object(cloud, '_auth', return_value=(identity.username, 'test')), \
                patch.object(cloud.requests, 'request', return_value=response) as request:
            room = talk._talk_request(identity, 'POST', 'v4/room', expected=(200, 201),
                                      data={'roomType': 1, 'invite': 'gravitas-u-11'})
        request.assert_called_once()
        return room

    def test_created_and_existing_direct_room(self):
        room = {'token': 'testroom', 'type': 1}
        for http, code in ((201, 201), (200, 200), (200, 100)):
            with self.subTest(http=http, code=code):
                self.assertEqual(self.create(ocs(http, code, room)), room)

    def test_reject_mismatched_or_failed_creation(self):
        for http, code, status in ((200, 201, 'ok'), (201, 201, 'failure'), (201, 403, 'failure'),
                                  (403, 403, 'failure')):
            with self.subTest(http=http, code=code, status=status):
                with self.assertRaises(talk.TalkIntegrationError):
                    self.create(ocs(http, code, {'token': 'testroom'}, status))

    def test_created_is_not_a_generic_ocs_success(self):
        with self.assertRaises(cloud.CloudError):
            cloud._ocs_data(ocs(201, 201, {}))
