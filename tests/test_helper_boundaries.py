"""Trusted local fixtures. The policy sees interfaces and shapes, never test values."""
import unittest

from vcpn import call_contracts, core, diagnostics, navigation
from vcpn.local_verifier import LocalVerifier


PLAN = {'nodes':[
    dict(id='resize',file='scale.py',symbol='resize',goal='Return an updated value and an indicator.'),
    dict(id='finish',file='sample.py',symbol='finish',goal='Use the latest state for the result.',
         depends=['resize'],tests=['tests.test_public.TestResult']),
]}
NODE=PLAN['nodes'][1]
SOURCE={
    'scale.py': b'def resize(value, advance):\n    return (value+1, advance)\n',
    'sample.py': b'''from scale import resize as adjust

def finish(flag):
    value, new_flag = adjust(0, flag)
    if flag:
        return value, False
    return value, new_flag
''',
    'tests/__init__.py': b'',
    'tests/test_public.py': b'''import unittest
from sample import finish

class TestResult(unittest.TestCase):
    def test_unchanged(self):
        self.assertEqual(finish(False), (1, False))
    def test_changed(self):
        self.assertEqual(finish(True), (1, True), 'PRIVATE EXPECTED RESULT')
''',
}


class HelperBoundaryTests(unittest.TestCase):
    def test_quote_observed_binding_and_guard_without_values(self):
        verifier=LocalVerifier()
        verifier.development_feedback=True
        verifier.trace_target=(*navigation.trace_target(PLAN,NODE),None,'navigate',
                               call_contracts.trace_specs(PLAN,NODE,SOURCE))
        self.assertEqual(verifier(SOURCE,NODE['tests'])[1],'SEMANTIC')
        rows=[f for f in verifier.last_facts if isinstance(f,dict) and f['event']=='call_boundaries']
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['calls'],[[0,2,['int','bool'],'tuple',['int','bool']]])
        proof={'revision':verifier.last_revision,'content':SOURCE['sample.py'].decode(),'facts':rows}
        message='\n'.join(call_contracts.evidence(proof,NODE,PLAN,SOURCE))
        self.assertIn('scale.py::resize',message)
        self.assertIn('Draft call: adjust(0, flag)',message)
        self.assertIn('advance [bool]',message)
        self.assertIn('tuple of (int, bool)',message)
        self.assertIn('if flag',message)
        self.assertNotIn('PRIVATE',message)
        self.assertFalse(call_contracts.evidence(dict(proof,revision='stale'),NODE,PLAN,SOURCE))
        self.assertFalse(call_contracts.evidence(proof,NODE,PLAN,{**SOURCE,'scale.py':b'def resize(x): return x\n'}))

    def test_ambiguous_call_site_and_invalid_receipt_are_rejected(self):
        src = {**SOURCE,'sample.py':b'def finish(x):\n    return convert(adjust(x))\n'}
        row = dict(event='call_boundaries',executed=[2],calls=[[0,2,['int'],'int',[]]])
        retained={'revision':core.revision(src),'content':src['sample.py'].decode(),'facts':[row]}
        self.assertTrue(diagnostics.valid_fact(row))
        self.assertFalse(call_contracts.evidence(retained,NODE,PLAN,src))
        self.assertFalse(diagnostics.valid_fact(dict(row,calls=[[0,2,['raw content'],'int',[]]])))
        self.assertFalse(diagnostics.valid_fact(dict(row,calls=[[0,3,['int'],'int',[]]])))
