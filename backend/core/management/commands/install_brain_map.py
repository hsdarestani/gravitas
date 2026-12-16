"""Validate the Brain Map bundle or publish it in an isolated environment."""
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from core.brain_map_install import bundle, install, isolated_staging


class Command(BaseCommand):
    help = 'Validate the Brain Map bundle or publish it in the isolated staging database.'

    def add_arguments(self, parser):
        parser.add_argument('--publish-staging', action='store_true')
        parser.add_argument('--local-preview', action='store_true',
                            help='Publish using the disposable test settings only.')

    def handle(self, *args, **options):
        staging = options['publish_staging']
        local = options['local_preview']
        if staging and not isolated_staging():
            raise CommandError('Staging publishing requires the isolated staging settings and database.')
        if local and settings.SETTINGS_MODULE != 'gravitas_backend.test_settings':
            raise CommandError('Local preview requires test settings.')
        if not (staging or local):
            bundle()
            self.stdout.write('Brain Map bundle validated.')
            return

        owner = get_user_model().objects.filter(is_superuser=True, is_active=True).order_by('pk').first()
        if owner is None:
            raise CommandError('An existing active Lab Studio administrator is required.')
        try:
            created = install(owner)
        except ValueError as exc:
            raise CommandError('Lab Studio rejected the Brain Map bundle.') from exc
        self.stdout.write('Brain Map published through Lab Studio.' if created else
                          'Brain Map already exists. Its Lab Studio revisions are preserved.')
