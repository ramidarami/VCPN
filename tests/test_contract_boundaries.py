"""Synthetic, trusted fixtures for public interface and diagnostic boundaries."""
import unittest

from vcpn import core, interfaces, navigation
from vcpn.local_verifier import LocalVerifier


class ContractBoundaries(unittest.TestCase):
    def test_input_shape_does_not_define_output(self):
        produce = dict(id='produce', file='sample.py', symbol='produce', goal='Load inputs.')
        adapt = dict(id='adapt', file='sample.py', symbol='adapt', goal='Return a compact record.',
                     depends=['produce'])
        client = dict(id='client', file='sample.py', symbol='client', goal='Read result.',
                      depends=['adapt'])
        data = {'plan': {'nodes': [produce, adapt, client]}, 'nodes': {'produce': {'status': 'DONE'}}}
        source = {'sample.py': b"def produce():\n    return {'scratch': 0}\n"
                               b"def adapt():\n    pass\n"
                               b"def client():\n    return adapt()['visible']\n"}
        result = interfaces.orientation(data, adapt, source)
        given, output = result.split('Target output and behavior contract:')
        self.assertIn('Explicit return forms seen: dict', given)
        self.assertNotIn('scratch', result)
        self.assertIn(adapt['goal'], output)
        self.assertIn("direct use: adapt()['visible']", output)

    def test_development_membership_binds_the_returned_object(self):
        test_source = b'''import unittest
from sample import shape

def compare(test, value):
    test.assertEqual(value, False, 'PRIVATE_MESSAGE')

class Check(unittest.TestCase):
    def test_output(self):
        choices = ('extra',)
        data = shape()
        flag = choices[0] in data
        compare(self, flag)
    def test_unrelated(self):
        data = shape()
        other = {'extra': 1}
        flag = 'extra' in other
        compare(self, flag)
    def test_changed(self):
        data = shape()
        data.pop('extra')
        data['different'] = False
        flag = 'different' in data
        compare(self, flag)
    def test_multiple(self):
        old = shape()
        data = shape()
        flag = 'extra' in data
        compare(self, flag)
    def test_hidden(self):
        self.assertIn('PRIVATE_KEY', shape())
'''
        code = b"def shape():\n    row = {}\n    row['extra'] = None\n    return row\n"
        src = {'sample.py': code, 'tests/__init__.py': b'', 'tests/test_case.py': test_source}
        for method in ('output', 'unrelated', 'changed', 'multiple'):
            with self.subTest(method=method):
                verifier = LocalVerifier()
                verifier.development_feedback = True
                verifier.trace_target = ('sample.py','shape',(),None,'navigate')
                result = verifier(src, ['tests.test_case.Check.test_'+method])
                self.assertEqual(result[1], 'SEMANTIC', result)
                self.assertEqual(verifier.last_revision, core.revision(src))
                facts = [f for f in verifier.last_facts if isinstance(f,dict) and f['event']=='return_membership']
                self.assertEqual(len(facts), int(method=='output'), verifier.last_facts)
                self.assertNotIn('PRIVATE_', str(verifier.last_development)+str(verifier.last_facts))
        retained = {'content': code.decode(), 'facts': [{'event':'return_membership','line':4,'key_index':0}]}
        public = dict(symbol='shape',goal='Omit extra from the output.')
        self.assertIn("key 'extra'", navigation.return_membership(retained,public)[0])
        self.assertNotIn('extra',navigation.return_membership(retained,dict(public,goal='Return a mapping.'))[0])

    def test_membership_focus_preserves_return_location(self):
        retained = {'content': 'def shape(raw):\n    return {}\n','facts': [
            {'event':'return_membership','line':2,'key_index':None},
            {'event':'return_path','line':2,'branch':None,'executed':[2]},
            'Failing path exited at function line 2 with return type dict. Observed argument field types: raw.data: int.',
        ]}
        output = '\n'.join(navigation.evidence_lines(retained,dict(symbol='shape',goal='Return a mapping.')))
        self.assertIn('in the returned mapping',output)
        self.assertIn('line 2',output)
        self.assertNotIn('argument field types',output)

    def test_membership_highlight_keeps_the_complete_authored_rule(self):
        goal = 'Return a copy without scratch, transient and meta. Preserve the original input.'
        draft = {'content': 'def shape(raw):\n    return {"scratch": 0}\n',
                 'facts': [{'event':'return_membership','line':2,'key_index':0}]}
        advice, _ = navigation.return_membership(draft,dict(symbol='shape',goal=goal))
        self.assertIn("key 'scratch'",advice)
        self.assertIn('Return a copy without scratch, transient and meta.',advice)
        self.assertIn('same clause on each return path',advice)
        self.assertNotIn('Preserve the original input.',advice)

    def test_tuple_order_comes_from_the_public_producer_contract(self):
        producer = dict(id='build',file='a.py',symbol='build',
                        goal='Return (key, label, rank) in that order. Keep the input unchanged.')
        target = dict(id='format',file='b.py',symbol='render',goal='Return only the label.',
                      depends=['build'])
        state = {'plan': {'nodes':[producer,target]},'nodes':{'build':{'status':'DONE'}}}
        src = {'a.py':b'def build(x):\n    return 0, x, 1\n',
               'b.py':b'def render(x):\n    pass\n'}
        context = interfaces.orientation(state,target,src)
        inputs, output = context.split('Target output and behavior contract:')
        self.assertIn('Return (key, label, rank) in that order.',inputs)
        self.assertNotIn('rank',output)
        self.assertIn(target['goal'],output)
