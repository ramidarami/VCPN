"""Offline integration tests with synthetic receipts. Never execute a submitted body."""
import ast
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_navigation_candidate import Model
from vcpn import core, diagnostics
from vcpn.path_edits import proposals
from vcpn.verified_repair import _minimum_lex_order, missing_import


SELECTOR = 'tests.test_pair.Contracts.test_result'
NODE = dict(id='pair', goal='Respect both declared limits.', file='main.py',
            symbol='evaluate', depends=[], tests=[SELECTOR])
HEAD = 'def evaluate(a, b, c):\n'
EXIT = 'Failing path exited at function line 2 with return type bool.'


class ContractRepair(unittest.TestCase):
    def state(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        (root / 'main.py').write_text(HEAD + '    pass\n', encoding='utf8')
        state = core.State.init(root, {'nodes': [NODE]})
        self.addCleanup(state.db.close)
        return state

    def test_order_is_explicit_or_independent_of_word_order(self):
        for goal in ('Choose the lexicographically smallest sorted list.',
                     'Return the smallest sorted list in lexicographic order.',
                     'Among sorted lists prefer the first in lexicographic order.',
                     'Compare sorted lists lexicographically and choose the smallest.'):
            self.assertTrue(_minimum_lex_order({'goal':goal}))
        self.assertFalse(_minimum_lex_order({'goal':'Choose the largest lexicographically sorted list.'}))
        self.assertFalse(_minimum_lex_order({'goal':'Prefer a stable order.'}))
        self.assertTrue(_minimum_lex_order({'goal':'IDs', 'tie_break':{
            'order':'lexicographic', 'direction':'ascending', 'output':'sorted'}}))

    def test_import_is_resolved_only_for_a_unique_unshadowed_constructor(self):
        src = {'main.py': (HEAD + '    return Duration(a, b)\n').encode()}
        signal = [{'event':'exception','type':'NameError','line':2,'operation':'missing Duration'}]
        with patch('vcpn.verified_repair._public_constructors', return_value={'Duration':{'clock'}}):
            _, body = missing_import(src, NODE, signal)
            self.assertIn('from clock import Duration', body)
            self.assertIsNone(missing_import({**src,'clock.py':b''}, NODE, signal))
        with patch('vcpn.verified_repair._public_constructors', return_value={'Duration':{'one','two'}}):
            self.assertIsNone(missing_import(src, NODE, signal))

    def test_no_edits_for_unwitnessed_lines_or_repeated_variable_without_contract(self):
        src = {'main.py': (HEAD + '    return a + b + b\n').encode()}
        self.assertFalse(list(proposals(src, NODE, [])))
        self.assertFalse(list(proposals(src, NODE, [EXIT.replace('line 2','line 9')])))
        self.assertFalse(list(proposals(src, dict(NODE,tests=[]), [EXIT])))
        variants = list(proposals(src, NODE, [EXIT]))
        self.assertEqual(sum(rule=='unused_parameter' for rule, *_ in variants), 2)

    def test_an_executed_return_producer_but_no_unrelated_assignment(self):
        src = {'main.py': (HEAD + '    unused = c - b\n    result = a < b\n    return result\n').encode()}
        facts = [EXIT.replace('line 2','line 4'),'Failed execution lines 2,3,4.']
        edits = list(proposals(src, NODE, facts))
        self.assertEqual([line for _,line,_,_ in edits], [3,3])
        self.assertFalse(list(proposals(src, NODE, facts[:1])))

    def test_paths_bind_each_producer_to_its_own_exit(self):
        source = {'main.py': (HEAD + '    left = a - b\n    value = c + b\n    return left\n').encode()}
        path = {'event':'return_path','line':4,'branch':None,'executed':[2,4]}
        self.assertTrue(diagnostics.valid_fact(path))
        self.assertFalse(diagnostics.valid_fact(dict(path, extra='no raw data')))
        self.assertFalse(diagnostics.valid_fact(dict(path, branch=3)))
        self.assertFalse(diagnostics.valid_fact(dict(path, executed=[2])))
        edits = list(proposals(source, NODE, [path]))
        self.assertEqual([item[1] for item in edits],[2])
        self.assertFalse(list(proposals(source, NODE, [dict(path, executed=[3,4])])))

    def test_shadowed_calls_and_rebound_parameters_are_unsafe(self):
        for src in ('def evaluate(a, min, unused):\n    return min(a, min(a, a))\n',
                    'def evaluate(a, b, **max):\n    return max(a, a)\n',
                    HEAD + '    import math as a\n    return b + b\n',
                    HEAD + '    a = b\n    return a + a\n'):
            facts = [EXIT, EXIT.replace('line 2', 'line 3')]
            self.assertFalse(list(proposals({'main.py':src.encode()}, NODE, facts)))

    def test_no_loop_guard_edits(self):
        text = HEAD + '    while a < b:\n        a += c\n    return a\n'
        evidence = [EXIT.replace('line 2','line 4')+' Path split after function line 2: failing next 3, passing next 4.']
        self.assertFalse(list(proposals({'main.py':text.encode()}, NODE, evidence)))

    def test_two_distinct_sites_with_the_same_rule_are_verified(self):
        state = self.state()
        model = Model(['    return (a - b) - c'])
        verifier = ArithmeticReceipt()
        self.assertTrue(core.run(state, model, verifier=verifier, navigator=True, verified_repair=True))
        edits = [row for row in state.events() if row['kind']=='VERIFIED_REPAIR_TRIAL']
        self.assertEqual(len(edits),3)
        self.assertEqual(len({row['candidate_revision'] for row in edits}),3)
        self.assertEqual({row['rule'] for row in edits},{'operator'})
        self.assertEqual(state.get()['calls'],1)
        self.assertTrue(all(row['remaining_attempts']==2 for row in edits))
        self.assertEqual(verifier.shape(state.snapshot()), ('Add','Add'))
        self.assertEqual(list(state.get()['observed_profiles'].values()), [['FUNCTIONAL_FAILURE']])

    def test_ordinary_retry_cannot_drop_a_witnessed_check(self):
        from test_navigation_candidate import Fake
        state = self.state()
        model = Model(['    return a', '    return b', '    return c'])
        verifier = Fake([(False,'PF',''), (True,'P',''), (True,'PP','')])
        self.assertTrue(core.run(state, model, verifier=verifier, navigator=True, verified_repair=True))
        self.assertEqual(state.get()['calls'], 3)
        self.assertIn(b'return c', state.snapshot()['main.py'])
        self.assertTrue(any(e.get('rule')=='ordinary_retry' and e.get('reason')=='REGRESSION'
                            for e in state.events()))

    def test_floor_survives_a_worse_draft_and_resets_for_a_different_binding(self):
        from vcpn.repair_search import coverage_floor, covers_floor
        status = {}
        def checks(**marks):
            return {'methods':{SELECTOR:'F'}, 'subtests':marks}
        coverage_floor(status, {'base':'a'}, checks(first='P', second='F'))
        floor = coverage_floor(status, {'base':'a'}, checks(second='P'))
        self.assertFalse(covers_floor(checks(second='P'), floor))
        self.assertFalse(covers_floor(checks(first='F', second='P'), floor))
        self.assertTrue(covers_floor(checks(first='P', second='P'), floor))
        floor = coverage_floor(status, {'base':'b'}, checks(second='P'))
        self.assertTrue(covers_floor(checks(second='P'), floor))

    def test_equally_good_candidates_abstain_and_resume_normal_retry(self):
        state = self.state()
        model = Model(['    return (a - b) - c', '    return a + b + c'])
        verifier = ArithmeticReceipt(ambiguous=True)
        self.assertTrue(core.run(state, model, verifier=verifier, navigator=True, verified_repair=True))
        self.assertEqual(state.get()['calls'],2)
        self.assertTrue(any(row.get('reason')=='ambiguous' for row in state.events()))
        self.assertFalse(any(row['kind']=='VERIFIED_REPAIR_ACCEPTED' for row in state.events()))

    def test_failure_receipt_cannot_replace_passing_contract(self):
        state = self.state()
        model = Model(['    return (a - b) - c', '    return a + b + c'])
        verifier = ArithmeticReceipt(regress=True)
        self.assertTrue(core.run(state, model, verifier=verifier, navigator=True, verified_repair=True))
        self.assertEqual(state.get()['calls'],2)
        self.assertTrue(any(row.get('reason')=='REGRESSION' for row in state.events()))


class ArithmeticReceipt:
    """A deterministic, source-bound verifier double for scheduler tests."""
    def __init__(self, ambiguous=False, regress=False):
        self.ambiguous = ambiguous
        self.regress = regress

    @staticmethod
    def shape(source):
        expr = ast.parse(source['main.py']).body[0].body[0].value
        return type(expr.left.op).__name__, type(expr.op).__name__

    def __call__(self, source, tests, full):
        inner, outer = self.shape(source)
        marks = {'old':'P','left':'F','right':'F'}
        if inner=='Add':
            marks['left']='P'
        if inner==outer=='Add' or self.ambiguous and inner!=outer:
            marks.update(left='P',right='P')
        if self.ambiguous and inner=='Add' and outer=='Sub':
            marks['extra']='P'
        if self.regress and inner!=outer:
            marks['old']='F'
        passed = all(mark=='P' for mark in marks.values())
        self.last_revision = core.revision(source)
        self.last_checks = {'methods':{SELECTOR:'P' if passed else 'F'}, 'subtests':marks}
        self.last_selections = {SELECTOR:[SELECTOR]}
        self.last_facts = [] if passed else [EXIT.replace('bool','int')]
        return passed, 'PASS' if passed else 'SEMANTIC', 'offline receipt'
