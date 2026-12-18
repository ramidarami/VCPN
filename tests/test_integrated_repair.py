"""Offline path checks. Only authored fixture data, no model code execution."""
import tempfile
import unittest
from pathlib import Path
from vcpn import core, coupled_repair, strategy_trial
from test_navigation_candidate import Model
from test_state_transition import BASE, DATA, NODE, SOURCE, receipt


class Bundles(unittest.TestCase):
    scope={'make':({'file':'inputs.py','symbol':'extend'},[]),
           'use':({'file':'task.py','symbol':'refresh'},[])}

    def apply(self,raw):
        return coupled_repair.apply(BASE,self.scope,raw)

    def test_aliases_and_ids_are_equivalent(self):
        a=self.apply('{"bodies":{"inputs.py::extend":"    return 3","use":"    return 5"}}')
        b=self.apply('{"bodies":{"make":"    return 3","task.py::refresh":"    return 5"}}')
        self.assertEqual(a,b)
        self.assertNotEqual(a,BASE)

    def test_exact_unique_targets_required(self):
        for name in ['refresh','other.py::refresh','./task.py::refresh','task.py::refresh','use']:
            raw='{"bodies":{"use":"    return 2","'+name+'":"    return 3"}}'
            with self.subTest(name=name), self.assertRaises(core.PatchError):
                self.apply(raw)
        with self.assertRaises(core.PatchError):
            coupled_repair.apply(BASE,dict(self.scope,extra=self.scope['make']),'{"bodies":{"make":"    return 2"}}')

    def test_subtest_failure_never_counts_as_pass(self):
        data={'name':'test','plan':{'nodes':[NODE]}}
        def row(source,flag):
            return dict(revision=core.revision(source),
                        checks={'methods':{'test_refresh':flag},'subtests':{'other':'F'}})
        _,_,events=coupled_repair.repair(data,BASE,row(BASE,'F'),{'test_refresh':'refresh'},
              lambda *_:'{"bodies":{"task.py::refresh":"    return 4"}}',lambda src:row(src,'P'))
        self.assertEqual([e['outcome'] for e in events],['PUBLIC_PROGRESS'])

    def test_unrun_and_infra_are_never_failed_development_examples(self):
        for outcome,flag in [('SEMANTIC','S'),('INFRA','E')]:
            row={'revision':core.revision(BASE),'checks':{'methods':{'selected':flag}},'outcome':outcome}
            with self.assertRaises(core.VCPNError):
                coupled_repair._scope(DATA,BASE,row,{'selected':'refresh'})


class FullRun(unittest.TestCase):
    path=dict(event='return_path',line=4,branch=None,executed=[2,3,4],source_key=1)
    calls=dict(event='call_boundaries',executed=[2,3,4],calls=[[0,3,['int'],'tuple',['int','int']]])

    def simulate(self,mode,facts):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        for file,body in BASE.items():
            (root/file).write_bytes(body)
        plan={'nodes':[dict(DATA['plan']['nodes'][0],tests=['tests.test_inputs.test_one']),NODE]}
        state=core.State.init(root,plan,objective='Preserve the public sensor API.')
        self.addCleanup(state.db.close)
        class Verifier:
            calls=0
            def __call__(self,src,selectors,full):
                self.calls+=1
                self.last_revision=core.revision(src)
                self.last_selections={s:[s] for s in selectors}
                if self.calls!=1:
                    self.last_selections[NODE['tests'][0]]=list(receipt(src)['checks']['methods'])
                marks={k:'P' for group in self.last_selections.values() for k in group}
                if self.calls==2:
                    marks.update(receipt(src)['checks']['methods'])
                self.last_facts=facts if self.calls==2 else []
                self.last_checks={'methods':marks,'subtests':{}}
                ok=self.calls!=2
                return ok,'PASS' if ok else 'SEMANTIC','PRIVATE_MARKER'
        first=SOURCE['task.py'].decode().split('def refresh(item):\n')[1]
        model=Model(['    return reading+2,0',first,"    return dict(reading=1,status=0)"])
        ok=core.run_project(state,model,mode=mode,navigator=True,development_feedback=True,
                initial_navigation=mode=='D',control_retries=mode=='A',verified_repair=mode=='D',
                repair_policy='navigate' if mode=='D' else None,verifier=Verifier())
        events=[e for e in state.events() if e['kind']=='REQUEST']
        self.assertTrue(ok)
        self.assertEqual(len(events),3)
        self.assertNotIn('PRIVATE_MARKER',model.prompts[-1])
        self.assertIn('Preserve the public sensor API.',model.prompts[-1])
        return model.prompts[-1],events

    def test_actual_navigate_dispatch_uses_anchored_transition(self):
        prompt,events=self.simulate('D',[self.path,self.calls])
        self.assertEqual(events[-1]['strategy'],'reconcile_transition')
        self.assertEqual(events[-1]['guidance_revision'],events[-1]['edit_revision'])
        self.assertIn('last tracked producer',prompt)
        self.assertIn('inputs.py::extend',prompt)

    def test_control_has_no_extra_guidance(self):
        prompt,events=self.simulate('A',[self.path,self.calls])
        self.assertNotIn('last tracked producer',prompt)
        self.assertNotIn('guidance_revision',events[-1])

    def test_fresh_route_keeps_pass_floor_not_failed_lines(self):
        prompt,events=self.simulate('D',[self.calls])
        self.assertEqual(events[-1]['strategy'],'new_implementation')
        self.assertEqual(events[-1]['edit_revision'],events[-2]['edit_revision'])
        self.assertNotEqual(events[-1]['retained_revision'],events[-1]['edit_revision'])
        self.assertIn('test_input',prompt)
        self.assertNotIn("status = item['status']",prompt)

    def test_stale_receipt_cannot_steer(self):
        with self.assertRaises(core.VCPNError):
            strategy_trial.first_repair(DATA,NODE,BASE,BASE,receipt(SOURCE,[self.path,self.calls]))

    def test_real_helper_trace_reaches_second_request_and_tie_uses_its_own_draft(self):
        # Fixed in-tree unit fixtures. No model or archived code.
        from test_helper_boundaries import SOURCE as example, PLAN as plan
        from vcpn.local_verifier import LocalVerifier
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        for name,body in example.items():
            (root/name).parent.mkdir(exist_ok=True)
            (root/name).write_bytes(body)
        (root/'sample.py').write_text('from scale import resize as adjust\n\ndef finish(flag):\n    pass\n')
        (root/'scale.py').write_text('def resize(value, advance):\n    pass\n')
        (root/'tests/test_scale.py').write_text(
            'import unittest\nfrom scale import resize\nclass Check(unittest.TestCase):\n'
            '    def test_read(self): self.assertEqual(resize(0, True), (1, True))\n')
        state=core.State.init(root,{'nodes':[dict(plan['nodes'][0],tests=['tests.test_scale.Check']),plan['nodes'][1]]})
        self.addCleanup(state.db.close)
        model=Model(['    return (value+1, advance)',example['sample.py'].decode().split('finish(flag):\n')[1],
                     '    later, bit = adjust(0,flag)\n    return later, False',
                     '    return adjust(0,flag)'])
        self.assertTrue(core.run_project(state,model,mode='D',navigator=True,verifier=LocalVerifier(),
                                       initial_navigation=True,verified_repair=True,repair_policy='navigate'))
        reqs=[e for e in state.events() if e['kind']=='REQUEST']
        self.assertEqual(reqs[2]['strategy'],'new_implementation')
        self.assertEqual(reqs[3]['profile'],'locate')
        self.assertEqual(reqs[3]['edit_revision'],reqs[3]['exploration_revision'])
        self.assertNotEqual(reqs[3]['edit_revision'],reqs[3]['retained_revision'])
        self.assertIn('scale.py::resize',model.prompts[3])
        self.assertIn('later, bit',model.prompts[3])
        self.assertNotIn('PRIVATE EXPECTED RESULT',''.join(model.prompts))
