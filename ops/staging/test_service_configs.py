from pathlib import Path
import unittest

from shared_service_inventory import assess, NETWORK, SHARED, STAGE, TUTOR


class SharedServiceTests(unittest.TestCase):
    def setUp(self):
        self.row = {'Name': '/' + STAGE,
                    'Config': {'Labels': {'graviquest.scope': 'staging-forum'},
                               'Env': ['DISCOURSE_HOSTNAME=forum-staging.graviquest.com']},
                    'NetworkSettings': {'Networks': {NETWORK: {}}},
                    'Mounts': [{'Source': SHARED, 'Destination': '/shared', 'Type': 'bind'}]}

    def test_isolated_launchers_removed(self):
        for name in ('discourse.py', 'ingress.conf', 'tutor.sh', 'install-isolated-discourse.sh'):
            self.assertFalse((Path(__file__).with_name('services') / name).exists())

    def test_rejects_production_hostname_and_unknown_mount(self):
        self.assertTrue(assess([self.row])['forum_candidate'])
        self.row['Config']['Env'] = ['DISCOURSE_HOSTNAME=forum.graviquest.com']
        self.assertFalse(assess([self.row])['forum_candidate'])
        self.row['Config']['Env'] = ['DISCOURSE_HOSTNAME=forum-staging.graviquest.com']
        self.row['Mounts'].append({'Source': '/var/discourse', 'Destination': '/extra', 'Type': 'bind'})
        self.assertFalse(assess([self.row])['forum_candidate'])

    def test_all_consumers_including_stopped_containers_count(self):
        peer = {'Name': '/other', 'Config': {'Labels': {'com.docker.compose.project': TUTOR}},
                'NetworkSettings': {'Networks': {}}, 'Mounts': [{'Source': '/var/lib/graviquest-staging'}]}
        report = assess([self.row, peer])
        self.assertEqual(report['duplicate_tutor_candidates'], ['/other'])
        self.assertFalse(report['forum_candidate'])
        peer['Mounts'] = []
        peer['NetworkSettings']['Networks'][NETWORK] = {}
        self.assertFalse(assess([self.row, peer])['forum_candidate'])

    def test_incident_retry_is_exact_and_requires_verified_actor(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        services = Path(__file__).with_name('services')
        probe = (services / 'check-annotation-forum.py').read_text()
        block = probe[probe.index('    if not mapping:'):probe.index('    deadline =')]
        event = dict(pk=117, kind='post', finished_at=True, attempts=15, error='website_author_unavailable',
                     publication_started_at=None, lease_until=None, payload={'id': 11})
        api, call = Mock(), Mock()
        context = dict(mapping=None, item=SimpleNamespace(pk=11, author_id=5), api=api,
                       call_command=call, origin='https://staging.graviquest.com')
        import textwrap
        for changes in ({'kind': 'reaction'}, {'pk': 118}, {'attempts': 14}, {'error': 'forum_permission_denied'},
                        {'publication_started_at': True}, {'lease_until': True}, {'payload': {'id': 22}}, {}):
            api.actor.return_value = 'gq_staging_bridge' if changes else 'other'
            with self.assertRaises(SystemExit):
                exec(textwrap.dedent(block), dict(context, event=SimpleNamespace(**(event | changes))))
            call.assert_not_called()
        api.actor.return_value = 'gq_staging_bridge'
        exec(textwrap.dedent(block), dict(context, event=SimpleNamespace(**event)))
        call.assert_called_once_with('process_annotation_forum', retry_event=117, expected_origin=context['origin'])

    def test_scoped_config_cannot_expand_or_inject_credentials(self):
        import runpy
        scope = runpy.run_path(str(Path(__file__).with_name('install-shared-scope.py')))
        k,h,c = (scope[name] for name in ('KEY','HOOK','CATEGORIES'))
        data = {k:'a'*48,h:'b'*48,c:'2/essay=81'}
        scope['validate'](data)
        for override in ({k:''}, {h:'a'*48}, {h:'c'*32+'\nEXTRA=1'}, {c:'2/essay=81 2/discussion=82'},
                         {c:'3/essay=81'}, {'GRAVITAS_DISCOURSE_CONNECT_SECRET':'forbidden'}):
            with self.assertRaises(SystemExit):
                scope['validate']({**data,**override})
