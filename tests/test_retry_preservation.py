"""Exercise ordinary retry dispatch with synthetic model and verification receipts."""
import unittest
import test_contract_repair as fixtures
from test_navigation_candidate import Model, Fake
from vcpn import core


class InterruptedProbe(Fake):
    def __init__(self, failure):
        first = {'event':'exception','type':'NameError','line':2,'operation':'missing math'}
        super().__init__([(False,'PF',first), (False,'PF',''), (True,'PP','')])
        self.failure = failure
        self.calls = 0

    def __call__(self, source, tests, full):
        self.calls += 1
        if self.calls == 2:
            if b'import math' not in source['main.py']:
                raise AssertionError('expected a speculative import repair')
            if self.failure == 'unchanged':
                return False,'INFRA','transport unavailable before clearing earlier observations'
            self.last_revision = self.last_checks = None
            self.last_facts = ['DO_NOT_ATTACH']
            if self.failure == 'error':
                raise core.VCPNError('no receipt')
            if self.failure == 'timeout':
                raise TimeoutError('probe timeout')
            return False,'INFRA','no verification receipt'
        return super().__call__(source, tests, full)


class RetryPreservation(unittest.TestCase):
    state = fixtures.ContractRepair.state

    def test_probe_infra_does_not_spend_either_retry(self):
        for failure in ('infra', 'error', 'timeout', 'unchanged'):
            with self.subTest(failure=failure):
                state = self.state()
                model = Model(['    return math.ceil(a)', '    return a', '    return b'])
                probe = InterruptedProbe(failure)
                self.assertTrue(core.run(state, model, verifier=probe, navigator=True,
                                         verified_repair=True, repair_policy='guarded'))
                rows = state.events()
                abstained = [e for e in rows if e['kind']=='VERIFIED_REPAIR_ABSTAINED'
                             and e['reason']=='infra']
                self.assertEqual([e['remaining_attempts'] for e in abstained], [2])
                self.assertEqual([e['failure_kind'] for e in rows if e['kind']=='CHECK_FAILED'],
                                 ['SEMANTIC', 'SEMANTIC'])
                self.assertEqual(probe.calls, 4)
                self.assertIsNone(probe.trace_target)
                self.assertEqual(state.get()['calls'], 3)
                self.assertEqual(state.get()['nodes']['pair']['status'], 'DONE')
                self.assertIn('math.ceil(a)', model.prompts[1])
                self.assertNotIn('import math', model.prompts[1])
                self.assertNotIn('DO_NOT_ATTACH', core.canon([rows, model.prompts]))
                self.assertFalse(any(e['kind']=='VERIFIED_REPAIR_ACCEPTED' for e in rows))

    def test_primary_infra_remains_a_hard_stop(self):
        class PrimaryFailure:
            def __call__(self, *args):
                return False, 'INFRA', 'no verification receipt'

        state = self.state()
        before = state.snapshot()
        self.assertFalse(core.run(state, Model(['    return a']), navigator=True,
                                  verifier=PrimaryFailure(), verified_repair=True, repair_policy='guarded'))
        self.assertEqual(state.get()['nodes']['pair']['last_failure_kind'], 'INFRA')
        self.assertEqual(state.get()['calls'], 1)
        self.assertEqual(state.snapshot(), before)

    def test_rejected_pass_does_not_poison_floor_or_consume_next_request(self):
        for policy in ('guarded', 'shadow', None):
            with self.subTest(policy=policy):
                state = self.state()
                observations = []
                def bodies():
                    yield '    return a'
                    yield '    return b'
                    observations.append(state.get()['nodes']['pair'])
                    yield '    return c'
                model = Model(bodies())
                verifier = Fake([(False,'PF',''), (True,'P',''), (True,'PP','')])
                options = dict(navigator=True, verified_repair=True, repair_policy=policy, verifier=verifier)
                self.assertTrue(core.run(state, model, **options))
                held, = observations
                self.assertEqual(held['last_failure_kind'], 'REGRESSION')
                self.assertEqual(held['repair_contract']['checks'],
                                 {'methods':{fixtures.SELECTOR:'F'}, 'subtests':{'a':'P','b':'F'}})
                self.assertIn('return a',held['partial_candidate']['content'])
                self.assertEqual(len(model.prompts), 3)
                self.assertNotEqual(model.prompts[1], model.prompts[2])
                self.assertIn('was discarded', model.prompts[2])
                self.assertIn('return a', model.prompts[2])
                self.assertNotIn('return b', model.prompts[2])
                self.assertNotIn('PRIVATE_ASSERTION_TEXT', model.prompts[2])
                self.assertIn(b'return c', state.snapshot()['main.py'])
                self.assertFalse(any(e['kind']=='DUPLICATE_PREVENTED' for e in state.events()))

    def test_two_distinct_rejections_do_not_suppress_remaining_attempt(self):
        state = self.state()
        model = Model(['    return a', '    return b', '    return c', '    return a+b'])
        verifier = Fake([(False,'PF',''), (True,'P',''), (True,'P',''), (True,'PP','')])
        self.assertTrue(core.run(state, model, navigator=True, verified_repair=True,
                                 repair_policy='guarded', verifier=verifier, max_attempts=4))
        self.assertEqual(len(set(model.prompts)),4)
        self.assertEqual(state.get()['calls'],4)
        self.assertIn(b'return a+b',state.snapshot()['main.py'])
