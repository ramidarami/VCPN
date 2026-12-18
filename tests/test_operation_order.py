"""Synthetic source and line receipts. No code in the examples is executed."""
import json
from textwrap import dedent, indent
import unittest

from vcpn import core, operation_order


DEPENDENCY = dict(id='policy', file='policy.py', symbol='nominate')
NODE = dict(id='run', file='report.py', symbol='publish', depends=['policy'])
PLAN = {'nodes': [DEPENDENCY, NODE]}
HEADER = 'from policy import nominate as choose\n\ndef publish(rows, other):\n'
MATCH = """
    key = choose(rows)
    if key is not None:
        for entry in rows:
            if entry['code'] == key and entry['stock'] >= 129837:
                return key
    return None
"""
LOOKUP = """
    table = {x.ref: x for x in rows}
    tag = choose(items=rows)
    if tag is not None and not table[tag].get('archived'):
        return tag
    return None
"""


def trace(*lines):
    return dict(event='return_path', executed=list(lines), line=lines[-1], branch=None)


def example(body, *facts, header=HEADER):
    module = header + indent(dedent(body).strip(), '    ') + '\n'
    source = {'report.py': module.encode(),
              'policy.py': b'def nominate(items):\n    return items[0].ref\n',
              'tests/test_private.py': b'NEVER_PARSE_THIS = '}
    record = dict(revision=core.revision(source), content=module, facts=list(facts),
                  checks={'methods': {'do_not_quote_check_name': 'F'}, 'subtests': {}})
    return record, NODE, PLAN, source


def observe(body, *facts, **kwargs):
    return operation_order.evidence(*example(body, *facts, **kwargs))


class OperationOrderTests(unittest.TestCase):
    def test_only_writes_that_cannot_reach_the_next_iteration_are_ignored(self):
        body = MATCH.replace('return key', 'key = other\n                break')
        receipt = trace(2,3,4,5,6,7,8)
        self.assertEqual(len(observe(body,receipt)),1)
        for exit_stmt in ('continue','pass','if other: break'):
            self.assertFalse(observe(body.replace('break',exit_stmt),receipt))
        # A rebind before the guard invalidates the association, even with a terminal exit.
        before = body.replace('            if entry', '            key = other\n            if entry')
        self.assertFalse(observe(before,trace(2,3,4,5,6,7,8,9)))

    def test_match_and_guard_use_one_visited_loop_and_two_different_fields(self):
        path = trace(2, 3, 4, 5, 7)
        calls = dict(event='call_boundaries', executed=path['executed'],
                     calls=[[0, 2, ['list'], 'str', []]])
        row, = observe(MATCH, path, calls, path)
        self.assertEqual((row['stage'], row['helper'], row['field'], row['collection']),
                         ('after', 'policy.py::nominate', 'stock', 'rows'))
        self.assertEqual((row['call'], row['guard']), (2, 5))
        self.assertIn('code', row['message'])
        self.assertIn('Coverage', row['message'])
        for private in ('129837', 'do_not_quote_check_name', 'NEVER_PARSE_THIS'):
            self.assertNotIn(private, json.dumps(row))
        self.assertFalse(observe(MATCH, path, dict(calls, calls=[[1, 2, [], 'str', []]])))

    def test_do_not_merge_paths_or_require_a_different_paths_call_receipt(self):
        first = trace(2, 3, 7)
        second = trace(3, 4, 5, 7)
        unrelated = dict(event='call_boundaries', executed=first['executed'],
                         calls=[[0, 2, ['list'], 'NoneType', []]])
        self.assertFalse(observe(MATCH, first, second, unrelated))
        self.assertFalse(observe(MATCH, unrelated))
        self.assertEqual(len(observe(MATCH, first, unrelated, trace(2, 3, 4, 5, 7))), 1)
        self.assertFalse(observe(MATCH, trace(2, 3, 5, 7)))
        self.assertFalse(observe(MATCH, trace(2, 3, 4, 5, 8)))
        self.assertFalse(observe(MATCH, trace(2, 3, 4, 5, 5, 7)))

    def test_index_must_map_the_helper_input_to_the_original_members(self):
        path = trace(2, 3, 4, 6)
        row, = observe(LOOKUP, path)
        self.assertEqual((row['field'], row['stage'], row['call'], row['guard']),
                         ('archived', 'after', 3, 4))
        self.assertIn('table', row['message'])
        for changed in ('x.ref: x for x in other', 'x.ref: other for x in rows',
                        'x.ref: transform(x) for x in rows', 'other: x for x in rows'):
            with self.subTest(changed=changed):
                self.assertFalse(observe(LOOKUP.replace('x.ref: x for x in rows', changed), path))
        self.assertFalse(observe(LOOKUP, trace(3, 4, 6)))
        self.assertFalse(observe(LOOKUP.replace('table[tag]', 'table[other]'), path))
        lines = LOOKUP.splitlines()
        lines[1], lines[2] = lines[2], lines[1]
        later, = observe('\n'.join(lines).replace('table[tag]', 'table.get(tag)'), path)
        self.assertEqual((later['field'], later['call'], later['guard']), ('archived', 2, 4))

    def test_eager_candidate_filter_is_distinct_from_a_later_lookup(self):
        body = """
            clean = [r for r in rows if r.region in other and not r.get('expired')]
            choice = choose(clean)
            if clean[choice]['visible']:
                return choice
            return None
        """
        rows = observe(body, trace(2, 3, 4, 6))
        self.assertEqual([(r['stage'], r['guard'], r['field']) for r in rows],
                         [('before', 2, 'region'), ('before', 2, 'expired'), ('after', 4, 'visible')])
        self.assertTrue(all(r['call'] == 3 and r['collection'] == 'clean' for r in rows))
        for edit in (body.replace('choose(clean)', 'choose(other)'),
                     body.replace('clean = [', 'clean = (').replace("expired')]", "expired'))"),
                     body.replace('r.region', 'other.region').replace('r.get', 'other.get')):
            self.assertFalse(observe(edit, trace(2, 3, 6)))

    def test_rebinding_dynamic_fields_other_filters_and_unrelated_conditions_abstain(self):
        path = trace(2, 3, 4, 5, 7)
        for old, new in [('in rows', 'in other'), ("entry['stock']", "other['stock']"),
                         ("entry['stock']", 'entry[other]'), ('and', 'or'),
                         ('== key', '== other'), ('== key', '!= key'),
                         ('choose(rows)', 'select(rows)'), ('choose(rows)', 'choose(other)'),
                         ('key = choose(rows)', 'key = wrapper(choose(rows))'),
                         ('key = choose(rows)', 'key = choose(rows) if other else None')]:
            with self.subTest(new=new):
                self.assertFalse(observe(MATCH.replace(old, new), path))
        for change in ('tag = other', 'rows = other', 'table = other', 'table[tag] = other',
                       'del tag', 'mutate(table)', 'table.clear()', 'alias = table'):
            with self.subTest(change=change):
                changed = LOOKUP.replace('    if tag', '    '+change+'\n    if tag')
                self.assertFalse(observe(changed, trace(2, 3, 4, 5, 7)))

    def test_shadowed_or_unresolved_dependencies_are_never_inferred_by_name(self):
        for header in (HEADER.replace('policy', 'different'), HEADER.replace('other', 'choose'),
                       HEADER.replace('as choose', ''), 'from policy import *\n'+HEADER,
                       'choose = fallback\n'+HEADER, HEADER+'    choose = other\n',
                       'from extension import nominate as choose\n'+HEADER):
            with self.subTest(header=header):
                self.assertFalse(observe(MATCH, trace(2, 3, 4, 5, 7), header=header))
        record, node, plan, src = example(MATCH, trace(2, 3, 4, 5, 7))
        self.assertFalse(operation_order.evidence(record, dict(node, depends=[]), plan, src))
        tests = dict(DEPENDENCY, file='tests/policy.py')
        self.assertFalse(operation_order.evidence(record, node, {'nodes':[tests, node]}, src))

    def test_revision_covers_helper_data_files_and_exact_module_content(self):
        record, node, plan, src = example(LOOKUP, trace(2, 3, 4, 6))
        bound = dict(record, binding={'node':node['id']}, receipt=record['revision'])
        self.assertTrue(operation_order.evidence(bound, node, plan, src))
        for changed in (dict(record, revision='stale'), dict(record, content=record['content']+' '),
                        dict(record, binding={'node':'elsewhere'}), dict(record, receipt='stale'),
                        dict(record, outcome='PASS'), dict(record, facts=[]),
                        dict(record, checks={'methods': {'x':'P'}, 'subtests': {}})):
            with self.subTest(changed=changed):
                self.assertFalse(operation_order.evidence(changed, node, plan, src))
        for changed in (dict(src, data=b''), {**src, 'policy.py': src['policy.py']+b'\n'},
                        {**src, 'tests/test_private.py': b'something else'}):
            self.assertFalse(operation_order.evidence(record, node, plan, changed))

    def test_membership_needs_the_returned_key_and_the_same_index(self):
        member = LOOKUP.replace("not table[tag].get('archived')", 'tag in table')
        path = trace(2, 3, 4, 6)
        row, = observe(member, path)
        self.assertEqual((row['stage'], row['field'], row['guard']), ('after', 'ref', 4))
        self.assertIn('membership', row['message'])
        self.assertFalse(observe(member.replace('tag in table', 'tag in other'), path))
        self.assertFalse(observe(member.replace('tag in table', 'other in table'), path))
        direct, = observe(member.replace('tag in table', 'tag not in rows'), path)
        self.assertIsNone(direct['field'])

    def test_local_dependency_binding_and_ambiguous_scopes(self):
        header = 'def nominate(rows):\n    return rows[0]\n\ndef publish(rows, other):\n'
        local = dict(DEPENDENCY, file=NODE['file'])
        plan = {'nodes': [local, NODE]}
        for prefix in ('', 'nominate = override\n', 'def nominate(rows): pass\n'):
            record, node, _, src = example(MATCH.replace('choose', 'nominate'),
                                           trace(2, 3, 4, 5, 7), header=prefix + header)
            rows = operation_order.evidence(record, node, plan, src)
            if prefix:
                self.assertFalse(rows)
            else:
                self.assertEqual(rows[0]['helper'], 'report.py::nominate')
        for prefix in ('globals()["choose"] = other', 'def choose(rows): return 0',
                       'choose = other', 'exec(other)'):
            with self.subTest(prefix=prefix):
                self.assertFalse(observe(MATCH, trace(2, 3, 4, 5, 6, 8),
                                         header=HEADER+'    '+prefix+'\n'))

    def test_no_repeated_call_in_loop_or_ambiguous_statement_order(self):
        body = """
            for entry in rows:
                token = choose(rows)
                if entry.name == token and entry.enabled:
                    return token
            return None
        """
        self.assertFalse(observe(body, trace(2, 3, 4, 6)))
        repeated = MATCH.replace('key = choose(rows)', 'key = choose(rows); key = other')
        self.assertFalse(observe(repeated, trace(2, 3, 4, 5, 7)))

    def test_short_circuit_does_not_witness_a_separate_line(self):
        body = """
            if other:
                key = choose(rows)
                for entry in rows:
                    if (key == entry.code and
                            entry.enabled):
                        return key
            return None
        """
        self.assertFalse(observe(body, trace(2, 3, 4, 5, 8)))
        row, = observe(body, trace(2, 3, 4, 5, 6, 8))
        self.assertEqual((row['call'], row['guard']), (3, 6))

    def test_nested_condition_must_be_under_the_match(self):
        body = """
            key = choose(rows)
            for entry in rows:
                if key == entry.code:
                    if not entry.get('disabled'):
                        return key
            return None
        """
        row, = observe(body, trace(2, 3, 4, 5, 7))
        self.assertEqual((row['field'], row['guard']), ('disabled', 5))
        independent = body.replace("                    if not", "                    pass\n                if not")
        self.assertFalse(observe(independent, trace(2, 3, 4, 5, 6, 8)))
