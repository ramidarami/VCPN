"""Network-free dispatch, provenance and monotonicity checks."""
import unittest
import tempfile
from pathlib import Path
import test_contract_repair as fixtures
from test_navigation_candidate import Model, Fake
from vcpn import cli, core
from vcpn.verified_repair import exact_comparison

ADAPTIVE = dict(verified_repair=True, repair_policy='adaptive')
EXIT = {'event': 'return_path', 'line': 2, 'executed': [2], 'branch': None}
ERROR = dict(event='exception', type='NameError', line=2, previous_line=None,
             operation='missing math', operand_types=[])


class Adaptive(unittest.TestCase):
    def state(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        (root/'main.py').write_text(fixtures.HEAD+'    pass\n',encoding='utf8')
        state = core.State.init(root, {'nodes':[fixtures.NODE]},name='Probe')
        self.addCleanup(state.db.close)
        return state

    def drive(self, bodies, checks, *, control=False, attempts=3):
        state, model = self.state(), Model(bodies)
        mode = dict(mode='A', control_retries=True) if control else ADAPTIVE
        done = core.run(state, model, verifier=Fake(checks), navigator=True,
                        max_attempts=attempts, **mode)
        return done, model.prompts, state

    def test_first_two_packets_match_and_later_diagnosis_is_revision_bound(self):
        bodies = ['    return a', '    return b', '    return c']
        checks = [(False,'PF',EXIT),(False,'FP',fixtures.EXIT),(True,'PP','')]
        a, original, _ = self.drive(bodies, checks, control=True)
        d, prompts, state = self.drive(bodies, checks)
        self.assertTrue(a and d)
        self.assertEqual(original[:2], prompts[:2])
        self.assertNotEqual(original[2], prompts[2])
        self.assertIn('return a', prompts[2])
        self.assertNotIn('return b', prompts[2])
        self.assertIn('Failed return at line 2', prompts[2])
        self.assertIn('The return observation locates the outcome.', prompts[2])
        self.assertNotIn('first relevant path split', prompts[2])
        self.assertNotIn(fixtures.EXIT, prompts[2])
        self.assertNotIn('PRIVATE_', str(prompts))
        req = [e for e in state.events() if e['kind']=='REQUEST']
        self.assertEqual([r['strategy'] for r in req], ['initial','ordinary','repair'])
        self.assertEqual(req[1]['edit_revision'], req[2]['observation_revision'])
        self.assertEqual([r['grounded_facts'] for r in req], [0,0,1])

    def test_success_on_first_try_costs_no_retry(self):
        done, prompts, state = self.drive(['    return c'], [(True,'PP','')])
        self.assertTrue(done)
        self.assertEqual(len(prompts),1)
        self.assertFalse(any(e['kind']=='VERIFIED_REPAIR_TRIAL' for e in state.events()))

    def test_no_change_does_not_exhaust_diagnostic_slot(self):
        ok, prompts, _ = self.drive(['    return a','    return a','    return b'],
                                    [(False,'FF',EXIT),(True,'PP','')])
        self.assertTrue(ok)
        self.assertEqual(len(set(prompts)),3)
        self.assertIn('Failed return at line 2', prompts[-1])

    def test_header_logging_failure_keeps_the_unspent_attempt(self):
        def error(header):
            raise OSError('unwritable header log')
        state = self.state()
        model = Model(['    return a','    return b','    return c'])
        verifier = Fake([(False,'PF',EXIT),(False,'FP',EXIT),(True,'PP','')])
        with self.assertRaises(OSError):
            core.run(state,model,verifier=verifier,navigator=True,observe_header=error,**ADAPTIVE)
        self.assertEqual(state.get()['calls'],2)
        self.assertEqual(len([e for e in state.events() if e['kind']=='REQUEST']),2)
        self.assertTrue(core.run(state,model,verifier=verifier,navigator=True,**ADAPTIVE))
        self.assertEqual(len(model.prompts),3)

    def test_policy_label_does_not_confuse_profile_with_policy(self):
        from contextlib import redirect_stdout
        from io import StringIO
        state = self.state()
        self.assertTrue(core.run(state,Model(['    return c']),verifier=Fake([(True,'PP','')]),navigator=True))
        with redirect_stdout(StringIO()) as out:
            cli.display('hud',state)
        self.assertIn('Policy guided',out.getvalue())

    def test_stdout_boundary_keeps_the_markers_parseable(self):
        from vcpn._test_script import OBSERVATION_SCRIPT
        from vcpn.diagnostics import instrument
        traced=instrument(OBSERVATION_SCRIPT,('main.py','evaluate',set()))
        for script in (OBSERVATION_SCRIPT,traced):
            compile(script,'<verifier>','exec')
            self.assertLess(script.index('print(flush=True)'),script.index("print('VCPN_"))

    def test_multiple_invocations_do_not_blame_the_last_invocation(self):
        import ast
        from vcpn.diagnostics import TRACE
        tree = ast.parse(TRACE)
        names = {'observe_check'}
        definitions = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
        pending, passed, failed = [], [], []
        scope = dict(shadow=None, pending=pending, passed=passed, failed=failed)
        exec(compile(ast.Module(body=definitions, type_ignores=[]), '<trusted trace fixture>', 'exec'), scope)
        check = object()
        pending.extend(('first invocation', 'unrelated second invocation'))
        scope['observe_check'](check, True)
        self.assertEqual(failed, [])
        self.assertEqual(pending, [])
        pending.append('one invocation')
        scope['observe_check'](check, True)
        self.assertEqual(failed, [(id(check), 'one invocation')])

    def test_untrusted_evidence_never_enters_diagnosis(self):
        ok, prompts, _ = self.drive(['    return a','    return b','    return c'],
                                    [(False,'FF','PRIVATE_A'),(False,'PF','PRIVATE_B'),(True,'PP','')])
        self.assertTrue(ok)
        self.assertIn('return b', prompts[-1])
        self.assertNotIn('PRIVATE_', str(prompts))

    def test_infra_during_probe_does_not_poison_ordinary_retry_or_bound_evidence(self):
        class TimeoutProbe(Fake):
            def __call__(self,source,tests,full):
                if b'import math' in source['main.py']:
                    self.last_facts=[fixtures.EXIT]
                    raise TimeoutError('probe unavailable')
                return super().__call__(source,tests,full)
        # The ordinary retry loses a previously passed public check.
        probe=TimeoutProbe([(False,'PF',ERROR),(False,'FP',fixtures.EXIT),(True,'PP','')])
        state=self.state()
        model=Model(['    return math.ceil(a)','    return b','    return c'])
        ok=core.run(state,model,verifier=probe,navigator=True,**ADAPTIVE)
        prompts=model.prompts
        self.assertTrue(ok)
        self.assertEqual(len(prompts),3)
        self.assertIn('missing math', prompts[-1])
        self.assertNotIn(fixtures.EXIT,prompts[-1])
        self.assertTrue(any(e['kind']=='VERIFIED_REPAIR_ABSTAINED' and e['reason']=='infra'
                            and e['remaining_attempts']==2 for e in state.events()))

    def test_correction_needs_complete_receipt(self):
        ok, prompts, state = self.drive(['    return math.ceil(a)'],
                                         [(False,'PF',ERROR),(True,'PP','')])
        self.assertTrue(ok)
        self.assertEqual(len(prompts),1)
        self.assertIn(b'import math', state.snapshot()['main.py'])

    def test_a_missing_observed_check_can_never_pass(self):
        ok, _, state = self.drive(['    return a','    return b','    return c'],
                                   [(False,'FP',EXIT),(True,'P',''),(True,'P','')])
        self.assertFalse(ok)
        self.assertEqual(state.get()['nodes']['pair']['status'],'BLOCKED')
        self.assertIn(b'pass',state.snapshot()['main.py'])

    def test_ambiguous_numeric_equality_abstains(self):
        for expression in ('0.1','c','float(c)'):
            src = (fixtures.HEAD + '    r = a / b\n    return r == ' + expression + '\n').encode()
            self.assertIsNone(exact_comparison({'main.py':src},fixtures.NODE,
                ['Integer division at function line 2 on different passing and failing paths.']))

    def test_cli_choice(self):
        self.assertEqual(cli.build_parser().parse_args(
            ['run','--repair-policy','adaptive']).repair_policy,'adaptive')

    def test_ratio_tracker_must_be_local_and_unmixed(self):
        evidence=['Integer division at function line 3 on different passing and failing paths.']
        for start,eligible in [('None',True),('0.1',False),('c',False)]:
            body = (fixtures.HEAD+f'    record = {start}\n    ratio = a / b\n'
                    '    if record is None or ratio > record:\n        record = ratio\n    return a\n')
            self.assertEqual(bool(exact_comparison({'main.py':body.encode()},fixtures.NODE,evidence)),eligible)
        body = ('record = 0.1\n'+fixtures.HEAD+'    global record\n    ratio = a / b\n'
                '    if ratio < record:\n        record = ratio\n    return a\n')
        self.assertIsNone(exact_comparison({'main.py':body.encode()},fixtures.NODE,evidence))

    def test_extra_attempts_never_repeat_an_answered_request(self):
        done, prompts, state = self.drive(['    return a']*7,[(False,'PF',EXIT)],attempts=7)
        self.assertFalse(done)
        self.assertEqual(len(prompts), len(set(prompts)))
        self.assertTrue(any('fresh implementation' in p for p in prompts))
        self.assertLessEqual(len(prompts),7)
