"""Pure, synthetic examples for the bounded approved-behavior comparison."""
import unittest
from vcpn.behavior import findings


BEFORE=b"""def base(amount):
    return amount * 2

def credit(flag):
    return 5 if flag else 1

def quote(amount, adjustment=None):
    return base(amount) if adjustment is None else credit(adjustment)

def view(amount):
    return quote(amount, 1)
"""
BROKEN=BEFORE.replace(
    b'    return base(amount) if adjustment is None else credit(adjustment)',
    b'    total = base(amount)\n    if adjustment is not None:\n        total += credit(adjustment)\n    return total')


class Behavior(unittest.TestCase):
    def test_compare_reports_approved_local_name_and_both_operators(self):
        import ast
        from vcpn.behavior import operation_changes
        a=ast.parse('def tally(rows, ceiling):\n    return sum(1 for score in rows if score <= ceiling)').body[0]
        b=ast.parse('def tally(rows, ceiling):\n    return sum(1 for score in rows if score < ceiling)').body[0]
        self.assertEqual(operation_changes(a,b),['L2 score <= ceiling (current operator: <)'])
    def test_approved_type_observations_survive_parse_failure(self):
        source=b'def split(x): return (x, x)\ndef permit(x): return x != 8\n'
        issues=[dict(path='m.py',code='removed',symbol=k) for k in ('split','permit')]
        kinds={}
        rows,_=findings('m.py',source,b'bad =',issues,sampled_types=kinds)
        self.assertFalse(rows)
        self.assertEqual(kinds,{('m.py','split'):['tuple'],('m.py','permit'):['bool']})

    def test_unknown_and_variable_results_are_distinct(self):
        source=b'def view(x): return "internal" if x else None\ndef other(x): return x.lower()\n'
        issues=[dict(path='m.py',code='stub',symbol=k) for k in ('view','other')]
        kinds={}
        findings('m.py',source,b'',issues,sampled_types=kinds)
        self.assertEqual(kinds,{('m.py','view'):['NoneType','str']})
        self.assertNotIn('internal',str(kinds))

    def test_same_value_but_different_type_is_a_contract_difference(self):
        src=b'def emit(x): return x == 0\n'
        current=b'def emit(x): return 1 if x == 0 else 0\n'
        rows,_=findings('m.py',src,current,[])
        self.assertEqual((rows[0]['approved_result_type'],rows[0]['current_result_type']),('bool','int'))
        self.assertNotIn('expected_value',rows[0])
    def check(self,current,issues=()):
        return findings('module.py',BEFORE,current,list(issues))

    def test_same_interface_with_combined_returns_witness(self):
        rows,_=self.check(BROKEN)
        quote,view=rows
        self.assertEqual([r['symbol'] for r in rows],['quote','view'])
        self.assertEqual(quote['code'],'behavior')
        self.assertEqual(quote['when_provided'],['adjustment'])
        self.assertEqual(quote['approved_return_calls'],['credit'])
        self.assertEqual(quote['current_return_calls'],['base','credit'])
        self.assertNotIn('value',quote)

    def test_branch_rewrite_with_unchanged_result(self):
        rewrite=BEFORE.replace(
            b'    return base(amount) if adjustment is None else credit(adjustment)',
            b'    if adjustment is not None:\n        return credit(adjustment)\n    result = base(amount)\n    return result')
        self.assertEqual(self.check(rewrite),([],{}))

    def test_stub_projections_expose_routes_without_values(self):
        stub=BEFORE.replace(
            b'    return base(amount) if adjustment is None else credit(adjustment)',b'    pass')
        rows,routes=self.check(stub,[dict(path='module.py',symbol='quote',code='stub')])
        self.assertEqual(routes['quote'],dict(parameter='adjustment',when_none=['base'],when_provided=['credit']))
        self.assertFalse(rows)  # A stubbed dependency already has a structural finding.

    def test_unsupported_code_is_data_only(self):
        dynamic=BROKEN.replace(b'return total',b'return __import__("os").system("echo MUST_NOT_RUN")')
        self.assertEqual(self.check(dynamic),([],{}))
        self.assertEqual(self.check(b'import secrets\n'+BROKEN),([],{}))

    def test_signature_change_handled_by_existing_guard(self):
        altered=BEFORE.replace(b'def quote(amount, adjustment=None)',b'def quote(amount, adjustment)')
        self.assertEqual(self.check(altered,[dict(path='module.py',symbol='quote',code='signature')]),([],{}))

    def test_clamp_equivalence_and_boundary_mutation(self):
        base=b'LIMIT = 120\ndef clamp(n):\n    return max(0, min(n, LIMIT))\n'
        equivalent=b'LIMIT = 120\ndef clamp(n):\n    if n < 0:\n        return 0\n    if n > LIMIT:\n        return LIMIT\n    return n\n'
        self.assertEqual(findings('module.py',base,equivalent,[]),([],{}))
        wrong=equivalent.replace(b'if n < 0',b'if n < 2')
        rows,_=findings('module.py',base,wrong,[])
        self.assertEqual([row['symbol'] for row in rows],['clamp'])
