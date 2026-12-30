"""Run the actual isolated validator embedded in the protected installer."""
import io
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
BRIDGE = HERE.parents[1] / 'nextcloud' / 'gravitascanonical'
GUARD = (HERE / 'activate-ideas.sh').read_text().split("<<'BRIDGE'\n", 1)[1].split('\nBRIDGE\n', 1)[0]


class BridgeGuardTests(unittest.TestCase):
    def validate(self, legacy=False, change=None, pr='890'):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'bridge.tar'
            with tarfile.open(path, 'w') as archive:
                for file in BRIDGE.rglob('*'):
                    name = './' + file.relative_to(BRIDGE).as_posix()
                    if legacy and not (name.startswith('./appinfo/') or name.startswith('./lib/Controller/')):
                        continue
                    archive.add(file, arcname=name, recursive=False)
                if change:
                    info = tarfile.TarInfo(change)
                    if change == './lib/Listener':
                        info.type = tarfile.SYMTYPE
                        info.linkname = 'elsewhere'
                    archive.addfile(info, io.BytesIO())
            return subprocess.run([sys.executable, '-I', '-', str(path), pr], text=True,
                                  input=GUARD, capture_output=True)

    def test_rebind_only_accepts_the_deployed_listener(self):
        activated = (BRIDGE / 'lib/Listener/StudioIdeaNoteEventListener.php').exists()
        for pr in ('908', '912', '920', '932', '939'):
            self.assertNotEqual(self.validate(legacy=True, pr=pr).returncode, 0)
            self.assertEqual(self.validate(pr=pr).returncode == 0, activated)

    def test_only_the_pinned_revision_receipt_pairs_are_accepted(self):
        source = (HERE / 'activate-ideas.sh').read_text()
        pins = source.split('case "$revision" in', 1)[1].split('esac', 1)[0]
        script = 'revision=$1\ncase "$revision" in' + pins + 'esac\necho "$pr $ci"'
        for revision, expected in (
            ('881b369f555bf1e07d7d08067c1afd82f3d266c5', '890 52246155276'),
            ('ad6ff2c8a4f6a09cfc0ab65d683d1b6bdb3d2784', '908 52509593936'),
            ('d32892b3dffba0b22765ed07630efdbd4f0ba7cd', '912 52576413317'),
            ('1e8ff95dc78db88abacaa3532ee5958561f1a931', '920 52634327914'),
            ('dd8acc9f277cf56b1cca9a356fa7151bff877dd8', '932 52701315859'),
            ('91cfd8904d4ab579751d7962e6379e6b3d1a6d91', '939 52792379510'),
            ('4e5b73ff85f462097115dfe4bf3570fae76ba17e', ''),
            ('0a39b17c15e99ae887097a3da6dce9f444a72700', ''),
            ('a' * 40, ''), ('ad6ff2c8', ''),
        ):
            with self.subTest(revision=revision):
                result = subprocess.run(['bash','-ec',script,'test',revision], capture_output=True, text=True)
                self.assertEqual(result.returncode == 0, bool(expected))
                self.assertEqual(result.stdout.strip(), expected)

    def test_exact_pre_listener_and_main(self):
        current = '881b369f55' if (BRIDGE / 'lib/Listener/StudioIdeaNoteEventListener.php').exists() else 'ef97668d62'
        for legacy, commit in ((True, 'a6a261c74f'), (False, current)):
            with self.subTest(commit=commit):
                result = self.validate(legacy)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(commit, result.stdout)

    def test_partial_or_ambiguous_upgrades_fail_closed(self):
        for path in ('./lib/Listener', '../outside', './extra.php',
                     './appinfo/info.xml', './lib/AppInfo/Application.php'):
            with self.subTest(path=path):
                self.assertNotEqual(self.validate(True, path).returncode, 0)
