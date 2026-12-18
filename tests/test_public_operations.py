"""Trusted offline fixtures. No model drafts or assessment tests are executed."""
import json
import unittest

from vcpn import development
from vcpn.local_verifier import LocalVerifier


FIXTURE = '''import unittest
from sample import lookup

def verify(case, observed, required):
    case.assertEqual(observed, required, 'HIDDEN_MESSAGE')

def replace(case, observed):
    observed = True
    case.assertEqual(observed, False)

def project(case, fn, token, inspect):
    obj = fn()
    if inspect:
        obj = token in obj
    else:
        obj = bool(obj)
    verify(case, obj, False)

class Check(unittest.TestCase):
    def test_lookup(self):
        project(self, lookup, 'HIDDEN_KEY', True)
    def test_other(self):
        project(self, lookup, 'HIDDEN_KEY', False)
    def test_reassigned(self):
        data = lookup()
        flag = 'HIDDEN_KEY' in data
        flag = bool(data)
        self.assertEqual(flag, False)
    def test_unrelated(self):
        flag = True
        data = lookup()
        extra = 'HIDDEN_KEY' in data
        self.assertEqual(flag, False)
    def test_forward_replaced(self):
        result = lookup()
        flag = 'HIDDEN_KEY' in result
        replace(self, flag)
    def test_intervening(self):
        result = lookup()
        flag = 'HIDDEN_KEY' in result
        bool(flag := True)
        self.assertEqual(flag, False)
    def test_size(self):
        self.assertEqual(len(lookup()), 9001)
    def test_order(self):
        self.assertEqual(0 < len(lookup()), False)
    def test_list(self):
        seq = list(lookup())
        self.assertEqual('HIDDEN_KEY' in seq, False)
    def test_ambiguous(self):
        items = lookup()
        self.assertEqual('HIDDEN_KEY' in items, 4 > 5)
    def test_hidden(self):
        self.assertEqual(len(lookup()), 203)
'''
SNAPSHOT = {'sample.py': b'def lookup():\n    return {"HIDDEN_KEY": None}\n',
            'tests/test_dev.py': FIXTURE.encode(), 'tests/__init__.py': b''}


class PublicOperations(unittest.TestCase):
    def observe(self, trace):
        verifier = LocalVerifier()
        verifier.development_feedback = True
        if trace:
            verifier.trace_target = ('sample.py','lookup',(),None,'navigate')
        names = ['lookup','other','reassigned','unrelated','size','order','list','ambiguous',
                 'forward_replaced','intervening']
        result = verifier(SNAPSHOT, ['tests.test_dev.Check.test_'+n for n in names], full=True)
        self.assertEqual(result[1], 'SEMANTIC', result)
        self.assertEqual(len(verifier.last_development),len(names),result)
        self.assertNotIn('HIDDEN',str(verifier.last_development))
        self.assertNotIn('9001',str(verifier.last_development))
        self.assertNotIn('test_hidden',str(verifier.last_development))
        if trace:
            self.assertTrue(verifier.last_facts)
        return {row.split()[0]:row for row in verifier.last_development}

    def test_observed_assignment_and_direct_operations_in_both_modes(self):
        records = self.observe(False)
        self.assertEqual(records,self.observe(True))
        self.assertTrue(records['test_lookup'].endswith('check used dict key membership'))
        self.assertTrue(records['test_order'].endswith('check used comparison'))
        self.assertTrue(records['test_size'].endswith('check used length'))
        self.assertTrue(records['test_list'].endswith('check used membership'))
        for name in ['test_other','test_reassigned','test_unrelated','test_ambiguous',
                     'test_forward_replaced','test_intervening']:
            self.assertNotIn('check used',records[name])

    def test_reject_malformed_operation_tags(self):
        method = 'tests.test_dev.Check.test_lookup'
        for op in ['length','HIDDEN_KEY',1,{'private':True}]:
            entry = ['AssertionError','assertEqual','bool','bool','diff',op]
            out = 'VCPN_DEV '+json.dumps({method:[entry]})
            self.assertEqual(development.extract(out,{'methods':{method:'F'}},{'a':[method]}),[])

    def test_unary_and_containment_assertions_do_not_transmit_operands(self):
        test = '''import unittest
class Public(unittest.TestCase):
    def test_positive(self):
        self.assertIn(99999, {'private_key': 1}, 'private_message')
    def test_negative(self):
        self.assertNotIn('private_data', ['private_data'])
    def test_unary(self):
        items = {'private_key': 1}
        with self.subTest(label='private_key'):
            self.assertFalse('private_key' in items, 'private_message')
    def test_truth(self):
        self.assertTrue(False, 'private_message')
'''
        verifier = LocalVerifier()
        verifier.development_feedback = True
        src = {'tests/__init__.py':b'', 'tests/test_public.py':test.encode()}
        self.assertEqual(verifier(src,['tests.test_public.Public'],True)[1],'SEMANTIC')
        self.assertEqual(verifier.last_development,[
            'test_negative AssertionError assertNotIn, check used membership',
            'test_positive AssertionError assertIn, check used dict key membership',
            'test_truth AssertionError',
            'test_unary AssertionError assertFalse, check used dict key membership'])

    def test_builtin_identity_keywords_and_ambiguous_conversions(self):
        test = '''import unittest
from operator import le
class Public(unittest.TestCase):
    def test_ambiguous(self):
        self.assertEqual(len([1, 2]), int(1 < 2))
    def test_size(self):
        measure = len
        self.assertEqual(first=measure([1]), second=2)
    def test_named(self):
        self.assertTrue(le(3, 2))
    def test_shadow(self):
        def len(x): return 2
        self.assertEqual(len([1]), 3)
    def test_chain(self):
        self.assertTrue(0 < 4 < 3)
'''
        verifier = LocalVerifier()
        verifier.development_feedback = True
        src = {'tests/__init__.py':b'', 'tests/test_public.py':test.encode()}
        self.assertEqual(verifier(src,['tests.test_public.Public'],True)[1],'SEMANTIC')
        rows = {x.split()[0]:x for x in verifier.last_development}
        for name in ('test_chain','test_named'):
            self.assertIn('check used comparison',rows[name])
        self.assertIn('check used length',rows['test_size'])
        for name in ('test_ambiguous','test_shadow'):
            self.assertNotIn('check used',rows[name])
