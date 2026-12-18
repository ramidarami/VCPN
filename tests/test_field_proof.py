"""Trusted authored fixtures. Development observations must not carry test data."""
import unittest
import test_navigate
from vcpn import diagnostics, navigation

SAMPLE = '''import unittest
from sample import scale
def compare(case, item, desired):
    for a,b in zip(item,desired):
        case.assertAlmostEqual(a,b)
def dispatch(case, value, path, expected):
    packet = scale(value)
    for key in path:
        packet = packet[key]
    compare(case,packet,expected)
class Cases(unittest.TestCase):
    def test_baseline(self):
        self.assertEqual(scale(0)['reading'],(0,0))
    def test_drift(self):
        dispatch(self, 1, ('reading',), (1,83751.25))
'''
DRAFT = """    before = x
    computed = x * 2
    if x:
        marker = True
    packet = dict()
    packet['reading'] = (before, x)
    return packet"""
DIRECT = '''import unittest
from sample import scale
class Cases(unittest.TestCase):
    def test_drift(self):
        data = scale(1)
        self.assertEqual(data['reading'], "DO_NOT_COPY")
'''


class FieldProof(unittest.TestCase):
    run_case = test_navigate.TestNavigate.run_case

    def test_verified_path_not_branch_guess(self):
        _,_,requests,prompts = self.run_case([DRAFT,DRAFT],test=SAMPLE)
        self.assertNotIn('Failing public check',prompts[0])
        self.assertIn('Failing public check read return field',prompts[1])
        self.assertEqual(requests[1]['field_flow']['lines'],[2,7])
        self.assertNotIn('83751',prompts[1])
        self.assertNotIn('Paths diverged',prompts[1])
        self.assertNotIn('Path split',prompts[1])
        _,_,ar,ap = self.run_case([DRAFT,DRAFT],mode='A',test=SAMPLE)
        self.assertNotIn('field_flow',ar[1])
        self.assertNotIn('Failing public check',ap[1])

    def test_direct_read_and_no_message(self):
        body = "    prior = str(x)\n    return {'reading':prior}"
        _,_,requests,prompts = self.run_case([body,body],test=DIRECT)
        self.assertNotIn('DO_NOT_COPY',prompts[1])
        self.assertEqual(requests[1]['field_flow']['lines'],[2])

    def test_untaken_alternative_write_or_read_is_not_a_competing_source(self):
        for rhs in ("()", "packet['missing']"):
            test = SAMPLE.replace('    for key in path:\n        packet = packet[key]',
                f'    if not path:\n        packet = {rhs}\n    else:\n        for key in path:\n            packet = packet[key]')
            _,_,requests,_ = self.run_case([DRAFT,DRAFT],test=test)
            self.assertEqual(requests[1]['field_flow']['lines'],[2,7])

    def test_inactive_read_never_attributed_and_nested_traversal_abstains(self):
        for step in ("if not path:\n        packet = packet['reading']\n    else:\n        packet = (value,value)",
                     "for key in ('reading',0):\n        packet = packet[key]\n    packet = (packet,packet)"):
            test = SAMPLE.replace('for key in path:\n        packet = packet[key]',step)
            _,_,requests,_ = self.run_case([DRAFT,DRAFT],test=test)
            self.assertNotIn('field_flow',requests[1])

    def test_mutated_or_ambiguous_object_is_not_used(self):
        body = "    prior = str(x)\n    return {'reading':prior}"
        for edit in ("data['reading'] = 'invalid'","other = scale(2)","other = data['reading']"):
            test = DIRECT.replace('self.assertEqual',edit+'\n        self.assertEqual')
            _,_,requests,_ = self.run_case([body,body],test=test)
            self.assertNotIn('field_flow',requests[1])
        test = DIRECT.replace("self.assertEqual(data['reading'],", "seen = data['reading']\n        str(seen)\n        self.assertEqual('1',")
        _,_,requests,_ = self.run_case([body,body],test=test)
        self.assertNotIn('field_flow',requests[1])

    def test_schema_and_location_are_checked(self):
        path = dict(event='return_path',executed=[2,3],line=3,branch=None,source_key=0)
        self.assertTrue(diagnostics.valid_fact(path))
        for bad in (True,'secret.key',-1,None):
            self.assertFalse(diagnostics.valid_fact(dict(path,source_key=bad)))
        retained = dict(facts=[dict(path,source_key=7)],content="def f(x):\n    a=x\n    return {'k':a}")
        self.assertIsNone(navigation.field_flow(retained,{'symbol':'f'}))

    def test_stable_field_is_recalled_without_old_source_or_location(self):
        _,_,requests,prompts = self.run_case([DRAFT,DRAFT,DRAFT],test=SAMPLE)
        single = requests[2]['prior_public_checks']
        self.assertEqual(single['last_read']['field'],'reading')
        self.assertNotIn('stable_comparisons',single)
        self.assertNotIn('83751',prompts[2])
        self.assertIn('left < right',prompts[2])
        test = SAMPLE.replace('    for key in path:\n        packet = packet[key]',
            '    if not path:\n        packet = ()\n    else:\n        for key in path:\n            packet = packet[key]')
        second = DRAFT.replace('before = x','before = x + 0')
        _,_,requests,prompts = self.run_case([DRAFT,second,DRAFT],test=test)
        memory = requests[2]['prior_public_checks']
        self.assertEqual(memory.get('observed_field'),'reading')
        self.assertIn('left < right',prompts[2])
        for secret in ('before = x', '83751', 'source_key', 'exit line'):
            self.assertNotIn(secret,prompts[2])
        _,_,requests,_ = self.run_case([DRAFT,second.replace('(before, x)','(before, x * 4.5)'),DRAFT],test=test)
        self.assertNotIn('observed_field',requests[2]['prior_public_checks'])
