import base64
import io
import json
import unittest
from unittest.mock import patch

import shared_openedx


def response(payload):
    result = io.BytesIO(json.dumps(payload).encode())
    result.status = 200
    return result


class SharedOpenEdxTests(unittest.TestCase):
    def config(self):
        return {
            'key': 'course-v1:GraviQuestStaging+OLXAcceptance+QA20261216',
            'client_id': 'example-staging-client',
            'client_secret': 'synthetic-only',
        }

    def token(self, **overrides):
        claims = {
            'preferred_username': 'gravitas_staging_bridge',
            'administrator': False,
            'superuser': False,
            **overrides,
        }
        body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip('=')
        return f'header.{body}.signature'

    @patch('shared_openedx.build_opener')
    def test_verify_bridge_uses_loopback_and_checks_the_approved_studio_course(self, build):
        opener = build.return_value
        token = self.token()
        opener.open.side_effect = [response({'access_token': token}), response({'title': 'QA'})]
        config = self.config()
        shared_openedx.verify_bridge(config)

        token_request, studio_request = (call.args[0] for call in opener.open.call_args_list)
        self.assertEqual(token_request.full_url, 'http://127.0.0.1:8181/oauth2/access_token')
        self.assertEqual(token_request.get_header('Host'), 'learn.graviquest.com')
        self.assertEqual(studio_request.full_url.rsplit('/', 1)[-1], config['key'])
        self.assertEqual(studio_request.get_header('Host'), 'studio.graviquest.com')
        self.assertEqual(studio_request.get_header('Authorization'), f'JWT {token}')

    @patch('shared_openedx.build_opener')
    def test_verify_bridge_rejects_global_staff_before_accessing_studio(self, build):
        opener = build.return_value
        opener.open.return_value = response({'access_token': self.token(administrator=True)})
        with self.assertRaisesRegex(SystemExit, 'restricted OAuth identity'):
            shared_openedx.verify_bridge(self.config())
        opener.open.assert_called_once()

    def test_embedded_management_shell_program_compiles(self):
        compile(shared_openedx.PROVISION, '<shared Open edX operator payload>', 'exec')


if __name__ == '__main__':
    unittest.main()
