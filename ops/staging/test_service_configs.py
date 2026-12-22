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
