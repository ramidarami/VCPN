"""Trusted, short Python fixtures only. No engine or archived model-generated code."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from vcpn import core, diagnostics
from vcpn.local_verifier import LocalVerifier
from test_navigation_candidate import Model

API = 'def report(lower, upper):\n'
NODE = dict(id='interval',file='sample.py',symbol='report',goal='Expose lower and upper.',
            tests=['tests.test_client.Contract'])
PREFIX = """import unittest
from sample import report
class Contract(unittest.TestCase):
    def test_client(self):
        item = report(3, 7)
"""
DIRECT = "        self.assertEqual(item['upper'], 7)\n"
BASIC = '    return lower, upper'


class ConsumerInterface(unittest.TestCase):
    def exercise(self, client, body=BASIC, node=NODE, mode='D', attempts=1, declaration=API):
        folder=TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        p=Path(folder.name)
        (p/'sample.py').write_text(declaration+'    pass\n',encoding='utf8')
        (p/'tests').mkdir()
        (p/'tests/test_client.py').write_text(PREFIX+client,encoding='utf8')
        s=core.State.init(p,{'nodes':[node]},name='range-service')
        self.addCleanup(s.db.close)
        m=Model([body,'    return None','    return dict(lower=lower,upper=upper)'])
        v=LocalVerifier()
        ok=core.run(s,m,mode=mode,max_attempts=attempts,navigator=True,verifier=v,control_retries=mode=='A',
                    verified_repair=mode=='D',repair_policy='adaptive' if mode=='D' else None)
        trials=[e for e in s.events() if e['kind']=='VERIFIED_REPAIR_TRIAL']
        return ok,s,m,v,trials

    def test_actual_consumer_preserves_correct_values(self):
        for expr in [DIRECT,"        key='upper'\n        self.assertEqual(item[key],7)\n"]:
            with self.subTest(expr=expr):
                ok,s,m,v,trials=self.exercise(expr)
                self.assertTrue(ok,s.events()[-4:])
                self.assertEqual(len(m.prompts),1)
                self.assertEqual([r['rule'] for r in trials],['observed_consumer_mapping'])
                self.assertEqual(v.last_revision,s.get()['revision'])
                self.assertEqual(v.last_checks['methods'],{'tests.test_client.Contract.test_client':'P'})
                self.assertIn(b"'upper': upper",s.snapshot()['sample.py'])
                baseline=self.exercise(expr,mode='A')
                self.assertEqual(baseline[2].prompts,m.prompts)
                self.assertFalse(baseline[0])
                self.assertEqual(baseline[4],[])

    def test_decline_alias_conflict_declared_type_or_unrelated_error(self):
        for client, kwargs in [
            (DIRECT,dict(node=dict(NODE,goal='Return a tuple containing lower and upper.'))),
            (DIRECT,dict(declaration='def report(lower,upper) -> tuple:\n')),
            (DIRECT,dict(node=dict(NODE,goal='Return range limits.'))),
            ("        other=(2,3)\n        data=other['private_key']\n",{}),
            ("        again=report(3,7)\n"+DIRECT,{}),
            ("        self.fail('wrong type')\n",{}),
            ("        raise TypeError('tuple indices must be integers or slices, not str')\n",{}),
        ]:
            with self.subTest(client=client,kwargs=kwargs):
                ok,s,m,v,trials=self.exercise(client,**kwargs)
                self.assertFalse(ok)
                self.assertEqual(trials,[])
                self.assertIn(b'pass',s.snapshot()['sample.py'])

    def test_wrong_shape_hypothesis_is_not_promoted(self):
        ok,s,m,v,trials=self.exercise("        item['private_unknown_key']\n",attempts=3)
        self.assertFalse(ok)
        self.assertEqual(len(m.prompts),3)
        self.assertEqual(len(trials),1)
        self.assertNotIn('private_unknown_key',str(m.prompts))
        self.assertNotIn('test_client.py',str(m.prompts))
        self.assertIn(b'pass',s.snapshot()['sample.py'])

    def test_lost_public_behavior_declines_repair(self):
        mixed=DIRECT+"    def test_positional(self):\n        self.assertEqual(report(3,7)[0],3)\n"
        ok,s,m,v,trials=self.exercise(mixed)
        self.assertFalse(ok)
        self.assertEqual(len(trials),1)
        self.assertTrue(any(e['kind']=='VERIFIED_REPAIR_DECLINED' and e['reason']=='REGRESSION'
                            for e in s.events()))
        self.assertIn(b'pass',s.snapshot()['sample.py'])

    def test_metadata_has_no_key_and_rejects_extras(self):
        signal={'event':'consumer_index','line':2,'container':'tuple'}
        self.assertTrue(diagnostics.valid_fact(signal))
        for item in [dict(signal,key='private'),dict(signal,line=True),dict(signal,container='str')]:
            self.assertFalse(diagnostics.valid_fact(item))
