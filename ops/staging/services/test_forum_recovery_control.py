"""Verify the forum-only patch to the currently reviewed staging renderers."""
import importlib.util
import json
import shutil
import sys
import subprocess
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
    def test_branding_boundary(self):
        script=(ROOT/"forum-recovery.sh").read_text().split("<<'PYBRAND'\n",1)[1].split("\nPYBRAND",1)[0]
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"brand").mkdir()
            def check(url, field="logo"):
                (root/"manifest.json").write_text(json.dumps({"branding":{field:url}}))
                return subprocess.run([sys.executable,"-I","-O","-c",script,tmp],
                                      capture_output=True,text=True,env={"PATH":tmp})
            for url,reason in [
                ("//storage.invalid/private.png","network_path"),
                ("https://storage.invalid/private.png","authority"),
                ("https://private@graviquest.com/logo.svg","authority"),
                ("https://graviquest.com:443/private.png","authority"),
                ("/logo.svg?private","query_or_fragment"),
                ("/logo.svg#private","query_or_fragment"),
                ("/../private.png","path"),("/private.key","extension"),
                ("http://graviquest.com/private.png","scheme")]:
                result=check(url)
                self.assertNotEqual(result.returncode,0)
                self.assertEqual(result.stderr.strip(),"branding field=logo rejected="+reason)
            self.assertEqual(check("/x.svg","private").stderr.strip(),"branding: unknown field")
            curl=root/"curl"
            curl.write_text("""#!/bin/sh
set -eu
test "$1" = -q
while test "$1" != --output; do shift; done
printf abc > "$2"
printf '200 image/svg+xml'
""")
            curl.chmod(0o700)
            base="https://graviquest.com/graviquest-uploads/original/1X/"
            for url in ("/uploads/logo.svg",base+"a9993e364706816aba3e25717850c26c9cd0d89d.svg"):
                result=check(url)
                self.assertEqual(result.returncode,0,result.stderr)
            self.assertIn("upload_mismatch",check(base+"0"*40+".svg").stderr)

    def test_manifest_boundary(self):
        script=(ROOT/"forum-recovery.sh").read_text().split("checkpoint=validate_export_manifest",1)[1].split("<<'PY'\n",1)[1].split("\nPY\n",1)[0]
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            data=dict.fromkeys("categories topics settings group_settings navigation schemes theme_topics".split(),[{}])
            data["branding"]={}
            def check():
                (root/"manifest.json").write_text(json.dumps(data))
                return subprocess.run([sys.executable,"-I","-O","-c",script,tmp],capture_output=True,text=True)
            self.assertEqual(check().returncode,0)
            for name in (".env.local","data.KEY","x.sql","theme.scss"):
                f=root/name
                f.write_text('client_secret = "'+'x'*32+'"')
                result=check()
                self.assertNotEqual(result.returncode,0)
                self.assertNotIn("x"*32,result.stderr)
                f.unlink()
            data["topics"]=[]
            self.assertIn("invalid topics",check().stderr)
            data["unexpected"]=True
            self.assertIn("invalid schema",check().stderr)

    def test_stdin_administrative_transport(self):
        # Exercise the actual encoded tar/stdin bridge with a harmless
        # fixture, not a mocked quoting expression or a remote login.
        with tempfile.TemporaryDirectory() as bundle:
            path=Path(bundle)
            for name in ("forum-parity.rb","forum-recovery-control-public_pages.py","forum-recovery-control-site_config.py"):
                (path/name).write_text(name)
            (path/"forum-recovery.sh").write_text(
                'set -eu\nfor f in forum-parity.rb forum-recovery-control-public_pages.py forum-recovery-control-site_config.py; do test "$(cat "$(dirname "$0")/$f")" = "$f"; done\nprintf "args:%s:%s:%s:%s\\n" "$1" "$2" "$3" "$4"\n')
            payload=subprocess.check_output(["bash","-c",'source "$1"; forum_recovery_payload "$2"',"test",str(ROOT/"forum-recovery-ssh.sh"),bundle])
            args=["prepare","51795842679","a"*40,"b"*40]
            result=subprocess.run(["bash","-s","--",*args],input=payload,capture_output=True,check=True)
            self.assertIn(b"forum administrative SSH reached",result.stdout)
            self.assertIn(b"forum reviewed bundle unpacked",result.stdout)
            self.assertIn(("args:"+":".join(args)).encode(),result.stdout)
            (path/"forum-recovery.sh").write_text("exit 7\n")
            payload=subprocess.check_output(["bash","-c",'source "$1"; forum_recovery_payload "$2"',"test",str(ROOT/"forum-recovery-ssh.sh"),bundle])
            result=subprocess.run(["bash","-s","--",*args],input=payload,capture_output=True)
            self.assertEqual(result.returncode,7)
            self.assertIn(b"forum remote wrapper failed at line",result.stderr)

    def test_smtp_profile_stays_in_private_remote_stdin_transport(self):
        with tempfile.TemporaryDirectory() as bundle:
            path = Path(bundle)
            for name in ('forum-parity.rb', 'forum-recovery-control-public_pages.py', 'forum-recovery-control-site_config.py'):
                (path / name).touch()
            profile = path / 'test-profile.json'
            value = {'password': "fake-only\n$(false)'", 'recipients': ['f' * 64]}
            profile.write_text(json.dumps(value))
            (path / 'forum-recovery.sh').write_text(
                'p="$(dirname "$0")/forum-smtp.json"\ntest "$(stat -c %a "$p")" = 600\n'
                'python3 -c \'import json,sys; assert json.load(open(sys.argv[1]))["recipients"] == ["f"*64]\' "$p"\n')
            payload = subprocess.check_output(['bash', '-c', 'source "$1"; forum_recovery_payload "$2" "$3"',
                                               'test', str(ROOT / 'forum-recovery-ssh.sh'), bundle, str(profile)])
            result = subprocess.run(['bash', '-s', '--', 'finalize', '51799461961', 'a' * 40, 'b' * 40],
                                    input=payload, capture_output=True, check=True)
            self.assertNotIn(b'fake-only', payload)
            self.assertNotIn(b'fake-only', result.stdout + result.stderr)

    @unittest.skipUnless(shutil.which('ruby'), 'Ruby is checked in Platform CI')
    def test_native_link_uses_local_topic_and_category_ids(self):
        ruby = (ROOT / 'forum-parity.rb').read_text()
        rewrite = ruby.split('def rewrite_web(text)', 1)[1].split('\ndef assert_source_text', 1)[0]
        remap = ruby.split('  remap = lambda do |raw|', 1)[1].split('\n  category_specs.each', 1)[0]
        setup = '''
STAGE = "https://forum-staging.graviquest.com"
WEB = "https://staging.graviquest.com"
Node = Struct.new(:slug, :id, :parent_category)
categories = {6 => Node.new("research", 15), 8 => Node.new("essays", 24, Node.new("research", 15))}
topics = {21 => Node.new("research-question", 48)}
'''
        sample = ('<a href="https://forum.graviquest.com/c/research/6?sort=recent">A</a> '
                  '[/c/research/essays/8](/t/research-question/21/2) '
                  'https://other.invalid/c/research/6 https://graviquest.com/topics.html')
        result = subprocess.check_output(['ruby', '-e', setup + 'def rewrite_web(text)' + rewrite
                                          + 'remap = lambda do |raw|' + remap + '\nputs remap.call(ARGV.first)', sample], text=True)
        self.assertIn('https://forum-staging.graviquest.com/c/research/15?sort=recent', result)
        self.assertIn('https://forum-staging.graviquest.com/c/research/essays/24]', result)
        self.assertIn('https://forum-staging.graviquest.com/t/research-question/48/2', result)
        self.assertIn('https://other.invalid/c/research/6', result)
        self.assertIn('https://staging.graviquest.com/topics.html', result)

    def test_failure_recovery_does_not_repeat_forum_guard(self):
        script=(ROOT/"forum-recovery.sh").read_text()
        self.assertLess(script.index('if [[ "$mode" == failed ]]'),script.index("checkpoint=native_container_isolation"))
        self.assertLess(script.index("checkpoint=previous_failed_run_checkpoint"),script.index("checkpoint=stage_backup"))
        self.assertLess(script.index('verify_archives "$store"'),script.index('touch "$store/ready"'))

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
