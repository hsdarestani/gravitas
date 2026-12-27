import hashlib
import json
import logging
from os import environ
from pathlib import Path
from urllib.parse import quote

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core import signing
from django.core.mail import EmailMultiAlternatives
from django.core.mail.backends.smtp import EmailBackend
from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.http import HttpResponseRedirect, JsonResponse
from django.views.decorators.http import require_http_methods

User = get_user_model()
logger = logging.getLogger(__name__)

EMAIL_VERIFIED_GROUP = 'gravitas-email-verified'
EMAIL_VERIFICATION_SALT = 'gravitas-account-email-confirm-v1'
EMAIL_VERIFICATION_MAX_AGE = 60 * 60 * 48
STAGING_ORIGIN = 'https://staging.graviquest.com'


def is_email_verified(user):
    if not user or not getattr(user, 'pk', None):
        return False
    return user.groups.filter(name=EMAIL_VERIFIED_GROUP).exists()


def mark_email_verified(user):
    group, _ = Group.objects.get_or_create(name=EMAIL_VERIFIED_GROUP)
    user.groups.add(group)
    return True


def _verification_link(user):
    token = signing.dumps(
        {'uid': user.pk, 'email': (user.email or '').strip().lower()},
        salt=EMAIL_VERIFICATION_SALT,
        compress=True,
    )
    return f"{settings.PUBLIC_BASE_URL}/api/auth/email-confirm/?token={quote(token)}"


def send_account_verification(user):
    email = (user.email or '').strip().lower()
    if not email:
        raise ValueError('email_required')
    staging = settings.PUBLIC_BASE_URL == STAGING_ORIGIN
    sender = settings.DEFAULT_FROM_EMAIL
    connection = None
    if staging:
        # The isolated service receives this profile from systemd. Keep other
        # Staging mail on its existing backend and require an opted-in mailbox.
        directory = environ.get('CREDENTIALS_DIRECTORY')
        if not directory:
            return False
        try:
            profile = json.loads((Path(directory) / 'forum-smtp.json').read_text(encoding='utf-8'))
        except FileNotFoundError:
            return False
        address_sha256 = hashlib.sha256(email.encode()).hexdigest()
        if address_sha256 not in profile['recipients']:
            return False
        sender = profile['user']
        connection = EmailBackend(host='smtp.strato.de', port=465, use_ssl=True, use_tls=False,
                                  username=sender, password=profile['password'], timeout=20)
    link = _verification_link(user)
    text = (
        'Confirm your GraviQuest email address\n\n'
        'Click the link below within 48 hours to confirm your account email:\n'
        f'{link}\n\n'
        'If you did not create a GraviQuest account, you can ignore this email.'
    )
    html = (
        '<div style="margin:0;padding:32px 16px;background:#eef2f4;font-family:Arial,sans-serif;color:#15303d">'
        '<div style="max-width:560px;margin:0 auto;background:#ffffff;border-radius:18px;padding:32px;border:1px solid #d9e1e5">'
        '<div style="font-size:24px;font-weight:800;letter-spacing:.02em;margin-bottom:22px">GraviQuest</div>'
        '<h2 style="margin:0 0 12px;font-size:24px">Confirm your email address</h2>'
        '<p style="margin:0 0 22px;line-height:1.6;color:#52636c">One click confirms your account and protects your research workspace. This link is valid for 48 hours.</p>'
        f'<p style="margin:0 0 24px"><a href="{link}" style="display:inline-block;padding:12px 18px;border-radius:10px;background:#003049;color:#fff;text-decoration:none;font-weight:700">Confirm email address</a></p>'
        '<p style="margin:0;font-size:13px;line-height:1.6;color:#718089">If you did not create a GraviQuest account, you can safely ignore this message.</p>'
        '</div></div>'
    )
    message = EmailMultiAlternatives(
        subject='Confirm your GraviQuest Staging email' if staging else 'Confirm your GraviQuest email',
        body=text,
        from_email=sender,
        to=[email],
        connection=connection,
    )
    message.attach_alternative(html, 'text/html')
    try:
        return bool(message.send(fail_silently=False))
    except Exception:
        if staging:
            # SMTP responses can contain mailbox addresses. Keep them out of
            # logs, including the exception chain above the resend handler.
            raise RuntimeError('Staging confirmation delivery failed') from None
        raise


def _send_new_account_verification(user_id):
    try:
        user = User.objects.get(pk=user_id, is_active=True)
        if not user.email or is_email_verified(user):
            return
        send_account_verification(user)
    except Exception:
        logger.exception('Could not send account verification email for user_id=%s', user_id)


@receiver(post_save, sender=User, dispatch_uid='gravitas_account_verification_on_create')
def account_verification_on_create(sender, instance, created, **kwargs):
    if not created or not instance.is_active or not instance.email:
        return
    if getattr(instance, '_verification_handled', False):
        return
    # System/E2E identities and admin-created unusable-password invites have their
    # own setup flows. Normal public signup accounts get a real confirmation mail.
    if instance.is_superuser or instance.email.lower().endswith('@example.com'):
        return
    if not instance.has_usable_password():
        return
    transaction.on_commit(lambda: _send_new_account_verification(instance.pk))


@require_http_methods(['GET'])
@transaction.atomic
def account_email_confirm(request):
    token = request.GET.get('token', '')
    try:
        data = signing.loads(
            token,
            salt=EMAIL_VERIFICATION_SALT,
            max_age=EMAIL_VERIFICATION_MAX_AGE,
        )
        user = User.objects.select_for_update().get(pk=data.get('uid'), is_active=True)
        signed_email = str(data.get('email') or '').strip().lower()
        if not signed_email or signed_email != (user.email or '').strip().lower():
            raise User.DoesNotExist
    except (signing.BadSignature, signing.SignatureExpired, User.DoesNotExist, TypeError, ValueError):
        return HttpResponseRedirect(f'{settings.PUBLIC_BASE_URL}/account.html?email_verified=0')

    if not is_email_verified(user):
        mark_email_verified(user)
        if settings.PUBLIC_BASE_URL == STAGING_ORIGIN:
            from .annotation_forum import enabled, queue_comment
            from .annotation_forum_models import AnnotationForumPost
            from .models import Comment

            if enabled():
                # The durable queue retains publication markers and any
                # active lease when retrying after an identity is confirmed.
                comments = Comment.objects.filter(author=user, status=Comment.Status.PUBLISHED)
                mapped = AnnotationForumPost.objects.filter(comment_id__in=comments.values('pk')).values('comment_id')
                for comment in comments.exclude(pk__in=mapped).iterator():
                    queue_comment(comment)
    return HttpResponseRedirect(f'{settings.PUBLIC_BASE_URL}/account.html?email_verified=1')


@require_http_methods(['POST'])
def account_email_resend(request):
    user = request.user if request.user.is_authenticated else None
    if user is None:
        try:
            data = json.loads(request.body or '{}')
        except (json.JSONDecodeError, UnicodeDecodeError):
            data = {}
        email = str(data.get('email') or '').strip().lower()
        if email:
            candidate = User.objects.filter(email__iexact=email, is_active=True).first()
            if candidate is not None:
                profile = getattr(candidate, 'gravitas_community_profile', None)
                if profile is not None and profile.email_verification_required:
                    user = candidate

    # Signed-out callers always receive a generic success response so this
    # endpoint cannot be used to discover which email addresses have accounts.
    if user is None:
        return JsonResponse({'ok': True, 'pending_confirmation': True})
    anonymous_staging = not request.user.is_authenticated and settings.PUBLIC_BASE_URL == STAGING_ORIGIN
    if is_email_verified(user):
        if anonymous_staging:
            return JsonResponse({'ok': True, 'pending_confirmation': True})
        return JsonResponse({'ok': True, 'already_verified': True})
    try:
        sent = send_account_verification(user)
    except Exception:
        logger.exception('Could not resend account verification for user_id=%s', user.pk)
        if anonymous_staging:
            return JsonResponse({'ok': True, 'pending_confirmation': True})
        return JsonResponse({'ok': False, 'error': 'email_delivery_failed'}, status=502)
    if anonymous_staging:
        return JsonResponse({'ok': True, 'pending_confirmation': True})
    return JsonResponse({'ok': True, 'sent': sent, 'pending_confirmation': True})
