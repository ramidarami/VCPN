"""No live models or archived candidate execution. Synthetic receipts only."""
import ast
import base64
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from vcpn import core, hyperv, properties, repair_search
from test_navigation_candidate import Model


class Observation:
    def __init__(self, issue=None):
        self.issue=issue
        self.calls=[]

    def __call__(self, source, tests, full):
        self.calls.append((tuple(tests),full))
        self.last_revision=core.revision(source)
        self.last_facts=[]
        self.last_selections={name:[name] for name in tests}
        self.last_checks={'methods':dict.fromkeys(tests,'P'),'subtests':{}}
        if self.issue=='INFRA':
            self.last_revision=self.last_checks=None
            return False,'INFRA','incomplete'
        if self.issue in tests:
            self.last_checks['methods'][self.issue]='F'
            return False,'SEMANTIC','unavailable'
        return True,'PASS','verified fixture'


class Branches(unittest.TestCase):
    def project(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        nodes=[]
        for name,parents in [('one',[]),('two',['one']),('three',[]),('four',['three']),('join',['two','four'])]:
            (root/(name+'.py')).write_text(f'def {name}(x):\n    pass\n')
            nodes.append(dict(id=name,goal='Keep the input.',file=name+'.py',symbol=name,
                              depends=parents,tests=['tests.test_case.'+name]))
        state=core.State.init(root,{'nodes':nodes})
        self.addCleanup(state.db.close)
        return state

    def test_actual_dispatch_and_resume_both_arms(self):
        for mode in ['A','D']:
            with self.subTest(mode=mode):
                s=self.project()
                v=Observation('tests.test_case.one')
                model=Model(['    return x']*6)
                kwargs=dict(navigator=True,verifier=v,mode=mode,max_attempts=1,control_retries=mode=='A',
                            verified_repair=mode=='D',repair_policy='adaptive' if mode=='D' else None)
                self.assertFalse(core.run_project(s,model,**kwargs))
                self.assertEqual([s.get()['nodes'][k]['status'] for k in ['one','two','three','four','join']],
                                 ['BLOCKED','PENDING','DONE','DONE','PENDING'])
                self.assertEqual(len(model.prompts),3)
                self.assertFalse(any(full for _,full in v.calls))
                self.assertFalse(core.run_project(s,model,**kwargs))
                self.assertEqual(len(model.prompts),3)
                model.identity=model.resume_identity='other-provider'
                v.issue=None
                self.assertTrue(core.run_project(s,model,**kwargs))
                self.assertTrue(v.calls[-1][1])
                self.assertEqual(len(v.calls[-1][0]),5)
                self.assertEqual(len(model.prompts),6)
                self.assertTrue(all(i['status']=='DONE' for i in s.get()['nodes'].values()))
                self.assertTrue(any(e['kind']=='HANDOFF_RECHECK' for e in s.events()))

    def test_infrastructure_stop_prevents_new_requests(self):
        s=self.project()
        m=Model(['    return x']*5)
        self.assertFalse(core.run_project(s,m,navigator=True,verifier=Observation('INFRA')))
        self.assertEqual(len(m.prompts),1)
        with self.assertRaises(core.VCPNError):
            core.run_project(s,m,navigator=True,verifier=Observation())
        self.assertEqual(len(m.prompts),1)

    def test_budget_is_shared_across_branches(self):
        s=self.project()
        m=Model(['    return x']*5)
        self.assertFalse(core.run_project(s,m,navigator=True,max_calls=2,verifier=Observation()))
        self.assertEqual(s.get()['calls'],2)
        self.assertEqual(len(m.prompts),2)

    def test_interrupted_promotion_is_not_skipped(self):
        data=self.project().get()
        data['pending']={'after':'fake'}
        with self.assertRaises(core.VCPNError):
            core.next_independent(data,'probe')


class Transport(unittest.TestCase):
    raw=b'good\n'
    packet='VCPN_TEST_RESULT nonce 0 '+core.digest(b'0:'+raw)+' '+base64.b64encode(raw).decode()

    def test_checksum_rejects_silent_corruption(self):
        self.assertEqual(hyperv.decode_frame(self.packet,'nonce'),('0','good\n'))
        for damaged in (self.packet[:-1],self.packet.replace(' 0 ',' 1 '),
                        self.packet[:-4]+'ZQo=',self.packet+'*'):
            with self.assertRaises(hyperv.DamagedFrame):
                hyperv.decode_frame(damaged,'nonce')
        for damaged in (self.packet+'\n'+self.packet,self.packet.replace('nonce','other'),''):
            with self.assertRaises(core.VCPNError):
                hyperv.decode_frame(damaged,'nonce')

    def test_retransmit_once_only_for_corruption(self):
        verifier=object.__new__(hyperv.HyperVVerifier)
        verifier.last_revision=verifier.last_checks=None
        for data, expected, count in [
            ([hyperv.DamagedFrame(), (True,'PASS','ok')], 'PASS', 2),
            ([hyperv.DamagedFrame(),hyperv.DamagedFrame()], 'INFRA', 2),
            ([(False,'SEMANTIC','fail')], 'SEMANTIC', 1),
            ([(False,'INFRA','isolation')], 'INFRA', 1)]:
            verifier.submit=Mock(side_effect=data)
            result=verifier._verified_submission({'a.py':b'pass'},['test'],False)
            self.assertEqual((result[1],verifier.submit.call_count),(expected,count))
            self.assertEqual(len(set(map(str,verifier.submit.call_args_list))),1)


class Shapes(unittest.TestCase):
    spec=dict(kind='mapping_keys',args=[1,2],fields=['left','right'])
    node=dict(file='f.py',symbol='pair',id='pair',goal='Describe a pair.',
              tests=['tests.test_public.test_pair'],properties=[spec])

    def test_exact_public_schema_only(self):
        self.assertTrue(properties.check_relation(lambda x,y:dict(left=x,right=y),self.spec))
        self.assertFalse(properties.check_relation(lambda x,y:(x,y),self.spec))
        self.assertFalse(properties.check_relation(lambda x,y:dict(left=x,right=y,extra=x),self.spec))
        for bad in ([],['left','left'],['in'],['a.b'],['x',None]):
            with self.assertRaises(core.VCPNError):
                core.validate_plan({'nodes':[dict(self.node,properties=[dict(self.spec,fields=bad)])]},
                                   {'f.py':b'def pair(left,right):\n    pass\n'})

    def test_no_inferred_mapping_or_unproven_edit(self):
        def edit(body, mark='F'):
            source={'f.py':('def pair(left,right):\n'+body+'\n').encode()}
            checks={'methods':{'@property.pair.0.mapping_keys':mark},'subtests':{}}
            draft=repair_search.Draft(source,checks,(),'',0)
            return list(repair_search._named_result(draft,self.node))
        for body in ('    return right, left','    return left, right+1','    return x, y',
                     '    if left: return left, right\n    return left, right','    return left, right, left',
                     '    def helper(): return left, right\n    return left, right'):
            self.assertFalse(edit(body))
        for mark in ['P','E','S']:
            self.assertFalse(edit('    return left, right',mark))
        fixed=edit("    note='표'; return left, right  # preserve")[0][-1]
        self.assertIn("note='표'; return {'left': left, 'right': right}  # preserve",fixed)
        ast.parse(fixed)

    def test_check_gate_and_ordinary_budget(self):
        class Verifier(Observation):
            def __call__(self, source, tests, full):
                super().__call__(source,tests,full)
                mark=next(self.marks)
                for name,_,_,_ in self.project_probes:
                    self.last_checks['methods'][name]=mark
                return (True,'PASS','fixture') if mark=='P' else (False,'SEMANTIC','fixture')
        for successful in [True,False]:
            with self.subTest(verified=successful),tempfile.TemporaryDirectory() as folder:
                root=Path(folder)
                (root/'f.py').write_text('def pair(left,right):\n    pass\n')
                s=core.State.init(root,{'nodes':[self.node]})
                try:
                    m=Model(['    return left, right','    return None','    return dict(left=left,right=right)'])
                    v=Verifier()
                    v.marks=iter('FP' if successful else 'FFFP')
                    ok=core.run(s,m,navigator=True,verifier=v,verified_repair=True,repair_policy='adaptive')
                    self.assertTrue(ok)
                    self.assertEqual(len(m.prompts),1 if successful else 3)
                    self.assertEqual(len(v.calls),2 if successful else 4)
                    self.assertEqual(sum(e['kind']=='VERIFIED_REPAIR_ACCEPTED' for e in s.events()),int(successful))
                    self.assertIn('public fields',m.prompts[0])
                finally:
                    s.db.close()
