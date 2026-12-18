import json, shutil, tempfile, unittest
from pathlib import Path
from vcpn.core import State,VCPNError,PatchError,adjust,profile,sources,revision,apply_patch,verify,run,recover,read_json,atomic_write
from vcpn.models import ScriptedModel,LocalModel
ROOT=Path(__file__).resolve().parents[1]
class CoreTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.root=Path(self.temp.name)/'shop'; shutil.copytree(ROOT/'examples/mini_shop',self.root); self.plan=read_json(self.root/'plan.json'); self.s=State.init(self.root,self.plan,'demo')
    def tearDown(self): self.s.db.close(); self.temp.cleanup()
    def test_closed_loop_and_swap(self):
        self.assertTrue(run(self.s,ScriptedModel('A'))); self.assertEqual(self.s.get()['nodes']['discount']['attempts'],2); self.assertEqual(self.s.get()['nodes']['shipping']['status'],'PENDING')
        self.s.db.close(); self.s=State(self.root)
        self.assertTrue(run(self.s,ScriptedModel('B','pass'))); self.assertEqual([v['status'] for v in self.s.get()['nodes'].values()],['DONE','DONE']); self.assertTrue(verify(sources(self.root))[0]); self.assertEqual(self.s.get()['paid_calls'],0); self.assertEqual(self.s.get()['unknown_usage_calls'],3)
        self.assertEqual([e['id'] for e in self.s.events() if e['kind']=='MODEL_MOUNT'],['A','B']); self.assertEqual([e['failure_kind'] for e in self.s.events() if e['kind']=='CHECK_FAILED'],['SEMANTIC'])
    def test_stale_source(self):
        p=self.root/'shop/cart.py';p.write_text(p.read_text()+'\n# external edit\n'); self.assertRaisesRegex(VCPNError,'stale',run,self.s,ScriptedModel())
    def test_roadmap_change(self):
        p=self.s.cap/'roadmap.graph.json';plan=read_json(p);plan['nodes'][0]['goal']='different goal';p.write_text(json.dumps(plan));self.assertRaisesRegex(VCPNError,'roadmap changed',run,self.s,ScriptedModel())
    def test_cycle_rejected(self):
        from vcpn.core import validate_plan
        self.plan['nodes'][0]['depends']=['shipping']; self.assertRaisesRegex(VCPNError,'cycle',validate_plan,self.plan,sources(self.root))
    def test_scope_rejected(self):
        src=sources(self.root); n=self.plan['nodes'][0]
        for data in [{'file':'tests/test_shop.py','old':'return','new':'pass'}, {'file':n['file'],'old':'return total - rate','new':'return total\n\nprint(1)'}, {'file':n['file'],'old':'return total - rate','new':'return total + rate'}]:
            with self.assertRaises(PatchError): apply_patch(src,n,json.dumps(data),1)
    def test_repeated_failure_stops(self):
        old=self.s.get()['revision'];self.assertFalse(run(self.s,ScriptedModel(behavior='invalid')));d=self.s.get();self.assertEqual(d['calls'],2);self.assertEqual(d['nodes']['discount']['status'],'BLOCKED');self.assertEqual(old,revision(sources(self.root)));self.assertEqual(d['scope'],profile('low')['start']) # FORMAT failures no longer shrink scope
    def test_ceiling(self):
        p=profile('low'); scope=p['start'];streak=0
        for _ in range(100): scope,streak=adjust(scope,streak,p,'PASS')
        self.assertEqual(scope,p['ceiling']);self.assertLess(adjust(scope,streak,p,'SCOPE')[0],scope);self.assertEqual(adjust(scope,streak,p,'SEMANTIC')[0],scope)
    def test_recover_before(self):
        d=self.s.get();d['pending']={'node':'discount','before':d['revision'],'after':'different'};self.s.save(d,'PROMOTION_INTENT',{});self.assertTrue(recover(self.s));self.assertEqual(self.s.get()['nodes']['discount']['status'],'ACTIVE');self.assertIsNone(self.s.get()['pending'])
    def test_recover_after(self):
        d=self.s.get();src=sources(self.root);n=self.plan['nodes'][0];raw,_=ScriptedModel(behavior='pass').complete('',n,1);candidate,_=apply_patch(src,n,raw,12);d['pending']={'node':'discount','before':d['revision'],'after':revision(candidate)};self.s.save(d,'PROMOTION_INTENT',{});atomic_write(self.root/n['file'],candidate[n['file']]);self.assertTrue(recover(self.s));self.assertEqual(self.s.get()['nodes']['discount']['status'],'DONE')
    def test_external_endpoint_rejected(self):
        for u in ['https://example.com','http://example.com','http://localhost:8080','http://127.0.0.1:8080@evil.com','http://127.0.0.1:8080?x=1']:
            self.assertRaises(VCPNError,LocalModel,'ollama',u,'test')
    def test_final_integration_guard(self):
        self.assertFalse(verify(sources(self.root))[0]);self.assertTrue(run(self.s,ScriptedModel(behavior='pass')));self.assertFalse(verify(sources(self.root))[0])
if __name__=='__main__':unittest.main()
