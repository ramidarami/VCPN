"""Independent fixtures for a prior value used beside a new signal."""
import ast
import unittest
from vcpn import interfaces, state_transition


class SequenceContract(unittest.TestCase):
    def setUp(self):
        self.peer = dict(id='p', file='record.py', symbol='update', goal='Update the record.')
        self.node = dict(id='n', file='record.py', symbol='emit', goal='Emit a notification.')
        self.consumer = dict(id='c', file='run.py', symbol='run', depends=['p','n'])
        self.data = dict(plan=dict(nodes=[self.peer,self.node,self.consumer]),
                         nodes={'p':{'status':'DONE'}})
        self.text = """def update(card, request):
    mode = card['mode']
    desired = request['change']
    if desired:
        mode = str(desired)
    return {'mode':mode}

def emit(request, card):
    pass
"""

    def evidence(self):
        return interfaces.transition_context(self.data,self.node,{'record.py':self.text.encode()})

    def test_retained_value_and_current_request_are_different_inputs(self):
        line, = self.evidence()
        self.assertIn("card['mode']",line)
        self.assertIn("request['change']",line)
        self.assertIn('inactive',line)

    def test_conditional_expression(self):
        self.text = """def update(card, request):
    label = request['color'] if request['color'] else card['label']
    return {'label':label}

def emit(card, request):
    pass
"""
        line, = self.evidence()
        self.assertIn("card['label']",line)
        self.assertIn("request['color']",line)

    def test_only_a_shared_consumer_and_verified_producer(self):
        self.data['nodes']['p']['status']='PENDING'
        self.assertFalse(self.evidence())
        self.data['nodes']['p']['status']='DONE'
        self.consumer['depends']=['p']
        self.assertFalse(self.evidence())

    def test_no_guess_for_unrelated_fields_or_rebinding(self):
        old=self.text
        for mutation in ("        mode = str(card['other'])",
                         "        mode = desired\n    mode = 'always'",
                         "        mode = desired\n    else:\n        mode = ''"):
            self.text=old.replace('        mode = str(desired)',mutation)
            self.assertEqual(self.evidence(),[])

    def test_skipped_write_uses_the_pre_update_guard(self):
        source="""def transition(item):
    flag = item['available']
    remaining = reserve(flag)
    if flag:
        if remaining:
            summary = remaining
    return summary
"""
        fn=ast.parse(source).body[0]
        def find(path):
            return state_transition._skipped_write(fn,fn.body[-1].value,3,dict(line=7,executed=path))
        self.assertIn('flag',find([2,3,4,7]))
        self.assertEqual(find([2,3,4,5,6,7]),'')
        fn=ast.parse(source.replace('if flag:', 'if remaining:')).body[0]
        self.assertEqual(find([2,3,4,7]),'')
