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
    def validate(self, legacy=False, change=None):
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
            return subprocess.run([sys.executable, '-I', '-', str(path)], text=True,
                                  input=GUARD, capture_output=True)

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
