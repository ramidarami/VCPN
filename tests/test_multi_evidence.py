"""Only authored, synthetic public checks run in these trace tests."""
import json
import unittest

from vcpn import call_contracts, core, diagnostics, navigation
from vcpn.local_verifier import LocalVerifier


NODE = dict(id='report', file='sample.py', symbol='report', goal='Report the current reading.',
            depends=['echo','first'], tests=['tests.test_example.Example'])
PLAN = {'nodes':[
    dict(id='echo', file='readings.py', symbol='echo', goal='Return the input.'),
    dict(id='first', file='readings.py', symbol='first', goal='Read the first item.'),
    NODE,
]}


def sample(body):
    return {
        'sample.py': b'from readings import echo, first\n\n' + body,
        'readings.py': b'def echo(value): return value\n\ndef first(rows): return rows[0]\n',
    }


def trace(body, tests):
    source = sample(body)
    source['tests/__init__.py'] = b''
    source['tests/test_example.py'] = b'import unittest\nfrom sample import report\n' + tests
    verifier = LocalVerifier()
    verifier.development_feedback = True
    verifier.trace_target = navigation.navigate_target(PLAN,NODE,source)
    if verifier(source,NODE['tests'],full=True)[1]!='SEMANTIC':
        raise AssertionError('Expected the synthetic comparison to fail')
    proof = dict(revision=verifier.last_revision, content=source['sample.py'].decode(),
                 facts=verifier.last_facts, checks=verifier.last_checks)
    logs = [f for f in proof['facts'] if isinstance(f,dict) and f['event']=='call_boundaries']
    return source, proof, logs


class MultiEvidenceTests(unittest.TestCase):
    def test_only_selected_single_invocations_on_each_failing_subtest(self):
        source, proof, logs = trace(b'''def report(rows, group):
    if group:
        picked = first(rows)
        for item in rows:
            if item == picked:
                return picked
        return None
    other = echo(rows)
    if other:
        return other
    return None
''', b'''class Example(unittest.TestCase):
    def test_paths(self):
        for data, group in (([912837], True), ('PRIVATE_INPUT', False)):
            with self.subTest(private_id=data):
                self.assertEqual(report(data,group), 'PRIVATE_EXPECTED')
    def test_pass(self):
        self.assertIsNone(report([],False))
    def test_ambiguous(self):
        self.assertEqual(report(False,False),report(True,False))

class Unselected(unittest.TestCase):
    def test_other(self):
        self.assertEqual(report(3.25,False), 'PRIVATE_OTHER')
''')
        self.assertEqual([log['calls'] for log in logs],
                         [[[1,3,['list'],'int',[]]], [[0,8,['str'],'str',[]]]])
        self.assertEqual([log['executed'] for log in logs], [[2,3,4,5,6],[2,8,9,10]])
        left, right = call_contracts.evidence(proof,NODE,PLAN,source)
        self.assertIn('Failing path 1.',left)
        self.assertIn('line 5: if item == picked',left)
        self.assertNotIn('other',left)
        self.assertIn('Failing path 2.',right)
        self.assertIn('line 9: if other',right)
        self.assertNotIn('picked',right)
        self.assertEqual(call_contracts.observed_helpers(proof,NODE,PLAN,source),
                         ['readings.py::echo','readings.py::first'])
        exported = json.dumps([proof['facts'],left,right]).lower()
        for value in ('private','912837','test_paths','test_example','unselected'):
            self.assertNotIn(value,exported)

    def test_shared_call_site_keeps_types_and_visited_guards_together(self):
        source, proof, logs = trace(b'''def report(value, reverse):
    current = echo(value)
    if reverse:
        if current:
            return current
    if current is not None:
        return current
''', b'''class Example(unittest.TestCase):
    def test_one(self):
        self.assertIsNone(report(123,True))
    def test_two(self):
        self.assertIsNone(report("PRIVATE",False))
''')
        self.assertEqual(len(logs),2)
        for i,label in enumerate(('test_one','test_two')):
            self.assertEqual(logs[i]['check_ref'],core.digest('tests.test_example.Example.'+label))
            self.assertTrue(any(isinstance(f,dict) and f.get('event')=='return_path'
                                and f.get('check_ref')==logs[i]['check_ref'] for f in proof['facts']))
        left, right = call_contracts.evidence(proof,NODE,PLAN,source)
        self.assertIn('Public check test_one.',left)
        self.assertIn('Public check test_two.',right)
        self.assertIn('value [int]',left)
        self.assertIn('line 4: if current',left)
        self.assertNotIn('line 6:',left)
        self.assertIn('value [str]',right)
        self.assertIn('line 6: if current is not None',right)
        self.assertNotIn('line 4:',right)
        self.assertFalse(call_contracts.evidence(dict(proof,revision='stale'),NODE,PLAN,source))
        self.assertFalse(call_contracts.evidence(dict(proof,content='stale'),NODE,PLAN,source))

    def test_general_and_helper_observations_share_the_wire_limit(self):
        _, proof, logs = trace(b'''def report(value):
    if value == 0:
        return echo(value)
    if value == 1:
        return value
    if value == 2:
        return value
    if value == 3:
        return value
    if value == 4:
        return value
    if value == 5:
        return value
    if value == 6:
        return value
    return value
''', b'''class Example(unittest.TestCase):
    def test_exits(self):
        for value in range(8):
            with self.subTest(i=value):
                self.assertIsNone(report(value))
''')
        self.assertEqual(len(proof['facts']),8)
        self.assertEqual(logs,[dict(event='call_boundaries',executed=[2,3],
                                    calls=[[0,3,['int'],'int',[]]])])
        self.assertTrue(all(diagnostics.valid_fact(f) for f in proof['facts']))
        excessive = proof['facts'] + logs
        self.assertFalse(diagnostics.split_facts('VCPN_DIAG '+json.dumps(excessive))[0])

    def test_shared_lines_with_different_types_and_repeated_loop_calls(self):
        source, proof, logs = trace(b'''def report(values):
    for item in values:
        result = echo(item)
        if result is None:
            return None
    return result
''', b'''class Example(unittest.TestCase):
    def test_many(self):
        for values in ([7]*12+["PRIVATE"],[True,True]):
            with self.subTest(data=values):
                self.assertIsNone(report(values))
''')
        self.assertEqual(logs[0]['executed'],logs[1]['executed'])
        self.assertEqual([len(log['calls']) for log in logs],[2,1])
        rows = call_contracts.evidence(proof,NODE,PLAN,source)
        self.assertEqual(len(rows),3)
        for row, kind in zip(rows,('int','str','bool')):
            self.assertIn(f'value [{kind}]',row)
        self.assertNotIn('Later syntax',rows[0])
        self.assertNotIn('Later syntax',rows[1])
        self.assertIn('line 4: if result is None',rows[2])
        self.assertNotIn('return result',rows[2])

    def test_saturated_logs_preserve_a_general_diagnosis(self):
        _, proof, logs = trace(b'''def report(data):
    return echo(data)
''', b'''class Example(unittest.TestCase):
    def test_many(self):
        for value in (True,1,2.0,'word',b'bytes',[],{},()):
            with self.subTest(value=value):
                self.assertIsNone(report(value))
''')
        self.assertEqual(len(proof['facts']),8)
        self.assertEqual(len(logs),7)
        self.assertEqual(proof['facts'][0]['event'],'return_path')
        self.assertEqual(len({log['calls'][0][3] for log in logs}),7)

    def test_legacy_record_and_invalid_or_ambiguous_observations(self):
        source = sample(b'''def report(data):
    current = echo(data)
    return echo(first(data))
''')
        log = dict(event='call_boundaries',executed=[2,3],calls=[[0,2,['list'],'list',[]]])
        def render(*facts):
            proof = dict(revision=core.revision(source),content=source['sample.py'].decode(),facts=facts)
            return call_contracts.evidence(proof,NODE,PLAN,source)
        single, = render(log)
        self.assertIn('Line 2, readings.py::echo.',single)
        self.assertNotIn('Failing path 1.',single)
        self.assertEqual(render(log,log),[single])
        self.assertFalse(render(*([log]*9)))
        self.assertFalse(render(dict(log,executed=[2,3,4])))
        self.assertFalse(render(dict(log,calls=[[0,3,['list'],'list',[]]])))
        self.assertFalse(render(dict(log,calls=[[0,2,[],'list',[]]])))
        for bad in (dict(log,private='PRIVATE'),dict(log,executed=[3]),
                    dict(log,calls=[[0,2,['PRIVATE'],'list',[]]]),dict(log,calls=log['calls']*11)):
            self.assertFalse(diagnostics.valid_fact(bad))
            self.assertFalse(render(log,bad))
            self.assertFalse(diagnostics.split_facts('VCPN_DIAG '+json.dumps([log,bad]))[0])

    def test_no_loop_lineage_when_a_later_iteration_can_see_another_binding(self):
        for change in (b'current = row',b'current[0] = row',b'current.clear()',b'del current'):
            source = sample(b'''def report(data):
    current = echo(data)
    for row in data:
        if row == current:
            break
        ''' + change + b'\n    return current\n')
            log = dict(event='call_boundaries',executed=[2,3,4,5,7],calls=[[0,2,['list'],'list',[]]])
            proof = dict(revision=core.revision(source),content=source['sample.py'].decode(),facts=[log])
            row, = call_contracts.evidence(proof,NODE,PLAN,source)
            self.assertNotIn('Later syntax',row)

    def test_no_link_through_a_same_line_rebind_or_out_of_a_loop_branch(self):
        for body, line, visited in (
            (b'''def report(data):
    current = echo(data); current = None
    if current:
        return current
''',2,[2,3]),
            (b'''def report(data):
    for row in data:
        if row:
            current = echo(row)
        if current:
            return current
''',4,[2,3,4,5,6])):
            source = sample(body)
            log = dict(event='call_boundaries',executed=visited,calls=[[0,line,['list'],'list',[]]])
            proof = dict(revision=core.revision(source),content=source['sample.py'].decode(),facts=[log])
            row, = call_contracts.evidence(proof,NODE,PLAN,source)
            self.assertNotIn('Later syntax',row)
