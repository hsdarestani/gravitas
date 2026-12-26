"""Regression checks for the protected, single-candidate Staging preparation."""
from hashlib import sha256
from pathlib import Path
import subprocess
import unittest

from importlib.util import module_from_spec, spec_from_file_location

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / 'prepare-essay-cover-790.sh'
WORKFLOW = HERE.parents[1] / '.github/workflows/staging-workspace-v2-preparation.yml'
BASE = '1ed3b49c13d556732c50f9e5ce47cca652e1b678'
TIP = '2903795371f217b07803324a16de196d0158bd0f'


class CoverPreparationTests(unittest.TestCase):
    def test_only_exact_candidate_reaches_identity_check(self):
        prefix = SCRIPT.read_text().split('test "$(id -u)"', 1)[0]
        for base, tip, valid in ((BASE, TIP, True), ('a'*40, TIP, False), (BASE, 'b'*40, False)):
            result = subprocess.run(['bash', '-s', '--', '12', base, tip], input=prefix,
                                    text=True, capture_output=True)
            self.assertEqual(result.returncode == 0, valid)

    def test_owner_gate_and_digest_pins(self):
        spec = spec_from_file_location('workflow_audit', HERE / 'audit-workflows.py')
        audit = module_from_spec(spec)
        spec.loader.exec_module(audit)
        body = WORKFLOW.read_text()
        for filename in (WORKFLOW, SCRIPT):
            path = filename.relative_to(HERE.parents[1]).as_posix()
            self.assertEqual(audit.REVIEWED_STAGING_FILES[path], sha256(filename.read_bytes()).hexdigest())
        self.assertIn(sha256(SCRIPT.read_bytes()).hexdigest(), body)
        self.assertLess(body.index('id: owner_attestation'), body.index('Back up Staging and prepare only'))
        self.assertLess(body.index('Back up Staging and prepare only'), body.index('renew one staging QA window'))

    def test_verified_backup_precedes_migration(self):
        body = SCRIPT.read_text()
        compile(body.split("<<'PY'\n", 1)[1].split('\nPY\n', 1)[0], str(SCRIPT), 'exec')
        sequence = ['phase=slot', 'phase=database-target', 'result=$(schema plan)',
                    'pg_dump ', 'pg_restore --exit-on-error', 'sha256sum -c SHA256SUMS',
                    '  schema apply', 'schema verify |']
        offsets = [body.index(text) for text in sequence]
        self.assertEqual(offsets, sorted(offsets))
