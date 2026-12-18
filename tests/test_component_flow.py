"""Static fixtures. No generated Python is imported or executed."""
import ast
import json
import unittest

from vcpn import component_flow, core
from vcpn.diagnostics import operation_label


class ComponentFlowTests(unittest.TestCase):
    selector = 'tests.test_public.Case.test_rule'
    tools = """def measure(items):
    return 'marker', len(items)

def combine(parts, limit):
    left, right = parts
    return left
"""

    def sample(self, call='emit(span, 81239)', tools=None, before='', between=''):
        target = (f'from tools import measure as split, combine as emit\n{before}'
                  'def gather(items):\n    title, span = split(items)\n'
                  f'{between}    return {call}\n')
        source = {'main.py': target.encode(), 'tools.py': (tools or self.tools).encode()}
        node = dict(id='aggregate', file='main.py', symbol='gather', depends=['a', 'b'],
                    tests=[self.selector])
        plan = {'nodes': [dict(id='a', file='tools.py', symbol='measure'),
                          dict(id='b', file='tools.py', symbol='combine'), node]}
        end = 3 + between.count('\n')
        error = dict(event='exception', type='TypeError', line=end, previous_line=2,
                     operation=operation_label(ast.parse(call, mode='eval').body), operand_types=[])
        seen = dict(event='call_boundaries', calls=[[0, 2, ['list'], 'tuple', ['str', 'int']]],
                    executed=[2, end], check_ref=core.digest(self.selector))
        record = dict(revision=core.revision(source), content=target, binding={'node': 'aggregate'},
                      checks={'methods': {self.selector: 'E'}}, outcome='SEMANTIC', facts=[error, seen])
        return record, node, plan, source

    def test_observed_component_to_consuming_parameter_via_aliased_imports(self):
        item, = component_flow.evidence(*self.sample())
        self.assertEqual((item['producer'], item['consumer']), ('tools.py::measure', 'tools.py::combine'))
        self.assertEqual((item['component'], item['name'], item['observed_type']), (1, 'span', 'int'))
        self.assertEqual((item['parameter'], item['arity']), ('parts', 2))
        self.assertEqual((item['producer_line'], item['consumer_line'], item['unpack_line']), (2, 3, 2))
        for raw in ('81239', 'marker', self.selector):
            self.assertNotIn(raw, json.dumps(item))

    def test_keyword_only_with_docstring(self):
        tools = self.tools.replace('parts, limit', 'limit, *, parts').replace('    left,', '    "Doc"\n    left,')
        item, = component_flow.evidence(*self.sample('emit(32, parts=span)', tools=tools))
        self.assertEqual(item['unpack_line'], 3)
        self.assertIn('span', item['message'])

    def test_common_exception_requires_consistent_witnesses(self):
        rec, node, plan, src = self.sample()
        extra = self.selector + '_extra'
        node['tests'].append(extra)
        rec['checks']['methods'][extra] = 'E'
        rec['facts'].append(dict(rec['facts'][1], check_ref=core.digest(extra)))
        self.assertEqual(len(component_flow.evidence(rec, node, plan, src)), 1)
        rec['facts'][-1]['calls'] = [[0, 2, ['list'], 'tuple', ['str', 'dict']]]
        self.assertFalse(component_flow.evidence(rec, node, plan, src))

    def test_verifier_repeated_public_errors_and_no_change(self):
        from vcpn import call_contracts, navigation, revision_review
        from vcpn.local_verifier import LocalVerifier
        rec, node, plan, src = self.sample()
        node['tests'] = ['tests.test_public.Case']
        node['goal'] = 'Measure the inputs and return the first part.'
        for spec in plan['nodes'][:-1]:
            spec['goal'] = 'Process input parts.'
        src['tests/__init__.py'] = b''
        src['tests/test_public.py'] = b"""import unittest
from main import gather
class Case(unittest.TestCase):
    def test_rule(self): gather([])
    def test_other(self): gather([1])
"""
        verifier = LocalVerifier()
        verifier.development_feedback = True
        verifier.trace_target = (*navigation.trace_target(plan,node), None, 'navigate',
                                  call_contracts.trace_specs(plan,node,src))
        self.assertEqual(verifier(src, node['tests'])[1], 'SEMANTIC')
        rec.update(checks=verifier.last_checks, revision=verifier.last_revision,
                   facts=verifier.last_facts, development=[])
        committed = {**src, 'main.py': b'def gather(items):\n    pass\n'}
        rec['binding']['base'] = core.revision(committed)
        review = revision_review.analyse(rec, node, plan, src)
        self.assertEqual(len(review['components']), 1, rec['facts'])
        key = core.digest(core.canon([rec['binding'], rec['revision']]))
        restart = navigation.restart_targets(rec,rec['binding'],node,rec['revision'],issue='NO_CHANGE',
                    source=committed,verified={key: 'SEMANTIC'},plan=plan)
        lesson, = restart['transition_lessons']
        self.assertIn('tools.py::combine', lesson)
        for stale in ('line ', 'span', '81239'):
            self.assertNotIn(stale, lesson)

    def test_reject_wrong_revision_node_or_outcome(self):
        for change in (dict(revision=''), dict(receipt=''), dict(content=''), dict(binding={'node':'other'}),
                       dict(outcome='INFRA'), dict(checks={'methods': {self.selector: 'F'}})):
            rec, *args = self.sample()
            rec.update(change)
            self.assertEqual(component_flow.evidence(rec, *args), [])
        rec, node, plan, source = self.sample()
        source['tools.py'] += b'\n'
        self.assertEqual(component_flow.evidence(rec, node, plan, source), [])

    def test_reject_ambiguous_observation_and_wrong_exception(self):
        for index, edit in ((0, dict(operation='unknown')), (0, dict(type='ValueError')),
                            (0, dict(previous_line=None)), (1, dict(check_ref=core.digest('other'))),
                            (1, dict(calls=[[1, 2, ['list'], 'tuple', ['str', 'int']]])),
                            (1, dict(calls=[[0, 2, ['list'], 'tuple', ['str', 'list']]]))):
            rec, *args = self.sample()
            rec['facts'][index].update(edit)
            self.assertEqual(component_flow.evidence(rec, *args), [])
        rec, *args = self.sample()
        rec['facts'].append(rec['facts'][1])
        self.assertEqual(component_flow.evidence(rec, *args), [])

    def test_reject_uncertain_bindings_and_reassignment(self):
        for options in (dict(before='emit = other\n'), dict(between='    span = items\n'),
                        dict(call='other(span, 1)'), dict(call='emit(span)'), dict(call='emit((span,), 2)'),
                        dict(call='emit(span, parts=span)'), dict(call='emit(span, *items)'),
                        dict(tools=self.tools.replace('left, right = parts', 'left, right = limit')),
                        dict(tools=self.tools.replace('    left,', '    if not parts: return\n    left,'))):
            with self.subTest(options=options):
                self.assertEqual(component_flow.evidence(*self.sample(**options)), [])

    def test_reject_test_only_helper(self):
        rec, node, plan, source = self.sample()
        source['tests/tools.py'] = source.pop('tools.py')
        for helper in plan['nodes'][:-1]:
            helper['file'] = 'tests/tools.py'
        rec['content'] = rec['content'].replace('from tools', 'from tests.tools')
        source['main.py'] = rec['content'].encode()
        rec['revision'] = core.revision(source)
        self.assertEqual(component_flow.evidence(rec, node, plan, source), [])

