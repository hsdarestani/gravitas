from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from core.layer_admin_api import PULSAR_PERMISSIONS, set_pulsar_permissions
from core.layer_models import ActivityEvent


class Command(BaseCommand):
    help = 'Apply an operator-authorized, audited, one-time Pulsar grant to an existing Core manager.'

    def add_arguments(self, parser):
        parser.add_argument('--user-id', type=int, required=True)

    def handle(self, *args, **options):
        user_id = options['user_id']
        if ActivityEvent.objects.filter(action='pulsar.permissions_bootstrapped',
                                        object_type='user', object_id=str(user_id)).exists():
            self.stdout.write('Pulsar grant already processed; preserving current permissions.')
            return
        try:
            target = get_user_model().objects.get(pk=user_id)
            set_pulsar_permissions(target, dict.fromkeys(PULSAR_PERMISSIONS, True), bootstrap=True)
        except (get_user_model().DoesNotExist, ValueError) as exc:
            raise CommandError('Pulsar grant refused: target missing or ineligible.') from exc
        self.stdout.write(self.style.SUCCESS('One-time Pulsar grant processed and audited.'))
