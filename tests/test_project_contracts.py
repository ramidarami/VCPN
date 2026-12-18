"""Contract tests use standard-library functions, inert source, and simulated receipts."""
import ast
import io
import json
import operator
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_navigation_candidate import Model
from vcpn import contracts, core, diagnostics, properties
from vcpn._test_script import OBSERVATION_SCRIPT

DEV = 'tests.test_public.Case.test_rule'
SENTINEL = 'probe-not-for-prompts'
RO = dict(kind='readonly', args=[[SENTINEL, 'one']])
ORDER = dict(kind='order_independent', args=[[SENTINEL, 'one']], arg=0)
BASE = dict(id='norm', file='mod.py', symbol='format_items', tests=[DEV], goal='Normalize the collection.')
SOURCE = {'mod.py': b'def format_items(items):\n    pass\n'}
ADAPT = dict(verified_repair=True, repair_policy='adaptive', navigator=True)


class Relations(unittest.TestCase):
    def test_lazy_return_cannot_certify_readonly(self):
        with self.assertRaises(unittest.SkipTest):
            properties.check_relation(iter, RO)

    def test_second_call_cannot_rewrite_the_first_observation(self):
        scratch = []
        def reuse(items):
            scratch[:] = items
            return scratch
        self.assertFalse(properties.check_relation(reuse, ORDER))
        self.assertFalse(properties.check_relation(reuse, dict(ORDER, kind='duplicate_insensitive')))

    def test_path_measurements_never_substitute_for_checks(self):
        program = ('def route(x):\n    if x:\n        return x\n    else:\n        return 0\n'
                   '    def inner():\n        if x:\n            return 2\n')
        self.assertEqual(diagnostics.branch_entries(ast.parse(program), 'route'),{3,5})
        marker = 'VCPN_VISITS 1 1 2\n'
        self.assertEqual(diagnostics.split_visits(marker)[0],dict(calls=1,reached=1,total=2))
        for report in ('', marker*2, 'VCPN_VISITS 0 1 2', 'VCPN_VISITS 3 5 2'):
            self.assertIsNone(diagnostics.split_visits(report)[0])

    def test_public_semantics_with_standard_library(self):
        check = properties.check_relation
        self.assertTrue(check(sorted, RO))
        self.assertFalse(check(list.sort, RO))
        self.assertFalse(check(list.reverse, RO))
        self.assertTrue(check(sorted, ORDER))
        self.assertFalse(check(tuple, ORDER))
        dup = dict(kind='duplicate_insensitive', arg=0, args=[[1, 4, 3]])
        self.assertTrue(check(max, dup))
        self.assertFalse(check(sum, dup))
        idem = dict(kind='idempotent', args=[-2])
        self.assertTrue(check(abs, idem))
        self.assertFalse(check(operator.neg, idem))
        mono = dict(kind='nondecreasing', args=[0], arg=0)
        self.assertTrue(check(operator.pos, mono))
        self.assertFalse(check(operator.neg, mono))
        self.assertFalse(check(operator.itemgetter(0), dict(ORDER, args=[[True, 1]])))

    def test_no_invented_expectations_and_no_degenerate_inputs(self):
        for rules in ([], [RO, RO], [dict(RO, expected=42)], [dict(ORDER, arg=True)],
                      [dict(ORDER, args=[[]])], [dict(ORDER,args=[[2,2]])],
                      [dict(RO, args=[])], [dict(RO, args=[float('inf')])], [dict(kind='unknown')]):
            with self.subTest(rules=rules), self.assertRaises(core.VCPNError):
                core.validate_plan(dict(nodes=[dict(BASE, properties=rules)]), SOURCE)

    def test_guest_entry_and_case_ids(self):
        specs = list(properties.probes([dict(BASE,properties=[ORDER,RO])]))
        self.assertIs(properties.instrument(OBSERVATION_SCRIPT, ()), OBSERVATION_SCRIPT)
        script = properties.instrument(OBSERVATION_SCRIPT, specs)
        compile(diagnostics.instrument(script, ('mod.py','format_items',set())), '<guest>', 'exec')
        self.assertLess(script.index('_add_probes(json'), script.index('n=combined.countTestCases()'))
        for fn, fails, errors in ((sorted, 0, 0), (list.reverse, 1, 0), (tuple, 1, 0), (operator.index, 0, 2)):
            suite = unittest.TestSuite()
            seen = set()
            properties._add_probes(specs, suite, seen)
            mod = SimpleNamespace(__file__='mod.py',format_items=fn)
            with patch('importlib.import_module',return_value=mod):
                result = unittest.TextTestRunner(stream=io.StringIO()).run(suite)
            self.assertEqual((len(result.failures),len(result.errors)), (fails,errors))
            self.assertEqual(seen, {s[0] for s in specs})


class Receipts:
    """Never import, compile or execute draft files."""
    def __init__(self, marks):
        self.marks=iter(marks)
        self.seen=[]

    def __call__(self, source, selectors, full):
        mark=next(self.marks)
        self.last_revision=core.revision(source)
        self.seen.append((self.last_revision,tuple(self.project_probes),full))
        self.last_selections={s:[s] for s in selectors}
        methods=dict.fromkeys(selectors,'P')
        if mark=='infra':
            return False,'INFRA','test infrastructure unavailable'
        if mark=='stale':
            self.last_revision='outdated'
        if mark!='missing':
            methods.update({p[0]:m for p,m in zip(self.project_probes,mark)})
        if mark=='regress':
            methods.update(dict.fromkeys([p[0] for p in self.project_probes],'P'))
            methods[selectors[0]]='F'
        self.last_checks={'methods':methods,'subtests':{}}
        self.last_facts=[]
        ok=set(methods.values())=={'P'}
        return ok, 'PASS' if ok else 'SEMANTIC', SENTINEL


class Governance(unittest.TestCase):
    def state(self, node, extra=()):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root=Path(folder.name)
        (root/'mod.py').write_bytes(SOURCE['mod.py']+(b'\ndef second(items):\n    pass\n' if extra else b''))
        state=core.State.init(root,dict(nodes=[node,*extra], project='Lifecycle', objective='Keep the original purpose'))
        self.addCleanup(state.db.close)
        return state

    def test_architecture_blocks_even_when_examples_pass(self):
        state=self.state(dict(BASE,architecture=dict(requires_calls=['sorted'])))
        model=Model(['    return items','    return sorted(items)'])
        verifier=Receipts(['',''])
        self.assertTrue(core.run(state,model,verifier=verifier,**ADAPT))
        prompts=model.prompts
        self.assertIn('Keep the original purpose',prompts[0])
        self.assertIn('requires direct calls sorted',prompts[0])
        self.assertNotIn('Missing direct call',prompts[0])
        self.assertIn('Missing direct call: sorted',prompts[1])
        self.assertNotIn(SENTINEL,str(prompts))
        requests=[r for r in state.events() if r['kind']=='REQUEST']
        self.assertEqual(requests[1]['observation_revision'],verifier.seen[0][0])
        self.assertEqual(requests[1]['strategy'],'repair')
        self.assertEqual(requests[1]['edit_revision'],verifier.seen[0][0])
        self.assertIn('return sorted',state.snapshot()['mod.py'].decode())

    def test_equal_initial_and_selective_retry(self):
        histories=[]
        for options in (dict(navigator=True,mode='A',control_retries=True),ADAPT):
            state=self.state(dict(BASE,properties=[ORDER]))
            model=Model(['    return list(items)','    return sorted(items)'])
            self.assertTrue(core.run(state,model,verifier=Receipts(['F','P']),**options))
            self.assertNotIn(SENTINEL,str(model.prompts))
            histories.append(model.prompts)
        a,d=histories
        self.assertEqual(a[0],d[0])
        self.assertNotIn('Observed contract violations',a[1])
        self.assertIn('Observed contract violations',d[1])
        self.assertIn('reordering argument 0',d[1])

    def test_first_pass_has_no_repair(self):
        state=self.state(dict(BASE,properties=[RO]))
        verifier=Receipts(['P'])
        model=Model(['    return sorted(items)'])
        self.assertTrue(core.run(state,model,verifier=verifier,**ADAPT))
        self.assertEqual((len(model.prompts), len(verifier.seen)), (1,1))
        self.assertFalse(any(e['kind']=='VERIFIED_REPAIR_TRIAL' for e in state.events()))
        self.assertEqual(verifier.project_probes,())

    def test_proposal_needs_second_receipt_and_preserves_signature(self):
        state=self.state(dict(BASE,properties=[RO]))
        model=Model(['    """Public contract."""\n    items.reverse()\n    return items'])
        verifier=Receipts(['F','P'])
        self.assertTrue(core.run(state,model,verifier=verifier,**ADAPT))
        events=state.events()
        accepted=[r for r in events if r['kind']=='VERIFIED_REPAIR_ACCEPTED']
        self.assertEqual([e['rule'] for e in accepted],['isolate_inputs'])
        self.assertEqual(accepted[0]['revision'],verifier.seen[1][0])
        self.assertEqual(accepted[0]['revision'],state.get()['revision'])
        self.assertEqual((state.get()['calls'],len(verifier.seen)),(1,2))
        text=state.snapshot()['mod.py'].decode()
        self.assertTrue(text.startswith('def format_items(items):\n    """Public contract."""\n    from copy'))
        self.assertNotIn(SENTINEL,json.dumps(events))

    def test_failed_proposal_does_not_spend_attempts_or_leak_draft(self):
        for status in ('regress','infra','F'):
            state=self.state(dict(BASE,properties=[RO]))
            model=Model(['    items.reverse()\n    return items','    return items','    return sorted(items)'])
            verifier=Receipts(['F',status,'E','P'])
            self.assertTrue(core.run(state,model,verifier=verifier,**ADAPT))
            self.assertEqual(state.get()['calls'],3)
            self.assertNotIn('_vcpn_copy',str(model.prompts))
            self.assertNotIn('_vcpn_copy',state.snapshot()['mod.py'].decode())
            self.assertEqual(len(verifier.seen),4)

    def test_incomplete_property_receipt_never_commits(self):
        for mark in ('missing','stale','S','N'):
            state=self.state(dict(BASE,properties=[RO]))
            self.assertFalse(core.run(state,Model(['    return items']),verifier=Receipts([mark]),**ADAPT))
            self.assertEqual(state.snapshot(),SOURCE)
            self.assertEqual(state.get()['calls'],1)

    def test_predecessor_rechecked_on_next_node_and_handoff(self):
        second=dict(BASE,id='next',symbol='second',depends=['norm'],tests=[DEV+'_2'])
        state=self.state(dict(BASE,properties=[ORDER]),[second])
        self.assertTrue(core.run(state,Model(['    return sorted(items)']),verifier=Receipts(['P']),**ADAPT))
        before=state.snapshot()
        other=Model(['    return items'])
        other.identity=other.resume_identity='new-session'
        with self.assertRaises(core.VCPNError):
            core.run(state,other,verifier=Receipts(['missing']),**ADAPT)
        self.assertEqual(other.prompts,[])
        self.assertFalse(core.run(state,Model(['    return items']),max_attempts=1,
                                  verifier=Receipts(['F']),**ADAPT))
        self.assertEqual(state.snapshot(),before)

    def test_recovery_rejects_changed_checks(self):
        state=self.state(dict(BASE,properties=[ORDER]))
        with patch.object(core,'_finish_promotion',side_effect=InterruptedError()), self.assertRaises(InterruptedError):
            core.run(state,Model(['    return sorted(items)']),verifier=Receipts(['P']),**ADAPT)
        with self.assertRaises(core.VCPNError):
            core.recover(state,Receipts(['missing']))
        self.assertTrue(state.get()['pending'])
        self.assertTrue(core.recover(state,Receipts(['P'])))
        self.assertEqual(state.get()['nodes']['norm']['status'],'DONE')
