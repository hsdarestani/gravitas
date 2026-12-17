from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from core.models import TopicEssayPublication
from core.topic_essay_render import render_essay
from core.topic_essay_sync import sync_publications


class Command(BaseCommand):
    help = 'Poll canonical Nextcloud essay Markdown and figure assets, then version valid changes.'

    def add_arguments(self, parser):
        parser.add_argument('--limit', type=int, default=100)
        parser.add_argument('--require-path', default='')
        parser.add_argument('--require-phrase', default='')
        parser.add_argument('--require-asset-figures', type=int, default=None)

    def handle(self, *args, **options):
        result = sync_publications(limit=options['limit'])
        self.stdout.write(str(result))
        if result['failed']:
            raise CommandError(
                f"{result['failed']} essay synchronization operation(s) failed; last valid publications retained."
            )

        required_path = options['require_path']
        if required_path:
            publication = TopicEssayPublication.objects.filter(
                project_id=settings.TOPIC_01_RESEARCH_PROJECT_ID,
                source_path=required_path,
            ).first()
            if not publication:
                raise CommandError('Required essay publication binding was not found.')
            phrase = options['require_phrase']
            if phrase and phrase not in publication.markdown:
                raise CommandError('Required updated Markdown phrase is not present in the published snapshot.')
            if options['require_asset_figures'] is not None:
                _title, rendered = render_essay(publication.markdown, f'essay-{publication.depth}')
                count = rendered.count('ta-essay-figure--asset')
                if count != options['require_asset_figures']:
                    raise CommandError(
                        f"Expected {options['require_asset_figures']} rendered figure(s); found {count}."
                    )
                if 'ta-figure-unavailable' in rendered:
                    raise CommandError('One or more figure assets did not render.')
                for name in (publication.asset_manifest or {}):
                    media_name = (publication.asset_manifest[name] or {}).get('media_name')
                    if media_name and not (settings.TOPIC_MEDIA_ROOT / media_name).is_file():
                        raise CommandError(f'Missing published figure media: {media_name}')
        self.stdout.write(
            f"topic_essay_sync_checked={result['checked']} "
            f"updated={result['updated']} unchanged={result['unchanged']} failed={result['failed']}"
        )
