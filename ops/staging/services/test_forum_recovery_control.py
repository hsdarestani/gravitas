"""Verify the forum-only patch to the currently reviewed staging renderers."""
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
ROOT=Path(__file__).parent
def load(name,file):
    spec=importlib.util.spec_from_file_location(name,ROOT/file)
    module=importlib.util.module_from_spec(spec)
    sys.modules[name]=module
    spec.loader.exec_module(module)
    return module
public=load("public_pages","forum-recovery-control-public_pages.py")
site=load("forum_recovery_site","forum-recovery-control-site_config.py")
class RecoveryTests(unittest.TestCase):
    def test_isolated_routes(self):
        text=public.staging_html('<html><head></head><body><a href="https://forum.graviquest.com/c/ai-in-research">Category</a><a href="https://forum.graviquest.com/t/discussion-is-ai-reliable-in-research/21">Discuss</a><a href="https://forum.graviquest.com/t/other/999">Other</a></body></html>')
        self.assertIn('https://forum-staging.graviquest.com/c/ai-in-research',text)
        self.assertIn('/api/forum/open/answer-that-looked-right/',text)
        self.assertNotIn('999',text)
        self.assertNotIn('https://forum.graviquest.com',text)
        self.assertIn("connect-src 'self' https://forum-staging.graviquest.com",text)
    def test_homepage_verifier_preserved(self):
        page=b'<html><head></head><body>test</body></html>'
        self.assertTrue(public.homepage_matches(page,page))
        self.assertTrue(public.homepage_matches(page,page.replace(b'</head>',public.INGRESS_HEAD,1)))
        self.assertFalse(public.homepage_matches(page,b'bad page'))
    def test_preview_routes_preserved_and_reversible(self):
        original='server {\n    server_name staging.graviquest.com;\n    root /previous;\n    location /api/ { proxy_pass http://127.0.0.1:18000; }\n    location / { return 404; }\n}\n'
        with tempfile.TemporaryDirectory() as release:
            previews=Path(release)/'assets/staging-previews'
            previews.mkdir(parents=True)
            for name in ('about','support'):(previews/(name+'.html')).touch()
            current=site.render(original,'/previous',release)
            self.assertIn('location = /support { alias ',current)
            self.assertIn('location = /about { alias ',current)
            self.assertIn('location = /forum.html { return 302 https://forum-staging.graviquest.com/; }',current)
            self.assertIn('proxy_pass http://127.0.0.1:18000;',current)
            self.assertEqual(site.render(current,release,'/previous'),site.render(original,'/previous','/previous'))
        with self.assertRaises(ValueError):
            site.render(original.replace('staging.graviquest.com','graviquest.com'),'/previous','/new')
if __name__=='__main__':unittest.main()
