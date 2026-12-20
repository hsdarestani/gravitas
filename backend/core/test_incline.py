from copy import deepcopy
from django.test import SimpleTestCase
from .pulsar_runtime.demonstrations import execute, public_observation


class GuidedIncline(SimpleTestCase):
    def test_scoped_command_receipts(self):
        slug = 'inclined-plane'
        plan = self.client.get('/api/labs/inclined-plane/demonstration/').json()
        state = dict(slug=slug, origin=plan['settings'], settings=plan['settings'], index=0, focus='block',
                     revision=4, t=0, v=0, x=0, session=plan['session'], receipts=[])
        for i, cmd in enumerate(plan['steps'][0]['commands']):
            state['receipts'].append(dict(cmd, status='succeeded', state_revision=i+1,
                previous_state_revision=i, observed_state=dict(revision=i+1,x=0,v=0,t=0,running=False,
                focus='block',settings=state['settings'])))
        report = execute('lab.observe', slug, state)
        self.assertAlmostEqual(report['measurements']['weight'], 19.62)
        for key, value in [('command_id','0'*32),('session_id','stale'),('status','failed'),('state_revision',4)]:
            wrong=deepcopy(state)
            wrong['receipts'][0][key]=value
            self.assertIsNone(public_observation({'simulation':wrong},'/lab'))
        self.assertIsNone(public_observation({'simulation':state},'/topic'))
        state['receipts'].pop()
        self.assertIsNone(public_observation({'simulation':state},'/lab'))

    def test_invalid_friction_rejected(self):
        with self.assertRaises(ValueError):
            execute('lab.plan','inclined-plane',dict(settings=dict(angle=25, mass=2, gravity=9.81, static=.2, kinetic=.5)))
