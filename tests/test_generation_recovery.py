"""Transport and policy contracts exercised only on fixed trusted fixtures."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from vcpn import core, navigation
from vcpn.local_verifier import LocalVerifier
from test_navigation_candidate import Model

class StreamModel(Model):
    provider='basalt'
    guard_repetition=False
    def __init__(self,bodies):
        super().__init__(bodies)
        self.flags=[]
    def complete(self,prompt,node,attempt):
        self.prompts.append(prompt)
        self.flags.append(self.guard_repetition)
        action=next(self.bodies)
        if action=='input':
            raise core.ContextBudgetError('input too large')
        if action=='io':
            raise OSError('transport broken')
        if action in ('cycle','length','cap'):
            error={'cycle':core.RepeatedGeneration,'length':core.ContextBudgetError,
                   'cap':core.OutputBudgetError}[action]('test')
            info=dict(input_tokens=37,output_tokens=None if action=='cycle' else 53,
                      response_sha256=core.digest('never accept any incomplete response'))
            if action=='cycle': info.update(repetition=dict(period_lines=4,repeats=8))
            error.incomplete_metrics=info
            raise error
        return json.dumps({'body':action}),(7,3)

TESTS='''import unittest
from module import transform, companion
class Check(unittest.TestCase):
    def test_map(self):
        result = transform()
        result = 'private_name' in result
        self.assertEqual(result, True)
    def test_type(self):
        self.assertIsInstance(transform(),dict)
    def test_other(self):
        self.assertEqual(companion(),1)
'''
GOOD="    return {'private_name': 0}"
BAD="    return {'stray': 0}"
OPTIONS=dict(navigator=True,mode='D',max_attempts=3,repair_policy='navigate',
             verified_repair=True,development_feedback=True)

class Recovery(unittest.TestCase):
    def setup_case(self, multiple=False):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root=Path(temp.name)
        (root/'tests').mkdir()
        (root/'tests/test_suite.py').write_text(TESTS)
        (root/'module.py').write_text('def transform():\n    pass\n\ndef companion():\n    '+
                                      ('pass' if multiple else 'return 1')+'\n\ndef consume():\n    pass\n')
        def node(name,tests,deps=()):
            return dict(id=name,symbol=name,file='module.py',depends=list(deps),
                        tests=['tests.test_suite.Check.test_'+test for test in tests],
                        goal='Implement the selected function.')
        plan=[node('transform',['map','type'])]
        if multiple:
            plan.extend([node('consume',['type'],['transform']),node('companion',['other'])])
        state=core.State.init(root,dict(nodes=plan))
        self.addCleanup(state.db.close)
        return state

    def test_interrupted_cost_retry_and_prompt_change(self):
        for events in (['cycle'],['length'],['cycle','cycle'],['length','cycle']):
            with self.subTest(events=events):
                s=self.setup_case()
                model=StreamModel(events+[GOOD])
                self.assertTrue(core.run(s,model,verifier=LocalVerifier(),**OPTIONS))
                d=s.get()
                self.assertEqual(d['calls'],len(events)+1)
                self.assertEqual(d['unknown_usage_calls'],events.count('cycle'))
                self.assertEqual(d['input_tokens'],37*len(events)+7)
                self.assertEqual(d['output_tokens'],53*events.count('length')+3)
                issues=[x['stop'] for x in s.events() if x['kind']=='MODEL_INCOMPLETE']
                self.assertEqual(issues,['repetition' if e=='cycle' else e for e in events])
                self.assertEqual(sum(x['kind']=='CANDIDATE' for x in s.events()),1)
                self.assertEqual(len(set(model.prompts)),len(events)+1)
                self.assertEqual(model.flags,[True]*(1+len(events)))
                self.assertFalse(model.guard_repetition)
                self.assertIn('Factor repeated steps',model.prompts[1])
                if len(events)==2: self.assertIn('Work backwards',model.prompts[2])

    def test_exhaustion_schedules_only_independent_branch(self):
        for kind in ('cycle','length'):
            s=self.setup_case(True)
            model=StreamModel([kind]*3+['    return 1'])
            self.assertFalse(core.run_project(s,model,verifier=LocalVerifier(),**OPTIONS))
            data=s.get()
            self.assertEqual(data['calls'],4)
            self.assertEqual(data['nodes']['transform']['status'],'BLOCKED')
            self.assertEqual(data['nodes']['companion']['status'],'DONE')
            self.assertEqual(data['nodes']['consume']['attempts'],0)
            self.assertIn('def transform():\n    pass', (s.root/'module.py').read_text())
            self.assertFalse(data['pending'])

    def test_paused_budget_resume_and_no_stale_draft(self):
        s=self.setup_case()
        m=StreamModel([BAD,'cycle',GOOD])
        self.assertFalse(core.run(s,m,verifier=LocalVerifier(),max_calls=2,**OPTIONS))
        self.assertEqual(s.get()['nodes']['transform']['status'],'ACTIVE')
        self.assertTrue(core.run(s,m,verifier=LocalVerifier(),**OPTIONS))
        req=[x for x in s.events() if x['kind']=='REQUEST']
        self.assertEqual(req[2]['strategy'],'reconstruct')
        self.assertEqual(req[2]['retained_revision'],req[1]['edit_revision'])
        self.assertEqual(req[2]['edit_revision'],req[0]['edit_revision'])
        self.assertIn('test_map observed dict key membership',m.prompts[2])
        self.assertIn('test_type',m.prompts[2])
        self.assertNotIn('stray',m.prompts[2])
        self.assertNotIn('private_name',m.prompts[2])

    def test_no_retry_for_input_limit_cap_transport_and_control(self):
        for action,expected in [('input','CONTEXT_LIMIT'),('cap','OUTPUT_LIMIT'),('io','TRANSPORT'),
                                ('length','CONTEXT_LIMIT')]:
            s=self.setup_case()
            m=StreamModel([action])
            opts=OPTIONS if action!='length' else dict(navigator=True,mode='A',control_retries=True)
            self.assertFalse(core.run_project(s,m,verifier=LocalVerifier(),**opts))
            self.assertEqual(s.get()['calls'],1)
            self.assertEqual(s.get()['nodes']['transform']['last_failure_kind'],expected)
            self.assertFalse(m.guard_repetition)
            self.assertEqual(m.flags,[action!='length'])

    def test_disable_stream_does_not_reset_active_attempts(self):
        s=self.setup_case()
        m=StreamModel(['cycle',GOOD])
        self.assertFalse(core.run(s,m,verifier=LocalVerifier(),max_calls=1,**OPTIONS))
        m.disable_cycle_watch=True
        self.assertTrue(core.run(s,m,verifier=LocalVerifier(),**OPTIONS))
        self.assertEqual(m.flags,[True,False])
        self.assertEqual(s.get()['calls'],2)
        self.assertEqual(s.get()['unknown_usage_calls'],1)

    def test_interruptions_visible_without_complete_repeats(self):
        from vcpn.cli import show_repeats
        import io
        from contextlib import redirect_stdout
        with redirect_stdout(io.StringIO()) as out:
            show_repeats({},[dict(kind='MODEL_INCOMPLETE',stop='repetition')])
        self.assertIn('Cycle interruptions in project: 1',out.getvalue())
        self.assertIn('unknown',out.getvalue())

    def test_only_selected_revision_bound_operation_survives_restart(self):
        s=self.setup_case()
        m=StreamModel([BAD,BAD,GOOD])
        self.assertTrue(core.run(s,m,verifier=LocalVerifier(),**OPTIONS))
        req=[x for x in s.events() if x['kind']=='REQUEST']
        self.assertIn('check used dict key membership',m.prompts[1])
        self.assertEqual(req[2]['prior_public_checks']['observations'],{'test_map':['dict key membership']})
        self.assertIn('test_map observed dict key membership',m.prompts[2])
        self.assertNotIn('private_name',str(m.prompts))
        self.assertNotIn('stray',m.prompts[2])
        node=s.get()['plan']['nodes'][0]
        binding=dict(node=node['id'])
        record=dict(revision='r',binding=binding,checks=dict(methods={'tests.test_suite.Check.test_map':'F'},
                    subtests={}),development=['test_map AssertionError x, check used bogus',
                    'test_other AssertionError x, check used membership'])
        self.assertNotIn('observations',navigation.restart_targets(record,binding,node,'r'))
        with self.assertRaises(core.VCPNError):
            navigation.restart_targets(record,binding,node,'foreign')
