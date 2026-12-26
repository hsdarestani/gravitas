import hashlib
import json
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import urlparse

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core import mail
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from .annotation_forum_models import AnnotationForumEvent
from .email_verification import EMAIL_VERIFIED_GROUP, STAGING_ORIGIN, _verification_link, send_account_verification
from .models import Comment, WorkspaceMembership
from .platform_models import WorkspaceProfile

User = get_user_model()


class AccountEmailVerificationTests(TestCase):
    def _post(self, url, data):
        return self.client.post(url, json.dumps(data), content_type='application/json')

    def test_public_signup_sends_real_account_confirmation_and_link_marks_verified(self):
        with self.captureOnCommitCallbacks(execute=True):
            response = self._post('/api/auth/signup/', {
                'name': 'Ada Researcher',
                'email': 'ada@gravitas.test',
                'password': 'A-secure-password-456!',
            })
        self.assertEqual(response.status_code, 201)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].subject, 'Confirm your GraviQuest email')

        link = next(line for line in mail.outbox[0].body.splitlines() if line.startswith('http'))
        confirm = self.client.get(urlparse(link).path + '?' + urlparse(link).query)
        self.assertEqual(confirm.status_code, 302)
        self.assertIn('email_verified=1', confirm['Location'])

        user = User.objects.get(email='ada@gravitas.test')
        self.assertTrue(user.groups.filter(name=EMAIL_VERIFIED_GROUP).exists())

    def test_authenticated_user_can_resend_confirmation(self):
        user = User.objects.create_user(
            username='resend@gravitas.test',
            email='resend@gravitas.test',
            password='A-secure-password-789!',
        )
        mail.outbox.clear()
        self.client.force_login(user)
        response = self._post('/api/auth/email-confirm/resend/', {})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['sent'])
        self.assertEqual(len(mail.outbox), 1)


@override_settings(PUBLIC_BASE_URL=STAGING_ORIGIN, GRAVITAS_FORUM_URL='https://forum-staging.graviquest.com',
                   GRAVITAS_ANNOTATION_FORUM_ENABLED=True, GRAVITAS_ANNOTATION_FORUM_API_KEY='staging-test-api-key',
                   GRAVITAS_ANNOTATION_FORUM_WEBHOOK_SECRET='staging-webhook-test-only-0123456789')
class StagingEmailVerificationTests(TestCase):
    def test_only_allowed_mailbox_uses_the_staging_transport(self):
        author = User.objects.create_user(username='stage-author', email='stage-author@example.test')
        other = User.objects.create_user(username='other-author', email='other-author@example.test')
        with TemporaryDirectory() as directory, patch.dict('os.environ', {'CREDENTIALS_DIRECTORY': directory}):
            self.assertFalse(send_account_verification(author))
            (Path(directory) / 'forum-smtp.json').write_text(json.dumps({
                'user': 'sender@example.test', 'password': 'test-only',
                'recipients': [hashlib.sha256(author.email.encode()).hexdigest()],
            }))
            with patch('core.email_verification.EmailBackend') as smtp:
                self.assertFalse(send_account_verification(other))
                smtp.assert_not_called()
                smtp.return_value.send_messages.return_value = 1
                self.assertTrue(send_account_verification(author))
                self.assertTrue(smtp.call_args.kwargs['use_ssl'])
                messages, = smtp.return_value.send_messages.call_args.args
                message, = messages
                self.assertEqual(message.to, [author.email])
                self.assertEqual(message.from_email, 'sender@example.test')
                self.assertIn(f'{STAGING_ORIGIN}/api/auth/email-confirm/', message.body)
        self.assertFalse(author.groups.filter(name=EMAIL_VERIFIED_GROUP).exists())

    def test_valid_link_requeues_only_this_authors_published_annotation(self):
        author = User.objects.create_user(username='stage-author', email='stage-author@example.test')
        other = User.objects.create_user(username='other-author', email='other-author@example.test')
        key = 'answer-that-looked-right-essay-1-annotations'
        events = []
        for user in (author, other):
            comment = Comment.objects.create(author=user, content_key=key, body='Approved annotation',
                                             status=Comment.Status.PUBLISHED)
            event = AnnotationForumEvent.objects.get(key=f'post:{comment.pk}')
            event.attempts = 15
            event.error = 'website_author_unavailable'
            event.finished_at = event.publication_started_at = timezone.now()
            event.save(update_fields=['attempts', 'error', 'finished_at', 'publication_started_at'])
            events.append(event)
        own, independent = events
        original_marker = own.publication_started_at
        original_version = own.version
        self.client.get('/api/auth/email-confirm/?token=invalid')
        own.refresh_from_db()
        self.assertEqual(own.attempts, 15)
        link = urlparse(_verification_link(author))
        self.client.get(f'{link.path}?{link.query}')
        self.client.get(f'{link.path}?{link.query}')
        own.refresh_from_db()
        independent.refresh_from_db()
        self.assertEqual(own.publication_started_at, original_marker)
        self.assertIsNone(own.finished_at)
        self.assertEqual(own.version, original_version + 1)
        self.assertEqual(independent.attempts, 15)
        self.assertTrue(author.groups.filter(name=EMAIL_VERIFIED_GROUP).exists())
        self.assertFalse(other.groups.filter(name=EMAIL_VERIFIED_GROUP).exists())


class CoreMemberHashProvisionTests(TestCase):
    def test_existing_registered_user_is_promoted_without_plaintext_email_argument(self):
        user = User.objects.create_user(
            username='video.owner@gravitas.test',
            email='video.owner@gravitas.test',
            password='A-secure-password-123!',
            first_name='Registered User',
        )
        mail.outbox.clear()
        digest = hashlib.sha256(user.email.lower().encode('utf-8')).hexdigest()
        stdout = StringIO()

        call_command(
            'provision_core_member_by_email_hash',
            email_sha256=digest,
            name='Ahmad',
            role='member',
            send_verification=True,
            stdout=stdout,
        )

        user.refresh_from_db()
        core = WorkspaceProfile.objects.get(purpose=WorkspaceProfile.Purpose.CORE).workspace
        membership = WorkspaceMembership.objects.get(workspace=core, user=user)
        self.assertEqual(user.first_name, 'Ahmad')
        self.assertTrue(user.is_active)
        self.assertEqual(membership.role, WorkspaceMembership.Role.MEMBER)
        self.assertIn(f'user_id={user.pk}', stdout.getvalue())
        self.assertNotIn(user.email, stdout.getvalue())
        self.assertEqual(len(mail.outbox), 1)
        self.assertFalse(Group.objects.filter(name=EMAIL_VERIFIED_GROUP, user=user).exists())
