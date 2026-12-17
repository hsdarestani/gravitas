import base64
import hashlib

from django.test import SimpleTestCase

from .topic_essay_figures import figure_dependencies, prepare_asset_markdown, validate_jpeg
from .topic_essay_render import render_essay


WIDE = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 520 100" class="gq-fig"><rect class="gq-bg" width="520" height="100"/><text x="2" y="20">Wide</text></svg>'
NARROW = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 140" class="gq-fig"><rect class="gq-bg" width="320" height="140"/><text x="2" y="20">Narrow</text></svg>'


class TopicEssayFigureAssetTests(SimpleTestCase):
    def test_responsive_svg_variants_are_embedded_and_accessible(self):
        source = """# Essay

::: figure id=chart src=figures/chart.svg narrow=figures/chart.narrow.svg
**Figure 1. Caption.**
Alt: Accessible chart
Asset-Wide: stale
Asset-Narrow: stale
:::
"""
        assets = {
            'figures/chart.svg': (WIDE, '"wide-1"', '101'),
            'figures/chart.narrow.svg': (NARROW, '"narrow-1"', '102'),
        }
        prepared, manifest, media, count = prepare_asset_markdown(source, assets.__getitem__)
        self.assertEqual(count, 1)
        self.assertEqual(media, {})
        self.assertEqual(set(manifest), set(assets))
        self.assertEqual(manifest['figures/chart.svg']['file_id'], '101')
        self.assertEqual(manifest['figures/chart.svg']['sha256'], hashlib.sha256(WIDE).hexdigest())
        self.assertNotIn('stale', prepared)
        self.assertIn(base64.b64encode(WIDE).decode(), prepared)
        self.assertEqual(
            figure_dependencies(source),
            {'figures/chart.svg', 'figures/chart.narrow.svg'},
        )
        _title, rendered = render_essay(prepared, 'essay-overview')
        self.assertEqual(rendered.count('<svg'), 2)
        self.assertEqual(rendered.count('aria-label="Accessible chart"'), 2)
        self.assertIn('Figure 1. Caption.', rendered)
        self.assertNotIn('<style', rendered)

    def test_missing_responsive_asset_fails_closed(self):
        source = """::: figure id=chart src=figures/chart.svg narrow=figures/chart.narrow.svg
Alt: Chart
:::
"""
        def missing(name):
            if name.endswith('chart.svg'):
                return WIDE, '"wide-1"', '101'
            raise FileNotFoundError(name)
        with self.assertRaises(FileNotFoundError):
            prepare_asset_markdown(source, missing)

    def test_active_svg_content_is_rejected(self):
        source = """::: figure id=chart src=figures/chart.svg narrow=figures/chart.narrow.svg
Alt: Chart
:::
"""
        unsafe = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10" onload="alert(1)"/>'
        with self.assertRaises(ValueError):
            prepare_asset_markdown(
                source,
                lambda name: (unsafe if name.endswith('chart.svg') else NARROW, '"etag"', '11'),
            )

    def test_jpeg_uses_the_same_content_address_for_storage_and_rendering(self):
        image = bytes.fromhex('ffd8ffc0000b080001000101011100ffd9')
        name = hashlib.sha256(image).hexdigest()[:32] + '.jpg'
        source = """# Essay

::: figure id=photo src=figures/photo.jpg
**Figure 1. Caption.**
Alt: An editorial photo
:::
"""
        prepared, manifest, media, count = prepare_asset_markdown(
            source, lambda _: (image, '"photo-1"', '103'),
        )
        self.assertEqual(count, 1)
        self.assertEqual(media, {name: image})
        self.assertEqual(manifest['figures/photo.jpg']['media_name'], name)
        _title, html = render_essay(prepared, 'essay-overview')
        self.assertIn(f'<img src="/api/content/media/{name}/"', html)
        self.assertNotIn('ta-figure-unavailable', html)

    def test_jpeg_validation_rejects_malformed_content(self):
        valid = bytes.fromhex('ffd8ffc0000b080001000101011100ffd9')
        validate_jpeg(valid)
        with self.assertRaises(ValueError):
            validate_jpeg(b'not-a-jpeg')
