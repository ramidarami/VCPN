"""Offline probes. Draft code is parsed as data, never imported or executed."""
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from test_navigation_candidate import Fake, Model
from vcpn import cli, core, diagnostics, models
from vcpn._test_script import OBSERVATION_SCRIPT
from vcpn.projection import project, screened_edits, valid_screen
from vcpn.shadow import Shadow, select_shadow, _form, _value

NODE = dict(id='unit', file='sample.py', symbol='compare', depends=[],
            goal='Implement the declared comparison.', tests=['tests.test_rule.Contract.test_compare'])
HEAD = 'def compare(x: int, y: int):\n'
SPEC = (('>', 'x', 'y'), ('x', 'y'), True)
ROWS = [({'x':4, 'y':3}, True, True), ({'x':1, 'y':2}, False, True),
        ({'x':4, 'y':4}, False, False)]


class ScreenTests(unittest.TestCase):
    def test_unambiguous_change_from_observations(self):
        fact = select_shadow(SPEC, ROWS)
        self.assertEqual(fact, dict(event='shadow', reason='probe', work=2, selected=[1]))
        self.assertTrue(diagnostics.valid_fact(fact))
        src = {'sample.py': (HEAD + '    a = x > y\n    return a\n').encode()}
        self.assertEqual(project(src, NODE), SPEC)
        [(rule, line, column, fixed)] = screened_edits(src, NODE, fact)
        self.assertEqual((rule,line,column), ('shadow_edit',2,8))
        self.assertIn('return a', fixed)
        self.assertEqual(project({'sample.py':fixed.encode()}, NODE)[0], ('>=','x','y'))

    def test_two_equal_operators_at_different_locations(self):
        spec = (('or', ('>=','x',0), ('>=','y',0)), ('x','y'), True)
        observed = [({'x':x,'y':y}, x>=0 or y>=0, (x>=0 or y>=0)==(x>0 or y>0))
                    for x in (-1,0,1) for y in (-1,0,1)]
        fact = select_shadow(spec, observed)
        src = {'sample.py':(HEAD+'    return x >= 0 or y >= 0\n').encode()}
        fixes = screened_edits(src, NODE, fact)
        self.assertEqual(len(fixes), 1)
        self.assertEqual(project({'sample.py':fixes[0][-1].encode()}, NODE)[0],
                         ('or', ('>','x',0), ('>','y',0)))

    def test_logical_switch_needs_boundary_observations(self):
        spec = (('or', ('<','x',0), ('<','y',0)), ('x','y'), True)
        observations = [({'x':x,'y':y}, x<0 or y<0, (x<0)==(y<0))
                        for x in (-1,1) for y in (-1,1)]
        self.assertEqual(select_shadow(spec, observations)['reason'], 'boundary')

    def test_no_guess_on_projection_or_observation_mismatch(self):
        for stmt in ['return x / y', 'return x // 0.5', 'a = x\n    return a+a',
                     'x = y\n    return x', 'return object()', 'return x < y < 1']:
            self.assertIsNone(project({'sample.py':(HEAD+'    '+stmt+'\n').encode()}, NODE))
        for prefix in ['@other\n', 'min = my_min\n', 'from mod import *\n']:
            self.assertIsNone(project({'sample.py':(prefix+HEAD+'    return min(x,y)\n').encode()}, NODE))
        rows = [({'x':1,'y':2}, 0, False)]
        self.assertEqual(select_shadow(SPEC,rows)['reason'],'mismatch')

    def test_python_operator_semantics_and_type_strict_output(self):
        self.assertTrue(_value(('==', ('>', 3, 2), 1), {}, set()))
        self.assertEqual(_value(('%', -7, 3), {}, set()), 2)
        self.assertEqual(_value(('//', 7, -3), {}, set()), -3)
        self.assertEqual(_form(('+','x',('-','y',1)), SPEC[1]),
                         _form(('-',('+','y','x'),1), SPEC[1]))

    def test_no_raw_arguments_and_no_ambiguous_call_attribution(self):
        s = Shadow(SPEC)
        for env, observed, passed in ROWS:
            record = s.start(SimpleNamespace(f_locals=env))
            s.finish(record, observed, True)
            s.check(not passed)
        self.assertEqual(s.receipt(), select_shadow(SPEC, ROWS))
        frame = SimpleNamespace(f_locals={'x':1234567, 'y':0})
        s.finish(s.start(frame), True, True)
        s.start(frame)
        s.check(False)
        self.assertIsNone(s.receipt())
        s = Shadow(SPEC)
        self.assertIsNone(s.start(SimpleNamespace(f_locals={'x':True, 'y':0})))
        self.assertIsNone(s.receipt())

    def test_untrusted_receipt_shape_and_trial_bounds(self):
        fact = select_shadow(SPEC,ROWS)
        for change in [dict(extra=True), dict(work=257), dict(selected=[True]),
                       dict(selected=[1,1]), dict(selected=[3]), dict(reason='mismatch'),
                       dict(selected=[1,2,3],work=3), dict(selected=[])]:
            self.assertFalse(valid_screen(dict(fact,**change)))
        self.assertEqual(select_shadow(SPEC, ROWS*22)['reason'],'unsupported')

    def test_guest_script_compiles_without_importing_the_project(self):
        for tail in [(),(SPEC,)]:
            script = diagnostics.instrument(OBSERVATION_SCRIPT, ('sample.py','compare',set(),*tail))
            compile(script, '<verifier>', 'exec')
            self.assertEqual('shadow = Shadow(' in script, bool(tail))

    def test_output_cost_is_not_lost_on_provider_stop(self):
        data = (b'{"message":{"content":"a"},"done":false}\n'
                b'{"message":{"content":"b"},"done":true,"done_reason":"length",'
                b'"eval_count":11,"prompt_eval_count":8,"eval_duration":31}\n')
        for limit,exception in [(None,core.ContextBudgetError),(11,core.OutputBudgetError)]:
            with self.assertRaises(exception) as failure:
                models._read_chat_stream(BytesIO(data),lambda _:None,max_output_tokens=limit)
            m = failure.exception.incomplete_metrics
            self.assertEqual((m['input_tokens'],m['output_tokens'],m['eval_ns']),(8,11,31))
            self.assertEqual(m['response_sha256'],core.digest('ab'))

    def test_repeat_detection_uses_the_body_and_the_binding(self):
        status = {'attempts':1}
        self.assertIsNone(core._body_repeat(status, {'base':'a'}, '{"body":"sample"}'))
        status['attempts']=2
        self.assertEqual(core._body_repeat(status, {'base':'a'}, '{ "body": "sample" }'), 1)
        self.assertIsNone(core._body_repeat(status, {'base':'b'}, '{"body":"sample"}'))
        self.assertNotIn('sample', str(status))
        self.assertIsNone(core._body_repeat(status, {'base':'a'}, '{}'))

    def test_recheck_requires_the_checkpoint_subtests_before_another_dispatch(self):
        state = self.drive([(True,'PP','')],['    return x > y'])
        model = Model([])
        model.identity=model.resume_identity='another'
        with self.assertRaisesRegex(core.VCPNError,'handoff'):
            core.run(state,model,navigator=True,verifier=Fake([(True,'P','')]))
        self.assertEqual(model.prompts,[])
        self.assertEqual(state.get()['model']['id'],'local-probe')

    def test_missing_or_wrong_revision_fails_closed(self):
        d = {'nodes':{},'revision':'new'}
        verifier = SimpleNamespace(last_revision='old',
                                   last_checks={'methods':{'m':'P'},'subtests':{}})
        self.assertFalse(core._handoff_valid(d,verifier,['m']))
        verifier.last_revision='new'
        self.assertFalse(core._handoff_valid(d,verifier,['m','other']))
        self.assertTrue(core._handoff_valid(d,verifier,['m']))
        verifier.last_checks['subtests']['missing']='N'
        self.assertFalse(core._handoff_valid(d,verifier,['m']))

    def test_policy_is_explicit_and_time_and_output_are_unset(self):
        cmd = cli.build_parser()
        args = cmd.parse_args(['run'])
        self.assertEqual((args.repair_policy,args.max_output_tokens,args.request_timeout),(None,None,None))
        self.assertEqual(cmd.parse_args(['run','--repair-policy','shadow']).repair_policy,'shadow')

    def drive(self, outcomes, drafts, policy='shadow'):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        (root/'sample.py').write_text(HEAD+'    pass\n', encoding='utf-8')
        state = core.State.init(root, {'nodes':[NODE]})
        self.addCleanup(state.db.close)
        model = Model(drafts)
        self.assertTrue(core.run(state,model,verifier=Fake(outcomes),navigator=True,
                                 verified_repair=True,repair_policy=policy))
        return state

    def test_screen_cannot_approve_without_verifier_pass(self):
        fact = select_shadow(SPEC,ROWS)
        state = self.drive([(False,'PF',fact),(True,'PP','')],['    return x > y'])
        self.assertEqual(state.get()['calls'],1)
        self.assertIn(b'>=',state.snapshot()['sample.py'])
        self.assertEqual(state.get()['nodes']['unit']['status'],'DONE')

    def test_failed_probe_preserves_both_retries(self):
        fact = select_shadow(SPEC,ROWS)
        state = self.drive([(False,'PF',fact),(False,'FP',''),(False,'PF',''),(True,'PP','')],
                           ['    return x > y','    return x < y','    return x == y'])
        self.assertEqual(state.get()['calls'],3)
        self.assertIn(b'x == y',state.snapshot()['sample.py'])

    def test_guarded_never_applies_a_shadow_fact(self):
        fact = select_shadow(SPEC,ROWS)
        state = self.drive([(False,'PF',fact),(True,'PP','')],
                           ['    return x > y','    return x == y'],'guarded')
        self.assertEqual(state.get()['calls'],2)
        self.assertIn(b'x == y',state.snapshot()['sample.py'])
