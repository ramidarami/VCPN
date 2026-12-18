import json
import sys
import unittest
from vcpn import core, spot, diagnostics, cli
from vcpn.live_review import LiveReview
from vcpn.local_verifier import LocalVerifier
from test_navigation_candidate import Model, Fake
import test_navigation_candidate as nav


class ObservedOperations(unittest.TestCase):
    """Exercise only the fixed, authored examples here with the trusted local verifier."""
    def failure(self, module):
        checks = b"""import unittest
from sample import subject
class Example(unittest.TestCase):
    def test_call(self):
        subject([17])
"""
        verifier = LocalVerifier()
        verifier.trace_target = ('sample.py', 'subject', set(), None, 'navigate')
        _, kind, _ = verifier({'sample.py':module, 'tests/test_example.py':checks},
                              ['tests.test_example.Example.test_call'])
        self.assertEqual(kind, 'SEMANTIC')
        fact, = verifier.last_facts
        self.assertEqual(fact['type'], 'TypeError')
        self.assertEqual(fact['event'], 'exception')
        self.assertNotIn('PRIVATE', diagnostics.render_fact(fact))
        return fact

    def test_index_failure_is_not_an_outer_addition(self):
        fact = self.failure(b"""def subject(items):
    other = items
    return other[0] + items['PRIVATE_KEY']
""")
        self.assertEqual(fact['line'], 3)
        if sys.version_info >= (3, 11):
            self.assertEqual(fact['operation'], 'items[literal]')
            self.assertEqual(fact['operand_types'], ['list', 'str'])
        else:
            self.assertIsNone(fact['operation'])
            self.assertEqual(fact['operand_types'], [])

    def test_outer_operation_can_share_start_with_successful_index(self):
        fact = self.failure(b"""def subject(items):
    return items[0] + items
""")
        self.assertEqual(fact['operation'], 'items[literal] + items')
        self.assertEqual(fact['operand_types'], ['int', 'list'])

    def test_propagated_error_identifies_call_without_inner_operands(self):
        fact = self.failure(b"""def helper(value):
    return 1 + 'PRIVATE_LITERAL'
def subject(items):
    return items[0] + helper(items)
""")
        self.assertEqual(fact['operation'], 'helper(items)')
        self.assertEqual(fact['operand_types'], [])
        self.assertEqual(fact['line'], 2)

    def test_native_call_does_not_claim_its_internal_comparison_types(self):
        fact = self.failure(b"""def subject(items):
    return sorted((items, 'PRIVATE_VALUE'))
""")
        self.assertEqual(fact['operation'].replace(' ', ''), 'sorted((items,literal))')
        self.assertEqual(fact['operand_types'], [])

    def test_operator_message_parser_uses_only_types(self):
        self.assertEqual(diagnostics.operand_types(
            "bad operand type for unary -: 'list'"), ['list'])
        self.assertEqual(diagnostics.operand_types(
            "unsupported operand type(s) for ** or pow(): 'dict' and 'int'"), ['dict', 'int'])
        self.assertEqual(diagnostics.operand_types(
            "unsupported operand type(s) for +: 'dict' and 'int' PRIVATE"), [])


class Stream(Model):
    stream_observer = None
    def complete(self, prompt, node, attempt):
        self.prompts.append(prompt)
        raw = json.dumps(next(self.bodies))
        for char in raw:
            self.stream_observer(char)
        return raw,(4,2)


class ExceptionVerifier(Fake):
    def __call__(self,source,tests,full):
        result=super().__call__(source,tests,full)
        if isinstance(self.last_facts[0],dict):
            self.last_checks['methods']=dict.fromkeys(tests,'E')
            self.last_checks['subtests']={'a':'P'}
        return result


class Review(unittest.TestCase):
    setUp = nav.Navigation.setUp

    def test_contract_then_local_repair(self):
        model=Stream([{'body':'    return xx'}, {'expression':'str(x)'}])
        fact=diagnostics.exception_fact('NameError',2,None,'')
        fake=ExceptionVerifier([(False,'PF',fact),(True,'PP',''),(False,'PF',''),(True,'PP','')])
        self.assertTrue(core.run(self.state,model,navigator=True,live_review=True,verifier=fake))
        self.assertIsNone(model.stream_observer)
        self.assertNotIn('PRIVATE',str(model.prompts))
        self.assertNotIn('Static review',model.prompts[0])
        self.assertIn('unresolved_name',model.prompts[1])
        self.assertNotIn('complete indented',model.prompts[1])
        self.assertEqual(model.prompts[0].system_message,model.prompts[1].system_message)
        self.assertIn('return (str(x))',(self.root/'a.py').read_text())
        self.assertEqual([e['edit_kind'] for e in self.state.events() if e['kind']=='REQUEST'],
                         ['body','expression'])
        self.assertTrue(any(e['kind']=='PROJECT_REVIEW' and e['preserved'] for e in self.state.events()))

    def test_mixed_failures_keep_body_repair(self):
        model=Stream([{'body':'    return xx'}, {'body':'    return str(x)'}])
        fact=diagnostics.exception_fact('NameError',2,None,'')
        fake=Fake([(False,'PF',fact),(True,'PP',''),(False,'PF',''),(True,'PP','')])
        self.assertTrue(core.run(self.state,model,navigator=True,live_review=True,verifier=fake))
        self.assertEqual([e['edit_kind'] for e in self.state.events() if e['kind']=='REQUEST'],['body','body'])

    def test_expression_failure_falls_back_to_guided_body(self):
        model=Stream([{'body':'    return xx'}, {'expression':'x'}, {'body':'    return str(x)'}])
        fact=diagnostics.exception_fact('NameError',2,None,'')
        fake=ExceptionVerifier([(False,'PF',fact),(False,'PF','behavior'),
                                (True,'PP',''),(False,'PF',''),(True,'PP','')])
        self.assertTrue(core.run(self.state,model,navigator=True,live_review=True,verifier=fake,max_calls=3))
        self.assertTrue('Failing development contracts' in model.prompts[2])
        self.assertEqual([e['edit_kind'] for e in self.state.events() if e['kind']=='REQUEST'],
                         ['body','expression','body'])

    def test_last_available_attempt_is_body(self):
        model=Stream([{'body':'    return xx'}, {'body':'    return str(x)'}])
        fact=diagnostics.exception_fact('NameError',2,None,'')
        fake=ExceptionVerifier([(False,'PF',fact),(True,'PP',''),(False,'PF',''),(True,'PP','')])
        self.assertTrue(core.run(self.state,model,navigator=True,live_review=True,verifier=fake,max_calls=2))
        self.assertEqual([e['edit_kind'] for e in self.state.events() if e['kind']=='REQUEST'],['body','body'])

    def test_regression_elsewhere_blocks_commit(self):
        src=self.state.snapshot()
        model=Stream([{'body':'    return x'}])
        fake=Fake([(True,'PP',''),(True,'PP',''),(False,'PF','')])
        self.assertFalse(core.run(self.state,model,navigator=True,live_review=True,
                                  verifier=fake,max_attempts=1))
        self.assertEqual(src,self.state.snapshot())
        self.assertTrue(any(e['kind']=='PROJECT_REVIEW' and not e['preserved'] for e in self.state.events()))

    def test_stale_full_receipt_is_rejected(self):
        class Stale(Fake):
            def __call__(self,source,tests,full):
                result=super().__call__(source,tests,full)
                if full: self.last_revision='stale'
                return result
        model=Stream([{'body':'    return x'}])
        fake=Stale([(True,'PP',''),(True,'PP','')])
        self.assertFalse(core.run(self.state,model,navigator=True,live_review=True,verifier=fake))
        self.assertIsNone(model.stream_observer)
        self.assertEqual(len(model.prompts),1)

    def test_cli_requires_isolation(self):
        args=cli.build_parser().parse_args(['run','--provider','ollama','--allow-local-exec','--live-review'])
        with self.assertRaisesRegex(core.VCPNError,'hyperv'):
            cli.execute(args,self.state)

    def test_different_shapes_and_numeric_family(self):
        mod='def f(v):\n    pass'
        for expr, expected in [('items[0] <= key',True),('items[0] > 2.5',False)]:
            body='    items = [1] * v\n    key = "a"\n    return '+expr
            client=LiveReview(mod,'f')
            marks=client.feed(json.dumps({'body':body}))
            self.assertEqual(bool(marks),expected)
            self.assertEqual(marks,client.finish('def f(v):\n'+body))

    def test_expression_scope_and_revision(self):
        text='def f(x):\n    return "가", x + 1\n'
        src={'lib.py':text.encode()}
        node={'file':'lib.py','symbol':'f'}
        fact=dict(event='exception',type='TypeError',line=2,operation='x + literal',
                  operand_types=[],previous_line=None)
        record=dict(revision=core.revision(src),facts=[fact])
        target=spot.locate(src,node,record)
        self.assertEqual(target.expression,'x + 1')
        patch=spot.replace(src,node,target,'{"expression":"x * 2"}')
        changed,_=core.apply_patch(src,node,patch,20,whole_lines=True)
        self.assertIn('"가", (x * 2)',changed['lib.py'].decode())
        with self.assertRaises(core.PatchError):
            spot.replace(changed,node,target,'{"expression":"x"}')
        for raw in ['{"expression":"x","expression":"y"}','{"expression":"x; y"}',
                    '{"expression":"x + 1"}','{"expression":"x #"}','{"body":"pass"}']:
            with self.assertRaises(core.PatchError):
                spot.replace(src,node,target,raw)
        self.assertIsNone(spot.locate(src,node,dict(record,facts=['ambiguous'])))
        self.assertIsNone(spot.locate(src,node,dict(record,facts=[fact,dict(fact,line=3)])))
