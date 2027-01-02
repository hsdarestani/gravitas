"""Simulate protected Nextcloud logout maintenance without host credentials or network."""
import json
import runpy
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

activate = runpy.run_path(str(Path(__file__).with_name('activate-logout.py')))['activate']
module = activate.__globals__
SHA = 'a' * 40


class ActivationTest(unittest.TestCase):
    def setUp(self):
        self.provider = (False, '', '')
        self.env = Mock()
        self.env.read_bytes.return_value = b'OTHER=preserve\n'
        self.env.stat.return_value.st_uid = 0
        self.env.stat.return_value.st_mode = 0o100640
        self.env.is_symlink.return_value = False
        marker = Mock()
        marker.read_text.return_value = SHA
        self.writes = []
        self.ready = True
        self.changes = []
        self.enabled = 'true'
        self.cloud = module['CLOUD']
        self.issuer = module['ISSUER']
        self.target = module['TARGET']
        self.fail_update = False
        self.stage = False
        fake = patch.dict(module, ENV=self.env, MARKER=marker, get=self.fetch, occ=self.occ,
                          install_env=self.install, run=Mock(return_value='/opt/gravitas-backend'),
                          Path=Mock())
        fake.start()
        self.addCleanup(fake.stop)

    def install(self, data, group):
        self.writes.append(data)
        self.env.read_bytes.return_value = data

    def fetch(self, url):
        if url == self.cloud + '/status.php':
            return dict(installed=True, maintenance=False)
        if url == self.issuer + '/.well-known/openid-configuration':
            return dict(issuer=self.issuer, end_session_endpoint=self.target[1],
                        backchannel_logout_session_supported=self.ready)
        self.assertEqual(url, 'https://graviquest.com/api/health/')
        return dict(status='ok', database='ok')

    def occ(self, *args):
        if args[0] == 'config:system:get':
            return self.enabled
        if '--help' in args:
            return '--send-id-token-hint --endsessionendpointuri --postlogouturi'
        self.assertEqual(args[:2], ('user_oidc:provider', 'gravitas'))
        if '--output=json' in args:
            return json.dumps(dict(identifier='gravitas', clientId='gravitas-nextcloud-staging'
                                   if self.stage else 'gravitas-nextcloud',
                                   discoveryEndpoint=self.issuer + '/.well-known/openid-configuration',
                                   settings=dict(sendIdTokenHint=self.provider[0]),
                                   endSessionEndpoint=self.provider[1], postLogoutUri=self.provider[2]))
        self.provider = (args[2].endswith('=1'), args[3].split('=', 1)[1], args[4].split('=', 1)[1])
        self.changes.append(self.provider)
        if self.fail_update and self.provider == self.target:
            raise RuntimeError('interrupted')

    def test_exact_release(self):
        activate(SHA)
        self.assertEqual(self.provider, self.target)
        self.assertEqual(self.writes, [b'OTHER=preserve\nGQ_PRODUCTION_NEXTCLOUD_OIDC_LOGOUT_ENABLED=1\n'])

    def test_reject_stale_deployment(self):
        with self.assertRaises(RuntimeError):
            activate('b' * 40)
        self.assertFalse(self.writes)

    def test_reject_staging_or_custom_provider(self):
        self.stage = True
        with self.assertRaises(RuntimeError):
            activate(SHA)
        self.stage = False
        self.provider = (False, 'https://foreign.example', '')
        with self.assertRaises(RuntimeError):
            activate(SHA)
        self.assertFalse(self.writes)

    def test_keep_explicit_opt_out(self):
        self.enabled = 'false'
        with self.assertRaises(RuntimeError):
            activate(SHA)
        self.assertFalse(self.writes)

    def test_discovery_rollback(self):
        self.ready = False
        with self.assertRaises(RuntimeError):
            activate(SHA)
        self.assertEqual(self.writes[-1], b'OTHER=preserve\n')
        self.assertFalse(self.changes)

    def test_partial_provider_update_rollback(self):
        self.fail_update = True
        with self.assertRaisesRegex(RuntimeError, 'interrupted'):
            activate(SHA)
        self.assertEqual(self.writes[-1], b'OTHER=preserve\n')
        self.assertEqual(self.changes, [self.target, (False, '', '')])
