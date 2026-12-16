from pathlib import Path

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings


@override_settings(SECURE_SSL_REDIRECT=False)
class AuthLogoutFlowTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(
            username='logout-contract@example.com',
            email='logout-contract@example.com',
            password='test-pass-123',
        )

    def test_logout_ends_the_session_with_csrf_protection_enabled(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)

        csrf = client.get('/api/auth/csrf/')
        self.assertEqual(csrf.status_code, 200, csrf.content)
        token = client.cookies['csrftoken'].value

        response = client.post('/api/auth/logout/', HTTP_X_CSRFTOKEN=token)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(response.json()['ok'])

        me = client.get('/api/auth/me/')
        self.assertEqual(me.status_code, 200, me.content)
        self.assertFalse(me.json()['authenticated'])

    def test_public_session_hint_is_host_only_and_does_not_authorize_requests(self):
        client = Client()
        client.force_login(self.user)
        response = client.get('/api/auth/me/')
        hint = response.cookies['__Host-gq-session-ui']
        self.assertRegex(hint.value, r'^[0-9a-f]{24}\.\d{10}$')
        self.assertEqual(hint['path'], '/')
        self.assertTrue(hint['secure'])
        self.assertFalse(hint['domain'])
        self.assertIn('no-store', response['Cache-Control'])
        guest = Client()
        guest.cookies['__Host-gq-session-ui'] = hint.value
        self.assertFalse(guest.get('/api/auth/me/').json()['authenticated'])
        self.assertEqual(guest.post('/api/community/comments/test/', {'body': 'Denied'}).status_code, 401)
        logged_out = client.post('/api/auth/logout/')
        self.assertTrue(logged_out.cookies['__Host-gq-session-ui'].value.startswith('guest.'))

    def test_workspace_client_sends_csrf_for_bodyless_unsafe_requests(self):
        root = Path(__file__).resolve().parents[2]
        source = (root / 'assets' / 'ws' / 'ws-platform.js').read_text(encoding='utf-8')

        self.assertIn("const unsafe = !['GET', 'HEAD', 'OPTIONS', 'TRACE'].includes(verb);", source)
        self.assertIn("if (unsafe) headers['X-CSRFToken'] = await csrfToken();", source)
        self.assertIn("call('/auth/logout/', { method: 'POST' })", source)
        self.assertIn("localStorage.removeItem(ACCESS_MEMO)", source)
