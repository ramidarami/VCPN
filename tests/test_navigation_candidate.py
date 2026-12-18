import json
import tempfile
import unittest
from pathlib import Path
from vcpn import core, navigation, diagnostics
from vcpn._test_script import OBSERVATION_SCRIPT
from vcpn.models import LocalModel


class Model:
    provider='ollama'
    identity=resume_identity='local-probe'
    strict_anchors=True
    benchmark_model={'details':{'quantization_level':'Q4_K_M'},'inference_sha256':'demo'}
    def __init__(self,bodies):
        self.bodies=iter(bodies)
        self.prompts=[]
    def complete(self,prompt,node,attempt):
        self.prompts.append(prompt)
        return json.dumps({'body':next(self.bodies)}),(7,3)


class Fake:
    def __init__(self, outcomes):
        self.outcomes=iter(outcomes)
    def __call__(self,source,tests,full):
        passed, mark, fact=next(self.outcomes)
        self.last_revision=core.revision(source)
        self.last_checks={'methods':{t:'P' if passed else 'F' for t in tests},
                          'subtests':dict(zip(['a','b'],mark))}
        self.last_facts=[fact]
        return passed,'PASS' if passed else 'SEMANTIC','PRIVATE_ASSERTION_TEXT'


class Navigation(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        (self.root/'a.py').write_text('def format_item(x):\n    pass\n')
        (self.root/'b.py').write_text('def produce(x):\n    pass\n')
        (self.root/'tests').mkdir()
        (self.root/'tests/test_demo.py').write_text("answer='PRIVATE_FIXTURE_VALUE'\n")
        self.node=dict(id='a',file='a.py',symbol='format_item',depends=[],goal='Format an item.',tests=['tests.test_demo.test_x'])
        self.plan={'nodes':[self.node,dict(id='b',file='b.py',symbol='produce',depends=[],goal='Make records with fields.',tests=['tests.test_demo.test_y'])]}
        self.state=core.State.init(self.root,self.plan)
        self.addCleanup(self.state.db.close)

    def test_no_change_and_regressing_candidate_keep_bound_facts(self):
        model=Model(['    return x','    return x','    return x+1','    return str(x)'])
        fake=Fake([(False,'PF','fact_a'),(False,'FP','fact_b'),(True,'PP','new')])
        self.assertTrue(core.run(self.state,model,verifier=fake,navigator=True,max_attempts=4))
        self.assertNotIn('NO_CHANGE',model.prompts[2])
        self.assertIn('fact_a',model.prompts[1])
        self.assertNotIn('fact_a',model.prompts[2])
        self.assertNotIn('fact_a',model.prompts[3])
        self.assertIn('return x',model.prompts[2])
        self.assertIn('Develop a fresh implementation',model.prompts[3])
        self.assertIn('    pass',model.prompts[3])
        self.assertNotIn('fact_b',model.prompts[3])
        self.assertNotIn('return x+1',model.prompts[3])
        self.assertEqual(len(set(model.prompts)),4)
        for prompt in model.prompts:
            self.assertIn('Make records with fields.',prompt)
            self.assertNotIn('PRIVATE_',prompt)
            self.assertNotIn('test_demo',prompt)
        self.assertEqual(self.state.get()['calls'],4)
        self.assertEqual([e['to'] for e in self.state.events() if e['kind']=='REPAIR_STRATEGY_TRANSITION'],
                         ['repair','neutral','fresh'])

    def test_zero_pass_candidate_keeps_failure(self):
        model=Model(['    return x','    return str(x)'])
        self.assertTrue(core.run(self.state,model,verifier=Fake([(False,'FF','exception_a'),(True,'PP','')]),navigator=True))
        self.assertIn('exception_a',model.prompts[1])

    def test_invalid_scope_and_changed_signature_blocked(self):
        for body in ['    pass\nz=1','def format_item(y):\n    pass']:
            with self.assertRaises(core.PatchError):
                raw,_=navigation.as_patch(self.state.snapshot(),self.node,json.dumps({'body':body}))
                core.apply_patch(self.state.snapshot(),self.node,raw,48,whole_lines=True)

    def test_no_hidden_byte_budget_in_body_mode(self):
        client=LocalModel('ollama','http://127.0.0.1:11435','local')
        client.validate_prompt(navigation.BodyPrompt('ordinary text '*1200))
        client.validate_prompt('ordinary text '*1200)
        self.assertIsNone(client.input_byte_budget)
    def test_stale_receipt_refused(self):
        with self.assertRaises(core.VCPNError):
            navigation.packet(self.state.get(),self.node,self.state.snapshot(),{'revision':'wrong'},None,'repair',2)
    def test_no_guest_text_as_feedback(self):
        self.assertEqual(diagnostics.split_facts('VCPN_DIAG ["never use this text"]')[0],[])
        compile(diagnostics.instrument(OBSERVATION_SCRIPT,('a.py','format_item',{'x'})),'guest','exec')
    def test_unbound_facts(self):
        self.assertIn('shadows',navigation.static_facts({'a.py':b'def f(x): return x\ndef format_item(x):\n    f=f(x)\n    return f'},self.node)[0])
    def test_no_tiny_diff_cap(self):
        model=Model(['    x += 1\n'*52+'    return x'])
        self.assertTrue(core.run(self.state,model,verifier=Fake([(True,'PP','')]),navigator=True))

