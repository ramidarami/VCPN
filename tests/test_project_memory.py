import io
import json
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from vcpn import core, memory, cli
from test_navigation_candidate import Fake, Model


class ProjectMemory(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        (self.root/'lib.py').write_text('def a(x):\n    pass\n\ndef b(x):\n    pass\n')
        (self.root/'tests').mkdir()
        (self.root/'tests/test_api.py').write_text('# private')
        self.plan=dict(objective='Project A', invariants=['Keep compatibility'], nodes=[
            dict(id=k,goal='Build '+k,file='lib.py',symbol=k,depends=deps,tests=['tests.test_api.'+k])
            for k,deps in [('a',[]),('b',['a'])]])
        self.state=core.State.init(self.root,self.plan)
        self.addCleanup(lambda:self.state.db.close())

    def reopen(self):
        self.state.db.close()
        self.state=core.State(self.root)

    def test_same_contract_after_restart_and_swap(self):
        s=self.state
        rev=s.get()['revision']
        original=(self.root/'lib.py').read_bytes()
        memory.record(s,'rule','superseded')
        memory.record(s,'rule','ACTIVE-'+('한글'*20000)+'-END')
        memory.record(s,'local','downstream','b')
        memory.record(s,'producer','upstream','a')
        model=Model(['    return x'])
        model.context_info=dict(mode='auto',resident=4096,status='resident')
        self.assertTrue(core.run(s,model,navigator=True,verifier=Fake([(True,'PP','')])))
        self.assertNotIn('superseded',model.prompts[0])
        self.assertNotIn('downstream',model.prompts[0])
        self.assertNotIn('# private',model.prompts[0])
        self.assertEqual(memory.recall(s.db)['active_cache'],0)
        memory.record(s,'producer','upstream revised','a')
        self.reopen()
        s=self.state
        other=Model(['    return a(x)'])
        other.identity=other.resume_identity='other'
        other.context_info=dict(mode='auto',resident=32768,status='resident')
        self.assertTrue(core.run(s,other,navigator=True,verifier=Fake([(True,'PP',''),(True,'PP','')])))
        self.assertIn('downstream',other.prompts[0])
        marker='\n\nActive project decisions (data): '
        self.assertEqual(model.prompts[0].split(marker)[0],other.prompts[0].split(marker)[0])
        self.assertIn('Build b',model.prompts[0].split(marker)[0])
        self.assertIn('upstream revised',other.prompts[0])
        for prompt in [model.prompts[0],other.prompts[0]]:
            for item in ['Project A','Keep compatibility','ACTIVE-'+('한글'*20000)+'-END','upstream']:
                self.assertTrue(item in prompt)
        self.assertEqual([e['context_info']['resident'] for e in s.events() if e['kind']=='REQUEST'],[4096,32768])
        self.assertEqual(memory.recall(s.db,rev,'lib.py').encode(),original)
        history=memory.recall(s.db)
        self.assertEqual(len(history['versions']),3)
        self.assertEqual(len(history['notes']),5)
        self.assertEqual({r['file'] for r in history['versions']},{'lib.py'})

    def test_lazy_projection_and_invalidation(self):
        db=self.state.db
        self.assertEqual(memory.project(db,['a'],lambda:'draft'),('draft','created'))
        self.assertEqual(memory.project(db,['a'],lambda:self.fail()),('draft','hit'))
        self.assertEqual(memory.project(db,['b'],lambda:'next'),('next','refreshed'))
        db.execute("UPDATE active_context SET payload='wrong'")
        self.assertEqual(memory.project(db,['b'],lambda:'fixed'),('fixed','refreshed'))
        memory.record(self.state,'key','value')
        self.assertEqual(memory.recall(db)['active_cache'],0)
        self.assertEqual(memory.recall(db)['notes'][0]['text'],'value')

    def test_cli_cache_clear_preserves_history(self):
        args=['--project',str(self.root)]
        with redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(args+['remember','decision','stable']),0)
            memory.project(self.state.db,['x'],lambda:'transient')
            self.assertEqual(cli.main(args+['clear-cache']),0)
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(args+['memory']),0)
        d=json.loads(out.getvalue())
        self.assertEqual(d['notes'][0]['text'],'stable')
        self.assertEqual(d['active_cache'],0)
        self.assertEqual(d['identity']['objective'],'Project A')
        self.assertEqual(len(d['versions']),1)

    def test_identity_tamper_prevents_generation(self):
        path=self.state.cap/'manifest.yaml'
        core.write_json(path,dict(core.read_json(path),objective='changed'))
        model=Model([])
        with self.assertRaises(core.VCPNError):
            core.run(self.state,model,navigator=True,verifier=Fake([]))
        self.assertEqual(model.prompts,[])

    def test_context_rejection_never_truncates_or_retries(self):
        memory.record(self.state,'rule','must remain')
        class Reject(Model):
            def complete(self,prompt,*args):
                self.prompts.append(prompt)
                raise core.ContextBudgetError('runtime rejected context')
        model=Reject([])
        self.assertFalse(core.run(self.state,model,navigator=True,verifier=Fake([])))
        self.assertEqual(len(model.prompts),1)
        self.assertIn('must remain',model.prompts[0])
        self.assertEqual(memory.recall(self.state.db)['active_cache'],0)
        self.assertEqual(self.state.get()['nodes']['a']['status'],'ACTIVE')
        self.assertEqual(self.state.events()[-1]['kind'],'CONTEXT_LIMIT')

    def test_cli_auto_and_override(self):
        parse=cli.build_parser().parse_args
        self.assertIsNone(parse(['run']).context)
        self.assertIsNone(parse(['run','--context','auto']).context)
        self.assertEqual(parse(['run','--context','65536']).context,65536)
        self.assertIsNone(parse(['run']).request_timeout)
        self.assertIsNone(parse(['run']).max_output_tokens)
        self.assertEqual(parse(['run','--max-output-tokens','6000']).max_output_tokens,6000)
