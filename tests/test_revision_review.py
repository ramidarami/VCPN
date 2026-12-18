"""Synthetic public fixtures. Production snippets are only parsed as text."""
import json
import tempfile
import unittest
from pathlib import Path

from test_nested_observation import fixture, NODE, METHOD
from test_navigation_candidate import Model
from test_operation_order import example, MATCH, trace
from vcpn import core, diagnostics, revision_review as review

SAMPLE = """def transfer(rows):
    current = None
    if rows:
        rows[0]['pending'] = False
    return rows, current
"""


class Relationships(unittest.TestCase):
    def examine(self, executed=(2,3,5), *, check=METHOD, **update):
        record, src = fixture(draft=SAMPLE)
        record.update(facts=[dict(trace(*executed),check_ref=core.digest(check))])
        return review.analyse(dict(record,**update),NODE,{'nodes':[NODE]},src)

    def test_unvisited_write_and_return_are_grounded_in_public_source(self):
        packet = self.examine()
        signal, = packet['coupled']
        self.assertEqual((signal['field'],signal['line'],signal['exit']),('pending',2,5))
        self.assertNotIn('731',json.dumps(packet))
        self.assertNotIn('PRIVATE',json.dumps(packet))
        self.assertFalse(self.examine((2,3,4,5))['coupled'])

    def test_no_cross_binding_or_cross_method(self):
        for update in (dict(binding={'node':'other'}), dict(receipt='changed'),
                       dict(content='other'),dict(outcome='PASS'),dict(revision='old'),
                       dict(check='tests.test_port.Check.test_other')):
            self.assertFalse(self.examine(**update)['coupled'])
        self.assertFalse(diagnostics.valid_fact(dict(trace(2,3),check_ref='test_X')))

    def test_regression_and_missing_condition_without_rejected_line_numbers(self):
        record, spec, plan, src = example(MATCH, trace(2,3,4,5,7))
        node=dict(spec,tests=['tests.test_prod.Check'])
        a,b='tests.test_prod.Check.test_a','tests.test_prod.Check.test_b'
        binding=dict(node=node['id'],base='base')
        record.update(binding=binding,checks=dict(methods={a:'F', b:'P'},subtests={}))
        other={**src, node['file']:src[node['file']].replace(b" and entry['stock'] >= 129837",b'')}
        status={'verified_candidates':{core.digest(core.canon([binding,core.revision(s)])):'SEMANTIC'
                                       for s in (src,other)}}
        for mark in ('F','P'):
            checks=dict(methods={a:mark,b:'F'},subtests={})
            loss=review.remember(status,binding,node,plan,record,other,checks,[trace(2,3,4,5,6)])
            self.assertEqual(loss['changes'],[['stock','after','absent']])
            self.assertEqual(loss['lost'],['test_b'])
            self.assertEqual(loss['gained'],['test_a'] if mark=='P' else [])
            self.assertEqual(review.recall(json.loads(json.dumps(status)),binding,record),loss)
            message=' '.join(review.render(dict(orders=[],coupled=[]),loss,False))
            for value in ('129837','line ', 'test_prod', 'report.py'):
                self.assertNotIn(value,message)
        self.assertIsNone(review.recall(status,dict(binding,model='other'),record))
        self.assertIsNone(review.recall(status,binding,dict(record,revision=core.revision(other))))
        status['repair_experience']['lost']=['other']
        self.assertIsNone(review.recall(status,binding,record))
        status['verified_candidates'].clear()
        self.assertFalse(review.remember(status,binding,node,plan,record,other,checks,[]))
        self.assertNotIn('repair_experience',status)


class Receipts:
    """Only records fixture outcomes. Never evaluate a proposed body."""
    def __init__(self, marks):
        self.marks=iter(marks)
        self.calls=0

    def __call__(self, src, tests, full):
        self.calls+=1
        self.last_revision=core.revision(src)
        row=next(self.marks)
        self.last_selections={t:[t] for t in tests}
        self.last_checks=dict(methods=dict(zip(tests,row)),subtests={})
        self.last_facts=[]
        self.last_development=[]
        ok=set(row)=={'P'}
        return ok, 'PASS' if ok else 'SEMANTIC', 'FIXTURE'


class Integration(unittest.TestCase):
    def test_first_retry_localizes_before_restarting_and_protects_the_control(self):
        record, spec, plan, source = example(MATCH,trace(2,3,4,5,7))
        for mode in ('A','D'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as folder:
                root=Path(folder)
                (root/'policy.py').write_bytes(b'def nominate(items):\n    pass\n')
                (root/'report.py').write_bytes(b'from policy import nominate as choose\n\ndef publish(rows, other):\n    pass\n')
                first, second=plan['nodes']
                data={'nodes':[dict(first,goal='Choose a reference.',tests=['tests.test_a.Check.test_first']),
                               dict(second,goal='Publish the selected record.',tests=['tests.test_b.Check.test_second'])]}
                class Trace(Receipts):
                    def __call__(self, src, tests, full):
                        super().__call__(src,tests,full)
                        self.last_checks['methods']={s:'F' if s.endswith('second') and self.calls==2 else 'P'
                                                     for s in tests}
                        if self.calls==2:
                            self.last_facts=record['facts']+[dict(event='call_boundaries',executed=[2,3,4,5,7],
                                                                calls=[[0,2,['list'],'str',[]]])]
                            return False,'SEMANTIC','PRIVATE'
                        return True,'PASS','PRIVATE'
                model=Model(['    return items[0].ref',MATCH.strip('\n'),'    return other'])
                state=core.State.init(root,data)
                try:
                    self.assertTrue(core.run_project(state,model,mode=mode,navigator=True,
                                    control_retries=mode=='A',development_feedback=True,verified_repair=mode=='D',
                                    repair_policy='navigate' if mode=='D' else None,verifier=Trace(['P','FP','PP'])))
                    req=[e for e in state.events() if e['kind']=='REQUEST']
                finally:
                    state.db.close()
                self.assertEqual(len(req),3)
                self.assertFalse(req[1].get('repair_evidence'))
                self.assertEqual('before all required conditions' in model.prompts[2],mode=='D')
                self.assertNotIn('PRIVATE',model.prompts[2])
                if mode=='D':
                    self.assertEqual(req[2]['profile'],'locate')
                    self.assertEqual(req[2]['repair_evidence']['revision'],req[2]['edit_revision'])
                    self.assertEqual(req[2]['repair_evidence']['orders'][0]['field'],'stock')

    def run_case(self, bodies, marks, mode='D'):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            (root/'tests').mkdir()
            (root/'tests/test_port.py').write_bytes(b'')
            (root/'sample.py').write_bytes(b'def transfer(rows):\n    pass\n')
            state=core.State.init(root,dict(nodes=[dict(NODE, tests=[METHOD, METHOD+'_other'])]))
            model=Model(bodies)
            receipts=Receipts(marks)
            try:
                self.assertTrue(core.run(state,model,mode=mode,navigator=True,verifier=receipts,
                                max_attempts=3,control_retries=mode=='A',development_feedback=True,
                                verified_repair=mode=='D',repair_policy='navigate' if mode=='D' else None))
                events=list(state.events())
            finally:
                state.db.close()
            requests=[e for e in events if e['kind']=='REQUEST']
            self.assertEqual(len(requests),3)
            self.assertFalse(requests[0].get('repair_evidence'))
            self.assertNotIn('Rejected alternative',model.prompts[0])
            return receipts.calls, model.prompts, events, requests

    def test_comment_only_repeat_still_uses_remaining_generation(self):
        bodies=['    # first version\n    return rows','    # next draft\n    return rows',
                '    return tuple(rows)']
        calls, prompts, events, requests=self.run_case(bodies,['FP','PP'])
        self.assertEqual(calls,2)
        duplicate,=(e for e in events if e['kind']=='STRUCTURE_REPEATED')
        self.assertEqual(duplicate['remaining_attempts'],1)
        self.assertTrue(requests[-1]['repair_evidence']['repeated_structure'])
        self.assertIn('repeated a failed implementation',prompts[-1])
        calls, prompts, events, _=self.run_case(bodies,['FP','FP','PP'],'A')
        self.assertEqual(calls,3)
        self.assertFalse(any(e['kind']=='STRUCTURE_REPEATED' for e in events))

    def test_loss_without_gain_reaches_the_correct_next_request(self):
        calls,prompts,events,requests=self.run_case(
            ['    return rows','    return reversed(rows)','    return tuple(rows)'],['FP','FF','PP'])
        self.assertEqual(calls,3)
        loss,=(e for e in events if e['kind']=='REPAIR_CONTRACT_LOSS')
        self.assertEqual(loss['anchor'],requests[-1]['edit_revision'])
        self.assertIn('Rejected alternative lost: test_transfer_other',prompts[-1])
        self.assertNotIn('reversed(rows)',prompts[-1])
        self.assertEqual(requests[-1]['repair_evidence']['experience']['other'],loss['other'])

