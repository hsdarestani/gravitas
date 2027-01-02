import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import delivery as d


ADDRESS = 'owner+1@example.test'
MAIL = dict(EMAIL_BACKEND=d.BACKEND, EMAIL_HOST='smtp.strato.de', EMAIL_PORT=465,
            EMAIL_HOST_USER='mail@example.test', EMAIL_HOST_PASSWORD='synthetic-private-value',
            DEFAULT_FROM_EMAIL='Example <mail@example.test>', EMAIL_USE_SSL=True, EMAIL_USE_TLS=False)
LOG = 'time id ** ' + ADDRESS + ' R=dnslookup: 550-5.7.26 unauthenticated SPF DKIM private-text'
FLAGS = {k: k in ('pending', 'prior_login', 'password', 'smtp', 'local_relay')
         for k in d.USER_FLAGS | d.BASE_FLAGS}
ORIGINAL = json.dumps({'services': {'lms': {
    'environment': {'DJANGO_SETTINGS_MODULE': 'gq_lms_settings', 'PYTHONPATH': '/openedx/gq-identity'},
    'volumes': ['/etc/gravitas/edx-identity:/openedx/gq-identity:ro']}}}).encode()


class DeliveryTests(unittest.TestCase):
    def test_exact_status_and_address(self):
        logs = '\n'.join([LOG, LOG.replace('owner', 'otherowner'), LOG.replace('**', '=>'),
                          LOG.replace(ADDRESS, 'unknown@test') + ' ' + ADDRESS])
        self.assertEqual(d.rejection(logs, ADDRESS), ('550', '5.7.26', ['spf', 'dkim', 'unauthenticated']))
        self.assertIsNone(d.rejection(logs.split('\n', 1)[1], ADDRESS))
        self.assertEqual(d.rejection('x ** <OWNER+1@example.test>: 550 5.7.25 PTR failure', ADDRESS),
                         ('550', '5.7.25', ['reverse_dns']))

    def test_unknown_or_later_unrelated_refusal_blocks_change(self):
        for suffix in ('no reply', '550 5.1.1 user unknown', '550 5.7.1 policy'):
            with self.assertRaises(d.Stop):
                d.permitted('inactive', FLAGS, d.rejection(LOG + '\nx ** ' + ADDRESS + ' ' + suffix, ADDRESS))

    def test_gate_requires_exact_checkpoint(self):
        event = d.rejection(LOG, ADDRESS)
        d.permitted('inactive', FLAGS, event)
        for key in ('activated', 'privileged', 'linked', 'other_binding', 'mail_password', 'pending',
                    'authenticated_mail', 'prior_login', 'password', 'smtp', 'local_relay', 'same_account'):
            with self.subTest(key=key), self.assertRaises(d.Stop):
                d.permitted('inactive', {**FLAGS, key: not FLAGS[key]}, event)
        for state in ('ambiguous', 'missing', 'privileged', 'password', 'external'):
            with self.assertRaises(d.Stop):
                d.permitted(state, FLAGS, event)

    def test_validate_core(self):
        self.assertEqual(d.mail_settings(MAIL)['DEFAULT_FROM_EMAIL'], MAIL['EMAIL_HOST_USER'])
        for bad in [dict(EMAIL_HOST_PASSWORD=''), dict(EMAIL_USE_SSL=False), dict(EMAIL_USE_TLS=True),
                    dict(DEFAULT_FROM_EMAIL='unapproved@example.test'), dict(EMAIL_HOST='untrusted.test')]:
            with self.assertRaises(d.Stop):
                d.mail_settings({**MAIL, **bad})

    def test_inspection_is_read_only_and_redacted(self):
        out = io.StringIO()
        with patch.object(d, 'query', return_value=(ADDRESS, MAIL)), \
             patch.object(d, 'learner', return_value=('inactive', FLAGS)), \
             patch.object(d, 'container', return_value='a'*12), patch.object(d, 'run', return_value=LOG), \
             patch.object(d, 'install') as install, patch.object(d, 'probe') as probe, \
             contextlib.redirect_stdout(out):
            d.main('inspect-lms-owner')
            install.assert_not_called()
            probe.assert_not_called()
        self.assertIn('5.7.26', out.getvalue())
        for secret in (ADDRESS, MAIL['EMAIL_HOST_PASSWORD'], MAIL['EMAIL_HOST_USER'], 'private-text'):
            self.assertNotIn(secret, out.getvalue())

    def test_no_secret_in_override(self):
        proposal = d.proposed(ORIGINAL, {'lms': '/openedx/gq-identity', 'lms-worker': ''})
        self.assertNotIn(MAIL['EMAIL_HOST_PASSWORD'].encode(), proposal)
        services = json.loads(proposal)['services']
        self.assertEqual(set(services), set(d.MODULES))
        self.assertIn('/openedx/gq-identity', services['lms']['environment']['PYTHONPATH'])
        self.assertEqual(services['lms']['volumes'][0], json.loads(ORIGINAL)['services']['lms']['volumes'][0])
        with self.assertRaises(d.Stop):
            d.proposed(ORIGINAL.replace(b'gq_lms_settings', b'other'), {})

    def test_activation_and_rollback(self):
        for fail in (True, False):
            with self.subTest(fail=fail), tempfile.TemporaryDirectory() as tmp, contextlib.ExitStack() as stack:
                path = Path(tmp) / 'override'
                path.write_bytes(ORIGINAL)
                path.chmod(0o600)
                folder = Path(tmp) / 'mail'
                def command(*args):
                    if 'printvalue' in args:
                        return d.PROJECT
                    if 'inspect' in args:
                        return json.dumps(['DJANGO_SETTINGS_MODULE=' + d.MODULES[args[-1]]])
                    if 'id' in args:
                        return '1000'
                    if 'config' in args:
                        rendered = json.loads(path.read_bytes())
                        for spec in rendered['services'].values():
                            spec['volumes'] = [dict(target=d.TARGET, source=str(folder/'settings'), read_only=True)]
                        return json.dumps(rendered)
                    self.fail('unexpected command')
                def probe(service, mail, installed):
                    if installed and fail and service == 'lms-worker':
                        raise d.Stop('abort')
                for k, v in [('MAIL', folder), ('OVERRIDE', path), ('run', command), ('probe', probe),
                             ('container', lambda name: name), ('shell', lambda *args: True), ('healthy', lambda: None)]:
                    stack.enter_context(patch.object(d, k, v))
                stack.enter_context(patch.object(d.os, 'fchown'))
                stack.enter_context(patch.object(d, 'trusted_override', return_value=True))
                update = stack.enter_context(patch.object(d, 'update'))
                stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
                if fail:
                    with self.assertRaises(d.Stop):
                        d.install(d.mail_settings(MAIL))
                    self.assertEqual(path.read_bytes(), ORIGINAL)
                    self.assertFalse(folder.exists())
                    self.assertEqual(update.call_count, 2)
                else:
                    d.install(d.mail_settings(MAIL))
                    self.assertEqual(update.call_count, 1)
                    self.assertEqual((folder/'settings/mail.json').stat().st_mode & 0o777, 0o400)
                    self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                    for module in (folder/'settings').glob('*.py'):
                        compile(module.read_text(), 'settings', 'exec')

    def test_embedded_python(self):
        for script in (d.OWNER, d.LEARNER, d.PROBE):
            compile(script, 'check', 'exec')
        self.assertNotIn('sendmail', d.PROBE)
        self.assertNotIn('.rcpt(', d.PROBE)
        self.assertNotIn('.save(', d.LEARNER)
