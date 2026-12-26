"""Verify the forum-only patch to the currently reviewed staging renderers."""
import importlib.util
import os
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
    @unittest.skipUnless(shutil.which("ruby"), "Ruby is checked in Platform CI")
    def test_native_brand_provenance(self):
        ruby=(ROOT/"forum-parity.rb").read_text()
        method=ruby[ruby.index("def public_brand"):ruby.index('if mode == "export"')]
        setup=r'''
PROD = "https://forum.graviquest.com"
Upload = Struct.new(:url, :sha1, :original_sha1, :secure)
def Upload.where(url:)
  raise "wrong lookup" unless url.include?($record.url)
  self
end
def Upload.limit(n)
  [$record]
end
class SiteSetting
  def self.enable_s3_uploads = true
end
class Discourse
  def self.store = self
  def self.absolute_base_url = "//graviquest-uploads.graviquest.com"
  def self.cdn_url(url) = url.sub(absolute_base_url, "https://graviquest.com/graviquest-uploads")
end
'''
        checks=r'''
seed = Upload.new("/images/discourse-logo-sketch-small.png", "_129430568242d1b7f853bb13ebea28b3f6af4e7", nil, false)
abort unless public_brand("logo_small", seed) == {"url"=>PROD+seed.url, "content_sha1"=>nil}
path = "/original/1X/25ae2cc5bce170e2a2387e8d0406ab5de731fc5f.svg"
$record = Upload.new(Discourse.absolute_base_url + path, "25ae2cc5bce170e2a2387e8d0406ab5de731fc5f", "4824c0c66b35d765b097302a6a40c31caffdf9d8", false)
[$record, "https:"+$record.url].each do |value|
  abort unless public_brand("logo", value) == {"url"=>"https://graviquest.com/graviquest-uploads"+path, "content_sha1"=>$record.original_sha1}
end
[[$record.url,true],[$record.url,nil],[$record.url+"?secret=hidden",false],
 ["//other.invalid"+path,false],["/images/../private.png",false],["/secure-uploads/private.png",false]].each do |url,secure|
  begin
    public_brand("logo",Upload.new(url,"a"*40,nil,secure))
    abort "unsafe locator accepted"
  rescue RuntimeError => e
    abort if e.message.include?("hidden") || e.message.include?(".invalid")
  end
end
'''
        result=subprocess.run(["ruby","-e",setup+method+checks],text=True,capture_output=True)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertIn("field=logo_small route=seed",result.stdout)
        self.assertNotIn("hidden",result.stdout+result.stderr)

    def test_branding_boundary(self):
        import hashlib
        script=(ROOT/"forum-recovery.sh").read_text().split("<<'PYBRAND'\n",1)[1].split("\nPYBRAND",1)[0]
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"brand").mkdir()
            def check(url, field="logo", digest=None):
                entry={"url":url,"content_sha1":digest}
                (root/"manifest.json").write_text(json.dumps({"branding":{field:entry}}))
                return subprocess.run([sys.executable,"-I","-O","-c",script,tmp],
                                      capture_output=True,text=True,env={"PATH":tmp})
            for url,reason in [
                ("//storage.invalid/private.png","network_path"),
                ("https://storage.invalid/private.png","authority"),
                ("https://private@graviquest.com/logo.svg","authority"),
                ("https://graviquest.com:443/private.png","authority"),
                ("/logo.svg?private","query_or_fragment"),
                ("/logo.svg#private","query_or_fragment"),
                ("/../private.png","path"),("/admin/private.png","route"),
                ("/uploads/default/original/1X/%2e%2e/private.png","path"),
                ("https://graviquest.com/graviquest-backups/original/1X/x.png","route"),
                ("http://graviquest.com/private.png","scheme")]:
                result=check(url)
                self.assertNotEqual(result.returncode,0)
                self.assertEqual(result.stderr.strip(),"branding field=logo rejected="+reason)
            self.assertEqual(check("/x.svg","private").stderr.strip(),"branding: unknown field")
            curl=root/"curl"
            curl.write_text(r"""#!/bin/sh
set -eu
test "$1" = -q
while test "$1" != --output; do shift; done
printf '\211PNG\r\n\032\nfixture' > "$2"
printf '200 image/png'
""")
            curl.chmod(0o700)
            base="https://graviquest.com/graviquest-uploads/original/1X/"
            digest=hashlib.sha1(b"\x89PNG\r\n\x1a\nfixture").hexdigest()
            for url in ("/uploads/default/original/1X/key.png",base+"a"*40+".png"):
                result=check(url,digest=digest)
                self.assertEqual(result.returncode,0,result.stderr)
                self.assertIn("verified=native_content",result.stdout)
                (root/"brand/logo.png").unlink()
            for url,reason in [
                (base+"b"*40+".png","upload_mismatch"),
                ("/images/discourse-logo-sketch-small.png","upload_mismatch"),
                (base+"25ae2cc5bce170e2a2387e8d0406ab5de731fc5f.svg","public_image_response"),
                (base+"unknown.svg","unreviewed_content"),
                ("/private.key","unsupported_extension")]:
                result=check(url,"logo_small","0"*40)
                self.assertEqual(result.returncode,0,result.stderr)
                self.assertEqual(json.loads((root/"branding-issues.json").read_text()),{"logo_small":reason})
                self.assertEqual(list((root/"brand").iterdir()),[])
            curl.write_text(curl.read_text().replace("200 image/png","302 image/png"))
            self.assertIn("public_image_response",check(base+"file.png",digest=digest).stdout)
            self.assertFalse((root/"brand/logo.png").exists())

    def test_shared_strato_profile_requires_actual_sender_and_allowlist(self):
        script=(ROOT/"forum-recovery-ssh.sh").read_text().split("<<'PY'\n",1)[1].split("\nPY\n",1)[0]
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"forum-smtp.json"
            def prepare(**env):
                subprocess.run([sys.executable,"-I","-c",script,tmp],env=env,check=True)
            prepare(SMTP_PASSWORD="test")
            self.assertFalse(path.exists())
            prepare(SMTP_PASSWORD="test",STAGE_OWNER_EMAIL="member@example.org")
            profile=json.loads(path.read_text())
            self.assertEqual(profile["user"],"")
            self.assertEqual(len(profile["recipients"]),1)
            self.assertNotIn("member@",path.read_text())
            self.assertNotIn("webmaster@",script)
            path.unlink()
            prepare(STAGE_OWNER_EMAIL="member@example.org")
            profile=json.loads(path.read_text())
            self.assertEqual(profile["user"],"")
            self.assertEqual(profile["password"],"")
            path.unlink()
            prepare(SMTP_PASSWORD="test",STAGE_OWNER_EMAIL="member@example.org",GQ_STAGING_SMTP_USER="other@example.org")
            self.assertFalse(path.exists())

    def test_manifest_boundary(self):
        script=(ROOT/"forum-recovery.sh").read_text().split("checkpoint=validate_export_manifest",1)[1].split("<<'PY'\n",1)[1].split("\nPY\n",1)[0]
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            data=dict.fromkeys("categories topics settings group_settings navigation schemes theme_topics".split(),[{}])
            data["branding"]={}
            data["reference_policy"]={"t":{},"c":{}}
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
data = {"reference_policy" => {"t" => {"9" => "excluded"}, "c" => {}}}
reference_issues = []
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

    @unittest.skipUnless(shutil.which("ruby"), "Ruby is checked in Platform CI")
    def test_native_link_exclusion_is_explicit_and_safe(self):
        ruby = (ROOT / "forum-parity.rb").read_text()
        rewrite = ruby.split('def rewrite_web(text)', 1)[1].split('\ndef assert_source_text', 1)[0]
        remap = ruby.split('  remap = lambda do |raw|', 1)[1].split('\n  category_specs.each', 1)[0]
        setup = '''
STAGE = "https://forum-staging.graviquest.com"
WEB = "https://staging.graviquest.com"
Node = Struct.new(:slug, :id, :parent_category)
categories = {}
topics = {}
data = {"reference_policy" => {"t" => {"9" => "excluded"}, "c" => {}}}
reference_issues = []
'''
        result = subprocess.check_output(['ruby', '-e', setup + 'def rewrite_web(text)' + rewrite
                                          + 'remap = lambda do |raw|' + remap + '\nputs remap.call(ARGV.first)',
                                          '<a href="https://forum.graviquest.com/t/private/9">Private</a>'], text=True)
        self.assertIn('https://forum-staging.graviquest.com/', result)
        self.assertNotIn('/t/private/9', result)

    @unittest.skipUnless(shutil.which("ruby"), "Ruby is checked in Platform CI")
    def test_native_link_missing_policy_is_recorded_as_unavailable(self):
        ruby = (ROOT / "forum-parity.rb").read_text()
        rewrite = ruby.split('def rewrite_web(text)', 1)[1].split('\ndef assert_source_text', 1)[0]
        remap = ruby.split('  remap = lambda do |raw|', 1)[1].split('\n  category_specs.each', 1)[0]
        setup = '''
STAGE = "https://forum-staging.graviquest.com"
WEB = "https://staging.graviquest.com"
Node = Struct.new(:slug, :id, :parent_category)
categories = {}
topics = {}
data = {"reference_policy" => {"t" => {}, "c" => {}}}
reference_issues = []
'''
        result = subprocess.check_output(['ruby', '-e', setup + 'def rewrite_web(text)' + rewrite
                                          + 'remap = lambda do |raw|' + remap
                                          + '\nputs remap.call(ARGV.first)\nputs reference_issues.inspect',
                                          '<a href="https://forum.graviquest.com/t/removed/9">Removed</a>'], text=True)
        self.assertIn('https://forum-staging.graviquest.com/', result)
        self.assertNotIn('/t/removed/9', result)
        self.assertIn('"reason"=>"unavailable"', result)

    def test_installed_isolated_homepage_and_preview_router(self):
        # The Actions checkout is shallow. Recreate #704's isolated variant
        # from the sole two-line notice change and verify the historical pin.
        import hashlib
        legacy=(ROOT.parent/"public_pages.py").read_text().replace(
            """    '<p>The Forum is shared with the live website. Only post tests in a designated test category.</p>'
    '<p><a href="/api/forum/resume/">Sign in to the shared Forum</a></p>'""",
            """    '<p>An isolated Discourse instance is required to test forum accounts, posts and moderation.</p>'""")
        self.assertEqual(hashlib.sha256(legacy.encode()).hexdigest(),
                         "a783e2bb14ae204eac754ac70a903cf6e0eae2a8c7cc8ae157b0ea39081d038f")
        script=(ROOT/"forum-recovery.sh").read_text()
        functions=script[script.index('review_forum_helpers() {'):script.index('checkpoint=runtime_inventory')]
        with tempfile.TemporaryDirectory() as tmp:
            lib=Path(tmp)
            page=lib/"public_pages.py"
            router=lib/"site_config.py"
            page.write_text(legacy)
            # Remove only the new forum hunk to reproduce the installed #790 operator.
            combined=(ROOT/"forum-recovery-control-site_config.py").read_text()
            previous=combined[:combined.index("        if name in ('forum',")] + combined[combined.index("        if name == 'about' and new_public_pages:"):]
            self.assertEqual(hashlib.sha256(previous.encode()).hexdigest(),
                             "d582e04d80893dd47b78289b6d6a3a77c6447f70a077a3b782552bad0f3c384c")
            router.write_text(previous)
            social=lib/"candidate/backend/core/social_metadata.py"
            social.parent.mkdir(parents=True)
            social.touch()
            page.chmod(0o644)
            router.chmod(0o644)
            (lib/"vhost").write_text('server {\n    server_name staging.graviquest.com;\n'
                                     '    root /previous;\n    location / { return 404; }\n}\n')
            def verify():
                return subprocess.run(['bash','-c','set -euo pipefail\n'+functions+'''
lib=$1
script_dir=$2
previous=/previous
candidate=$lib/candidate
store=$lib
review_forum_helpers
preview_forum_routes "$lib/vhost"
''','test',tmp,str(ROOT.resolve())],capture_output=True,text=True)
            result=verify()
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertIn("isolated forum routes",result.stdout)
            shutil.rmtree(lib/'route-check')
            social.unlink()
            self.assertIn("Missing or duplicated published Topic route", verify().stderr)
            shutil.rmtree(lib/'route-check')
            social.touch()
            page.write_text(legacy+'\n')
            self.assertIn("Unexpected installed public-page",verify().stderr)
            page.write_text(legacy)
            router.write_text(router.read_text()+'\n')
            self.assertIn("Unexpected installed site-config",verify().stderr)
            router.unlink()
            router.symlink_to(ROOT.parent/"site_config.py")
            self.assertIn("Unexpected staging helper metadata",verify().stderr)
            self.assertFalse((lib/'route-check').exists())

    def test_candidate_path_repairs_traversal_and_preserves_private_files(self):
        script=(ROOT/"forum-recovery.sh").read_text()
        helper=script[script.index("prepare_candidate_path() {"):script.index("runtime() {")]
        code='set -euo pipefail\numask 077\n'+helper+'''
root=$1
revision=$2
candidate=$root/releases/$revision/source
prepare_candidate_path
'''
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            revision='b'*40
            release=root/'releases'/revision
            source=release/'source'
            backend=source/'backend'
            backend.mkdir(parents=True)
            release.parent.chmod(0o755)
            private=release/'private'
            private.write_text("fixture")
            private.chmod(0o600)
            def run():
                return subprocess.run(['bash','-c',code,'test',tmp,revision],capture_output=True,text=True)
            for path in (release,source):
                path.chmod(0o700)
            for _ in range(2):
                result=run()
                self.assertEqual(result.returncode,0,result.stderr)
                for path in (release,source):
                    self.assertEqual(path.stat().st_mode & 0o777,0o711)
                self.assertEqual(private.stat().st_mode & 0o777,0o600)
            # Reproduce CHDIR without a privileged test runner by removing
            # even the fixture owner's search permission on the release.
            if os.geteuid() != 0:
                release.chmod(0o600)
                try:
                    with self.assertRaises(PermissionError):
                        subprocess.run(["/usr/bin/test","-d","."],cwd=backend,check=True)
                    self.assertEqual(run().returncode,0)
                    subprocess.run(["/usr/bin/test","-d","."],cwd=backend,check=True)
                finally:
                    release.chmod(0o700)
            backend.rmdir()
            backend.symlink_to(root,target_is_directory=True)
            self.assertNotEqual(run().returncode,0)
            backend.unlink()
            source.rmdir()
            source.symlink_to(root,target_is_directory=True)
            self.assertNotEqual(run().returncode,0)
            self.assertEqual(root.stat().st_mode & 0o777,0o700)
            source.unlink()
            release.chmod(0o777)
            self.assertNotEqual(run().returncode,0)
            release.chmod(0o700)
            private.unlink()
            release.rmdir()
            release.symlink_to(root,target_is_directory=True)
            self.assertNotEqual(run().returncode,0)
            release.unlink()
            self.assertEqual(run().returncode,0)
            self.assertEqual(release.stat().st_mode & 0o777,0o755)
            self.assertEqual(source.stat().st_mode & 0o777,0o755)
        self.assertLess(script.index('  prepare_candidate_path\n'),script.index('git -C "$candidate" init'))
        self.assertLess(script.index('checkpoint=candidate_backend_access'),script.index('checkpoint=candidate_django_configuration'))
        self.assertLess(script.index('checkpoint=candidate_django_configuration'),script.index('checkpoint=read_only_production_export'))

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
    def test_resume_only_route(self):
        script=(ROOT/'forum-recovery.sh').read_text()
        code=script.split("<<'PYRESUME'\n",1)[1].split("\nPYRESUME\n",1)[0]
        self.assertIn('BEGIN READ ONLY;',script)
        with tempfile.TemporaryDirectory() as tmp:
            src,dst=Path(tmp)/'before',Path(tmp)/'after'
            original='server {\n    server_name staging.graviquest.com;\n    root /previous;\n    location / { return 404; }\n}\n'
            base=site.render(original,'/previous','/new')
            def patch(body,ok=True):
                src.write_text(body)
                p=subprocess.run([sys.executable,'-c',code,src,dst],capture_output=True)
                self.assertEqual(p.returncode==0,ok,p.stderr)
                if ok:
                    result=dst.read_text()
                    self.assertEqual(result.count('location = /api/forum/resume/ {'),1)
                    self.assertIn('proxy_pass http://127.0.0.1:18000;',result)
                    self.assertEqual(site.render(result,'/new','/new'),result)
                    return result
            patched=patch(base)
            self.assertEqual(patched[patched.index(site.START):],base[base.index(site.START):])
            old='    location = /api/forum/resume/ { return 302 /workspace-v2; }\n'
            self.assertNotIn(old,patch(base.replace(site.START,old+site.START)))
            patch(base.replace(site.START,old+old+site.START),False)
            patch(base.replace('server_name staging.', 'server_name '),False)
            patch(base.replace(site.START,'    location = /api/forum/resume/ { deny all; }\n'+site.START),False)
            patch(base+base,False)

    def test_focused_repair_guards(self):
        script=(ROOT/'forum-recovery.sh').read_text()
        with tempfile.TemporaryDirectory() as folder:
            src, dst = Path(folder)/'src', Path(folder)/'dst'
            def run(label, ok):
                code=script.split("<<'"+label+"'\n",1)[1].split("\n"+label+"\n",1)[0]
                result=subprocess.run([sys.executable,'-c',code,src,dst],capture_output=True)
                self.assertEqual(result.returncode == 0,ok,result.stderr)
            src.write_text(json.dumps({'recipients':['a']}))
            for recipients, ok in [(['a'],False), (['b','c'],False), (['a','b'],True)]:
                dst.write_text(json.dumps({'recipients':recipients}))
                run('PYMAIL',ok)
            current=site.render('server {\n    server_name staging.graviquest.com;\n    root /previous;\n    location / { return 404; }\n}\n','/previous','/new')
            prior=current.replace('/forum.html { return 410;', '/forum.html { return 302 https://forum-staging.graviquest.com/;')
            for text in (prior,current):
                src.write_text(text)
                run('PYRETIRE',True)
                self.assertEqual(dst.read_text(),current)
            for text in (prior+prior,prior.replace('staging.graviquest.com','graviquest.com')):
                src.write_text(text)
                run('PYRETIRE',False)

    def test_forum_confirmation_prompt(self):
        old = "    if (history.replaceState) history.replaceState(null, '', which === 'up' ? '/signup' : (which === 'in' ? '/login' : '/login#reset'));"
        page = '<form id="p-in"></form><div id="auth-status"></div>\n' + old
        repaired = public.staging_html(page)
        self.assertIn("loginPath += '?forum_email_verification=required'", repaired)
        self.assertEqual(public.forum_confirmation_prompt(repaired), repaired)
        self.assertEqual(public.staging_html(old), old)
        with self.assertRaises(ValueError):
            public.forum_confirmation_prompt(page + old)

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
            self.assertIn('location = /forum.html { return 410; }',current)
            self.assertIn('proxy_pass http://127.0.0.1:18000;',current)
            self.assertEqual(site.render(current,release,'/previous'),site.render(original,'/previous','/previous'))
        with self.assertRaises(ValueError):
            site.render(original.replace('staging.graviquest.com','graviquest.com'),'/previous','/new')
if __name__=='__main__':unittest.main()
