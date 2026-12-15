"""Protect production Nginx routing against static-only release misclassification."""
import unittest
from unittest.mock import patch

from release_scope import FORUM_BOOKMARK_THEME_DELTA, classify


class ReleaseScopeTests(unittest.TestCase):
    def test_nginx_deploy_changes_require_server_bootstrap(self):
        self.assertEqual(classify(['.github/workflows/deploy.yml']), 'stateful')
        self.assertEqual(
            classify(['.github/workflows/deploy.yml', 'assets/site.css']),
            'stateful',
        )

    def test_regular_static_changes_still_skip_bootstrap(self):
        self.assertEqual(classify(['assets/site.css']), 'static')

    def test_only_exact_forum_theme_transitions_skip_the_website_bootstrap(self):
        for path, (before, after) in FORUM_BOOKMARK_THEME_DELTA.items():
            with self.subTest(path=path):
                self.assertEqual(classify([path]), 'stateful')
                with patch('release_scope.subprocess.check_output', side_effect=[before, after]):
                    self.assertEqual(classify([path, 'assets/site.js'], 'base', 'head'), 'static')
                with patch('release_scope.subprocess.check_output', side_effect=[before, 'other']):
                    self.assertEqual(classify([path, 'assets/site.js'], 'base', 'head'), 'stateful')


if __name__ == '__main__':
    unittest.main()
