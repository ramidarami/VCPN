"""Portable examples of an output that spans two versions of state."""
import json
import unittest

from vcpn import core, state_transition, strategy_trial


NODE=dict(id='refresh',file='task.py',symbol='refresh',depends=['extend'],
          goal='Return a record whose status describes the current reading.',tests=['tests.test_public.Check'])
PLAN={'nodes':[dict(id='extend',file='inputs.py',symbol='extend',goal='Update the reading.'),NODE]}
DATA={'plan':PLAN,'nodes':{'extend':{'status':'DONE'},'refresh':{'status':'PENDING'}},'name':'Fixture'}
BASE={'inputs.py':b'def extend(reading):\n    return reading+1, 0\n',
      'task.py':b'from inputs import extend\n\ndef refresh(item):\n    pass\n'}
SOURCE={**BASE,'task.py':b'''from inputs import extend

def refresh(item):
    status = item['status']
    reading, other = extend(item['reading'])
    return {'reading':reading,'status':status}
'''}


def receipt(source, facts=()):
    return dict(revision=core.revision(source),outcome='SEMANTIC',facts=list(facts),
                checks={'methods':{'tests.test_public.Check.test_current':'F',
                                   'tests.test_public.Check.test_input':'P'},'subtests':{}},development=[])


class StateTransitionTests(unittest.TestCase):
    def setUp(self):
        self.path=dict(event='return_path',line=4,branch=None,executed=[2,3,4],source_key=1)
        self.calls=dict(event='call_boundaries',executed=[2,3,4],calls=[[0,3,['int'],'tuple',['int','int']]])

    def test_only_later_observed_call_can_explain_a_stale_sibling(self):
        draft=strategy_trial.Draft(SOURCE,receipt(SOURCE,(self.path,self.calls)))
        witness=state_transition.observe(DATA,NODE,draft)
        self.assertEqual(witness.field,'status')
        self.assertEqual(witness.siblings,('reading',))
        self.assertEqual(witness.prior_line,2)
        self.assertEqual(witness.later_line,3)
        mismatched={**self.calls,'executed':[1,2,3,4]}
        other=strategy_trial.Draft(SOURCE,receipt(SOURCE,(self.path,mismatched)))
        self.assertIsNone(state_transition.observe(DATA,NODE,other))

    def test_if_focus_repeats_the_draft_rebuild_from_committed_source(self):
        first=strategy_trial.Draft(SOURCE,receipt(SOURCE,(self.path,self.calls)))
        requests=[]
        def send(prompt,event):
            requests.append(prompt)
            return json.dumps({'body':"    status = item['status']\n    reading, other = extend(item['reading'])\n    return {'reading':reading,'status':status}\n"})
        final,events=strategy_trial.repair(DATA,NODE,BASE,first,'D',send,lambda src: self.fail('duplicate draft'))
        self.assertIsNone(final)
        self.assertEqual([e['route'] for e in events],['reconcile_transition','rebuild_transition'])
        self.assertEqual([e['outcome'] for e in events],['NO_CHANGE','NO_CHANGE'])
        self.assertIn('The failing check reads',requests[0])
        self.assertIn('Applicable public contract',requests[0])
        self.assertIn('previous verified draft',requests[1])
        self.assertNotIn('status = item',requests[1])
