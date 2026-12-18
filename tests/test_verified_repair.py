"""Exercise the real dispatch and promotion logic with offline receipts."""
import ast
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_navigation_candidate import Model
from vcpn import cli, core, diagnostics
from vcpn.verified_repair import propose


BODY = """    size = len(entries)
    buckets = [[] for index in range(size)]
    for label, value in entries:
        buckets[label].append(value)
    out = []
    for value in buckets[requested]:
        out.append(value)
    return out"""
CORRECTED = (BODY.replace('[[] for index in range(size)]','{index: [] for index in range(size)}')
                 .replace('buckets[label]','buckets.setdefault(label, [])')
                 .replace('buckets[requested]','buckets.get(requested, [])'))
FALLBACK = """    return [value for label, value in entries if label == requested]"""
MODULE = "def group(entries, requested):\n"
SELECTOR = 'tests.test_group.test_cases'


def fact(text):
    operation = next(n for n in ast.walk(ast.parse(text)) if isinstance(n,ast.Call)
                     and isinstance(n.func,ast.Attribute) and n.func.attr=='append'
                     and isinstance(n.func.value,ast.Subscript))
    return diagnostics.exception_fact('TypeError',operation.lineno,operation,
                                      'list indices must be integers or slices, not str')


class Receipt:
    def __init__(self, correction='PASS'):
        self.correction = correction
        self.seen = []
        self.trace_target = None

    def __call__(self, source, selectors, full):
        self.assert_shape(source)
        text = source['main.py'].decode().rstrip()
        self.seen.append((text,tuple(selectors),full))
        self.last_revision = core.revision(source)
        self.last_selections = {name:[name] for name in selectors}
        self.last_facts = []
        if text == MODULE+BODY:
            self.last_facts = [fact(text)]
            status, marks = 'SEMANTIC', {'one':'P','two':'E'}
        elif text == MODULE+CORRECTED:
            status = self.correction
            marks = {'one':'P','two':'P'} if status=='PASS' else {'one':'E','two':'P'}
            if status=='STALE':
                self.last_revision = 'stale'
                status,marks = 'PASS',{'one':'P','two':'P'}
            if status=='TRUNCATED':
                status,marks = 'PASS',{'one':'P'}
        elif text == MODULE+FALLBACK:
            status, marks = 'PASS', {'one':'P','two':'P'}
        else:
            raise AssertionError('Unrecorded candidate revision')
        self.last_checks = {'methods':{name:'P' if status=='PASS' else 'F' for name in selectors},'subtests':marks}
        return status=='PASS',status,'synthetic revision-bound receipt'

    @staticmethod
    def assert_shape(source):
        if 'return ' not in source['main.py'].decode():
            raise AssertionError('Unexpected source')


class VerifiedRepair(unittest.TestCase):
    def state(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)/'workspace'
        root.mkdir()
        (root/'main.py').write_bytes((MODULE+'    pass\n').encode())
        plan = {'nodes':[dict(id='group',file='main.py',symbol='group',goal='Group values by name.',
                             depends=[],tests=[SELECTOR])]}
        state = core.State.init(root,plan)
        self.addCleanup(state.db.close)
        return state,plan['nodes'][0]

    def test_cli_correction_makes_and_promotes_a_different_body_without_retry(self):
        state,_ = self.state()
        model,verifier = Model([BODY]),Receipt()
        args = cli.build_parser().parse_args(['run','--provider','ollama','--model','fixture',
                                             '--sandbox','hyperv','--verified-local-service'])
        with patch.object(cli,'choose_verifier',return_value=verifier), patch.object(cli,'ollama_adapter',return_value=model):
            self.assertEqual(cli.execute(args,state),0)
        self.assertEqual(state.snapshot()['main.py'].decode().rstrip(),MODULE+CORRECTED)
        self.assertEqual(state.get()['calls'],1)
        self.assertEqual(state.get()['output_tokens'],3)
        trial, = [e for e in state.events() if e['kind']=='VERIFIED_REPAIR_TRIAL']
        self.assertNotEqual(trial['base'],trial['candidate_revision'])
        self.assertEqual(trial['remaining_attempts'],2)
        self.assertEqual([row[1:] for row in verifier.seen],[((SELECTOR,),True)]*2)

    def test_failed_correction_preserves_the_original_packets_and_budget(self):
        prompts = []
        for mode, protected in (('A',False),('D',True)):
            state,_ = self.state()
            model,verifier = Model([BODY,FALLBACK]),Receipt('SEMANTIC')
            self.assertTrue(core.run(state,model,mode=mode,max_attempts=2,verifier=verifier,
                                     navigator=True,control_retries=mode=='A',verified_repair=protected))
            self.assertEqual(state.get()['calls'],2)
            self.assertEqual(state.snapshot()['main.py'].decode().rstrip(),MODULE+FALLBACK)
            prompts.append([core.model_messages(text) for text in model.prompts])
            if protected:
                self.assertTrue(any(e['kind']=='VERIFIED_REPAIR_DECLINED' for e in state.events()))
                self.assertEqual(len(verifier.seen),3)
        self.assertEqual(prompts[0],prompts[1])

    def test_stale_receipt_stops_before_promotion_or_additional_dispatch(self):
        state,_ = self.state()
        model = Model([BODY])
        self.assertFalse(core.run(state,model,verifier=Receipt('STALE'),navigator=True,verified_repair=True))
        self.assertEqual(state.get()['calls'],1)
        self.assertFalse(any(e['kind']=='NODE_DONE' for e in state.events()))
        self.assertEqual(state.snapshot()['main.py'].decode().rstrip(),MODULE+'    pass')

    def test_pass_missing_original_check_is_declined(self):
        state,_ = self.state()
        model = Model([BODY,FALLBACK])
        self.assertTrue(core.run(state,model,verifier=Receipt('TRUNCATED'),navigator=True,verified_repair=True))
        self.assertEqual(state.get()['calls'],2)
        self.assertTrue(any(e['kind']=='VERIFIED_REPAIR_DECLINED' and e['reason']=='REGRESSION' for e in state.events()))

    def test_shape_escape_and_missing_types_cannot_trigger_a_rewrite(self):
        _,node = self.state()
        safe = MODULE+BODY
        self.assertEqual(propose({'main.py':safe.encode()},node,[fact(safe)])[1].rstrip(),MODULE+CORRECTED)
        for modified in (safe.replace('return out','return buckets'),
                         safe.replace('out = []','out = list(buckets)'),
                         safe.replace('out = []','out = []\n    buckets = []')):
            self.assertIsNone(propose({'main.py':modified.encode()},node,[fact(modified)]))
        self.assertIsNone(propose({'main.py':safe.encode()},node,[{**fact(safe),'operand_types':[]}]))
        self.assertIsNone(propose({'main.py':safe.encode()},node,[{**fact(safe),'line':99}]))

    def test_import_uses_observed_name_and_keeps_docstring(self):
        _,node = self.state()
        source=MODULE+'    """Serialize a value."""\n    return json.dumps(entries)\n'
        observed=diagnostics.exception_fact('NameError',3,None,"name 'json' is not defined")
        rule,text=propose({'main.py':source.encode()},node,[observed])
        self.assertEqual(rule,'missing_stdlib_import')
        self.assertIn('"""Serialize a value."""\n    import json\n    return',text)
        self.assertIsNone(propose({'main.py':source.encode(),'json.py':b''},node,[observed]))
        self.assertIsNone(propose({'main.py':('json = None\n'+source).encode()},node,[observed]))
        self.assertIsNone(propose({'main.py':source.encode()},node,[{**observed,'line':2}]))

    def test_exact_ratio_requires_comparison_only_and_paired_path_evidence(self):
        _,node=self.state()
        body=MODULE+'    value = entries / requested\n    return value > 1\n'
        evidence='Integer division at function line 2 on different passing and failing paths.'
        source={'main.py':body.encode()}
        self.assertEqual(propose(source,node,[evidence])[0],'exact_integer_ratio_comparison')
        self.assertIsNone(propose(source,node,[]))
        self.assertIsNone(propose({'main.py':body.replace('value > 1','value').encode()},node,[evidence]))
        self.assertIsNone(propose(source,node,[evidence.replace('line 2','line 8')]))

    def test_graph_rules_are_anchored_to_the_observed_operation(self):
        _,node=self.state()
        body=MODULE+(
            '    universe = set(entries)\n'
            '    universe.update(requested)\n'
            '    links = {key: set() for key in universe}\n'
            '    for tail, heads in entries.items():\n'
            '        for head in heads:\n'
            '            if head not in links[tail]:\n'
            '                links[head].add(tail)\n'
            '    return [key for key in universe if not links[key]]\n')
        source={'main.py':body.encode()}
        reverse='Graph observation reverse_membership at function line 7 only on the failing path.'
        domain='Graph observation outside_mapping_seed at function line 9 only on the failing path.'
        rule,changed=propose(source,node,[reverse,domain])
        self.assertEqual(rule,'reverse_membership')
        self.assertIn('if tail not in links[head]:',changed)
        self.assertIsNone(propose(source,node,[reverse.replace('line 7','line 8')]))
        rule,changed=propose({'main.py':changed.encode()},node,[domain])
        self.assertEqual(rule,'outside_mapping_seed')
        self.assertIn('if _vcpn_domain_key in entries',changed)
        compile(changed,'fixture','exec')

    def test_numerical_prefix_observation_needs_the_window_dataflow(self):
        _,node=self.state()
        body=MODULE+(
            '    for start in range(len(entries)):\n'
            '        total = 0\n'
            '        for end in range(start + requested, len(entries) + 1):\n'
            '            total += entries[end - 1]\n'
            '            width = end - start\n'
            '            mean = total / width\n'
            '    return mean\n')
        evidence='Numeric observation accumulator_prefix at function line 5 on the failing path.'
        rule,changed=propose({'main.py':body.encode()},node,[evidence])
        self.assertEqual(rule,'accumulator_prefix')
        self.assertIn('total = sum(entries[start:start + requested - 1])',changed)
        self.assertIsNone(propose({'main.py':body.encode()},node,[]))

    def test_tie_correction_requires_observation_and_explicit_order(self):
        _,node=self.state()
        body=MODULE+"""    for i in range(n):
        tag = entries[i][0]
        wt = entries[i][1]
        gain = entries[i][2]
        for j in range(limit):
            best = chart[i][j]
            if j >= wt:
                old = chart[i][j - wt]
                if old != empty:
                    score = old + gain
                    if score > best:
                        best = score
            chart[i + 1][j] = best
    for i in range(n - 1, -1, -1):
        if chart[i + 1][pos] == chart[i][pos]:
            continue
        tag = entries[i][0]
        wt = entries[i][1]
        gain = entries[i][2]
        out.append(tag)
        pos -= wt
    return sorted(out)
"""
        from vcpn.numeric_shapes import tie_sites
        _,comparison,_,_=next(tie_sites(ast.parse(body).body[0]))
        mark=f'Numeric observation tied_dp_value at function line {comparison.lineno} on the failing path.'
        source={'main.py':body.encode()}
        self.assertIsNone(propose(source,node,[mark]))
        node['goal']='Choose the lexicographically smallest sorted list when primary scores tie.'
        self.assertIsNone(propose(source,node,[]))
        rule,changed=propose(source,node,[mark])
        self.assertEqual(rule,'lexicographic_subset_tie')
        self.assertIn('score == best',changed)
        self.assertIn('chart[i][pos - entries[i][1]] + entries[i][2]',changed)
        compile(changed,'test fixture','exec')


if __name__=='__main__':
    unittest.main()
