from contextlib import nullcontext, redirect_stdout
from io import StringIO
import sys
from types import SimpleNamespace as Obj
from unittest import TestCase
from unittest.mock import Mock, patch

from package_callback import package
from ops.openedx.studio_callback import CALLBACK

OLD = 'https://studio.gravitasplus.com/complete/edx-oauth2/'


class DomainMigration(TestCase):
    def setUp(self):
        self.app = Obj(client_id='cms-sso', name='cms-sso', pk=4,
                       authorization_grant_type='authorization-code', client_type='confidential',
                       user=Obj(username='cms', is_active=True, has_usable_password=lambda: False),
                       redirect_uris=OLD, refresh_from_db=lambda: None)
        self.app.redirect_uri_allowed = lambda uri: uri.split('?')[0] in self.app.redirect_uris.split()
        self.manager = Mock()
        self.manager.select_for_update.return_value.get.return_value = self.app
        def save(redirect_uris):
            self.app.redirect_uris = redirect_uris
            return 1
        self.manager.filter.return_value.update.side_effect = save
        self.links = Mock()
        self.links.count.return_value = 1
        self.links.get.return_value.user.is_active = True

    def repair(self):
        # Exercise the same packaged host and inner LMS code, without Docker
        # or any credentials. Only the application and shell boundaries are mocked.
        ns = {'__name__': 'test_host'}
        exec(package(), ns)
        def execute(args, source=None):
            if args[1] == 'ps':
                return Obj(returncode=0, stdout='a'*12)
            if args[1] == 'logs':
                return Obj(returncode=0, stdout='', stderr='')
            self.assertEqual(args[1], 'exec')
            modules = {
                'django.conf': Obj(settings=Obj(LMS_ROOT_URL='https://learn.graviquest.com',
                                                SOCIAL_AUTH_OIDC_KEY='graviquest-openedx')),
                'django.db': Obj(transaction=Obj(atomic=nullcontext)),
                'oauth2_provider.models': Obj(Application=Obj(objects=self.manager)),
                'social_django.models': Obj(UserSocialAuth=Obj(objects=Obj(filter=lambda **kw: self.links))),
            }
            with patch.dict(sys.modules, modules), redirect_stdout(StringIO()) as output:
                exec(source, {})
            return Obj(returncode=0, stdout=output.getvalue())
        ns['execute'] = execute
        with redirect_stdout(StringIO()):
            ns['main']()

    def test_exact_cutover_and_repeat(self):
        self.repair()
        self.assertEqual(self.app.redirect_uris, OLD + ' ' + CALLBACK)
        self.manager.filter.assert_called_once_with(pk=4, redirect_uris=OLD)
        self.repair()
        self.manager.filter.return_value.update.assert_called_once()

    def test_unrelated_or_ambiguous_never_written(self):
        for value in ('', OLD + 'extra', OLD + '?a=1', OLD + ' ' + CALLBACK + 'other/',
                      OLD.replace('https:', 'http:'), OLD.replace('.com/', '.com.invalid/')):
            self.app.redirect_uris = value
            with self.assertRaises(SystemExit):
                self.repair()
        self.app.redirect_uris = OLD
        self.app.user.username = 'learner'
        with self.assertRaises(SystemExit):
            self.repair()
        self.app.user.username = 'cms'
        self.app.user.has_usable_password = lambda: True
        with self.assertRaises(SystemExit):
            self.repair()
        self.manager.filter.assert_not_called()

    def test_inactive_or_ambiguous_link_never_written(self):
        self.links.count.return_value = 2
        with self.assertRaisesRegex(ValueError, 'identity'):
            self.repair()
        self.manager.filter.assert_not_called()
