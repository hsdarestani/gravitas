import base64
import hashlib
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase, override_settings
from django.contrib.auth import get_user_model

from .models import ResearchProject, TopicEssayPublication, Workspace
from .topic_essay_figures import prepare_asset_markdown, validate_jpeg
from .topic_essay_render import render_essay
from .topic_essay_sync import sync_publications


WIDE = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 520 100" class="gq-fig"><style>.bad{display:none}</style><rect class="gq-bg" width="520" height="100"/><text x="2" y="20">Wide</text></svg>'
NARROW = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 140" class="gq-fig"><rect class="gq-bg" width="320" height="140"/><text x="2" y="20">Narrow</text></svg>'


class TopicEssayAssetPreparationTests(SimpleTestCase):
    def test_svg_variants_are_refreshed_from_source_and_render_accessibly(self):
        source = """![](<figures/example.svg>)

::: figure id=example src=figures/example.svg narrow=figures/example.narrow.svg
**Figure 1. Example.**
Caption text.
Alt: Accessible diagram
Asset-Wide: stale-data
Asset-Narrow: stale-data
:::
"""
        assets = {
            'figures/example.svg': (WIDE, '"wide-1"'),
            'figures/example.narrow.svg': (NARROW, '"narrow-1"'),
        }
        prepared, manifest, media, count = prepare_asset_markdown(source, assets.__getitem__)
        self.assertEqual(count, 1)
        self.assertEqual(set(manifest), set(assets))
        self.assertEqual(media, {})
        self.assertNotIn('stale-data', prepared)
        self.assertIn(base64.b64encode(WIDE).decode(), prepared)
        self.assertEqual(manifest['figures/example.svg']['sha256'], hashlib.sha256(WIDE).hexdigest())
        _title, rendered = render_essay(prepared, 'essay-overview')
        self.assertEqual(rendered.count('<svg'), 2)
        self.assertEqual(rendered.count('aria-label="Accessible diagram"'), 2)
        self.assertIn('Figure 1. Example.', rendered)
        self.assertNotIn('<style', rendered)
        self.assertNotIn('Asset-Wide:', rendered)

    def test_missing_or_unsafe_responsive_asset_fails_closed(self):
        source = """::: figure id=example src=figures/example.svg narrow=figures/example.narrow.svg
Alt: Diagram
:::
"""
        def missing(name):
            if name.endswith('example.svg'):
                return WIDE, '"etag"'
            raise ValueError('missing')
        with self.assertRaises(ValueError):
            prepare_asset_markdown(source, missing)
        unsafe = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10" onload="alert(1)"/>'
        with self.assertRaises(ValueError):
            prepare_asset_markdown(source, lambda name: (unsafe if name.endswith('example.svg') else NARROW, '"etag"'))

    def test_jpeg_is_bounded_and_validated(self):
        valid = bytes.fromhex('ffd8ffc0000b080001000101011100ffd9')
        validate_jpeg(valid)
        with self.assertRaises(ValueError):
            validate_jpeg(b'not-a-jpeg')


class TopicEssaySyncIsolationTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(username='essay-sync-owner', password='unused')
        workspace = Workspace.objects.create(name='Essay sync test', kind=Workspace.Kind.PERSONAL, owner=user)
        self.staging = ResearchProject.objects.create(pk=17, workspace=workspace, owner=user, title='Staging')
        self.production = ResearchProject.objects.create(pk=213, workspace=workspace, owner=user, title='Production')
        TopicEssayPublication.objects.create(
            depth='overview', project=self.staging,
            source_path='02_Working/Research/notes/Challenges_of_AI_in_Research/staging.md',
            source_etag='"stage-1"', markdown='# staging',
        )
        TopicEssayPublication.objects.create(
            depth='deep', project=self.production,
            source_path='02_Working/Research/notes/Challenges_of_AI_in_Research/production.md',
            source_etag='"prod-1"', markdown='# production',
        )

    @override_settings(TOPIC_01_RESEARCH_PROJECT_ID=17)
    def test_staging_worker_never_reads_production_project_publications(self):
        with patch('core.topic_essay_sync.sync_publication', return_value={'changed': False}) as sync_one:
            result = sync_publications()
        self.assertEqual(result['checked'], 1)
        sync_one.assert_called_once()
        publication_id = sync_one.call_args.args[0]
        self.assertEqual(TopicEssayPublication.objects.get(pk=publication_id).project_id, 17)

    @override_settings(TOPIC_01_RESEARCH_PROJECT_ID=213)
    def test_production_worker_never_reads_staging_project_publications(self):
        with patch('core.topic_essay_sync.sync_publication', return_value={'changed': False}) as sync_one:
            result = sync_publications()
        self.assertEqual(result['checked'], 1)
        sync_one.assert_called_once()
        publication_id = sync_one.call_args.args[0]
        self.assertEqual(TopicEssayPublication.objects.get(pk=publication_id).project_id, 213)
