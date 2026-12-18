"""Synthetic validator receipts exercise repair routing without a model."""
import json
import unittest

from vcpn import core, strategy_trial


NODE={'id':'one','file':'task.py','symbol':'build','goal':'Return a detached normalized item.',
      'tests':['tests.test_public.Check'],'depends':[]}
DATA={'name':'Fixture','plan':{'nodes':[NODE]},'nodes':{'one':{'status':'PENDING'}}}
BASE={'task.py':b'def build(item):\n    pass\n'}
FIRST={'task.py':b'def build(item):\n    return HOLD_MARKER\n'}


def receipt(src,marks):
    return dict(revision=core.revision(src),outcome='PASS' if set(marks)=={'P'} else 'SEMANTIC',
                checks={'methods':{f'tests.test_public.Check.test_{i}':v for i,v in enumerate(marks)},
                        'subtests':{}},development=[])


def text(value):
    return json.dumps({'body':'    return '+str(value)+'\n'})


class StrategyTrialTests(unittest.TestCase):
    def test_changes_strategy_on_first_failure_and_keeps_regression_floor(self):
        first=strategy_trial.Draft(FIRST,receipt(FIRST,'PF'))
        for arm in ('A','D'):
            prompts=[]
            def request(prompt,event):
                prompts.append((prompt,event))
                return text(1 if len(prompts)==1 else 2)
            def verify(src):
                return receipt(src,'FP' if b'return 1' in src['task.py'] else 'PP')
            accepted,events=strategy_trial.repair(DATA,NODE,BASE,first,arm,request,verify)
            self.assertEqual([r['outcome'] for r in events],['REGRESSION','PASS'])
            self.assertIsNotNone(accepted)
            self.assertEqual(len(prompts),2)
            self.assertIn('HOLD_MARKER',prompts[1][0])
            self.assertEqual(prompts[1][1]['retained_revision'],first.receipt['revision'])
            if arm=='A':
                self.assertIn('HOLD_MARKER',prompts[0][0])
                self.assertEqual(events[0]['route'],'ordinary_retry')
            else:
                self.assertNotIn('HOLD_MARKER',prompts[0][0])
                self.assertEqual([r['route'] for r in events],['new_implementation','focused_edit'])

    def test_duplicate_is_not_verified_and_next_attempt_survives(self):
        first=strategy_trial.Draft(FIRST,receipt(FIRST,'PF'))
        calls=[]
        def request(prompt,event):
            return text('HOLD_MARKER' if event['attempt']==1 else 3)
        def verify(src):
            calls.append(src)
            return receipt(src,'PP')
        accepted,events=strategy_trial.repair(DATA,NODE,BASE,first,'D',request,verify)
        self.assertEqual([r['outcome'] for r in events],['NO_CHANGE','PASS'])
        self.assertEqual(len(calls),1)
        self.assertIsNotNone(accepted)

    def test_rejects_an_unbound_receipt(self):
        with self.assertRaises(core.VCPNError):
            strategy_trial.Draft(FIRST,receipt(BASE,'PF'))
