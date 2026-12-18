"""Exercise public transition contracts with standard-library operations only."""
import json
import operator
import unittest

from vcpn import core, contracts, properties
from vcpn._test_script import OBSERVATION_SCRIPT

SOURCE={'updates.py':b'def commit(state, delta):\n    pass\n'}
BASE=dict(file='updates.py',symbol='commit',goal='Apply a change.',id='commit',
          tests=['tests.test_public.Case.test_commit'])
RULE=dict(kind='state_sequence',relation='stable',field='token',
          args=[dict(token='SAMPLE_SECRET'),dict(token='next')],steps=[[{}],[{}]])


class StateSequence(unittest.TestCase):
    def test_identical_first_step_and_different_follow_up(self):
        self.assertTrue(properties.check_relation(operator.or_,RULE))
        changed=dict(RULE, steps=[[{}],[dict(token='previous')]])
        self.assertFalse(properties.check_relation(operator.or_,changed))
        self.assertTrue(properties.check_relation(operator.or_,dict(changed,relation='eventual_change')))
        self.assertFalse(properties.check_relation(operator.or_,dict(changed,relation='eventual_return')))
        end=dict(changed,relation='eventual_return',steps=[[{}],[RULE['args'][0]]])
        self.assertTrue(properties.check_relation(operator.or_,end))

    def test_mutation_does_not_rewrite_baseline_or_launder_missing_fields(self):
        rule=dict(RULE,steps=[[{'token':'other'}],[{'token':'next'}]])
        saved=json.dumps(rule)
        self.assertFalse(properties.check_relation(operator.ior,rule))
        self.assertEqual(saved,json.dumps(rule))
        self.assertFalse(properties.check_relation(operator.ior,dict(rule,relation='eventual_return')))
        self.assertFalse(properties.check_relation(operator.or_,dict(RULE,args=[{},{}])))

    def test_no_arguments_in_summary_or_repair_feedback(self):
        node=dict(BASE,properties=[RULE])
        plan={'nodes':[node]}
        core.validate_plan(plan,SOURCE)
        probes=list(properties.probes([node]))
        compile(properties.instrument(OBSERVATION_SCRIPT,probes),'<guest>','exec')
        feedback=contracts.feedback(plan,dict(methods={probes[0][0]:'F'}))
        self.assertIn('consecutive calls',feedback[0])
        self.assertNotIn('SAMPLE_SECRET',str(feedback)+contracts.guidance(node))

    def test_no_implicit_default_and_bad_plans_rejected(self):
        self.assertEqual(list(properties.probes([BASE])),[])
        for wrong in (dict(steps=[]),dict(expected=True),dict(relation='pass'),dict(field='unknown'),
                      dict(steps=[[]]),dict(steps=[[{},{}]]),dict(field='a[0]'),dict(args=[0,{}])):
            with self.subTest(wrong=wrong), self.assertRaises(core.VCPNError):
                core.validate_plan({'nodes':[dict(BASE,properties=[dict(RULE,**wrong)])]},SOURCE)

    def test_missing_sequence_blocks_completion(self):
        selector=BASE['tests'][0]
        class Receipt:
            def __call__(self,src,selectors,full):
                self.last_revision=core.revision(src)
                self.last_checks=dict(methods={selector:'P'},subtests={})
                self.last_selections={selector:[selector]}
                return True, 'PASS', 'fixture'
        verifier=contracts.ProjectVerifier(Receipt(),[dict(BASE,properties=[RULE])])
        ok,kind,_=verifier(SOURCE,[selector])
        self.assertFalse(ok)
        self.assertEqual(kind,'INFRA')

