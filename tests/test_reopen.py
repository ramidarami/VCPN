"""Use only trusted receipt and model doubles. Never execute the response."""
import tempfile
import unittest
from pathlib import Path

from vcpn import core, reopen


class Adapter:
    identity = resume_identity = 'basalt:local-double'
    provider = 'basalt'
    strict_anchors = True
    benchmark_model = dict(inference_sha256='fake', details=dict(quantization_level='mock'))

    def __init__(self):
        self.requests = []

    def complete(self,prompt,node,attempt):
        self.requests.append((node['id'],prompt))
        body = '    return ' + ('2' if node['id']=='producer' else f'produce() + {attempt}')
        return core.canon({'body':body}),(12,3)


class Receipts:
    def __init__(self):
        self.omit = self.stale = False

    def __call__(self,source,selectors,full):
        self.last_revision = core.revision(source)
        self.last_selections = {s:[s+'.test_ok'] for s in selectors}
        marks = {v[0]:'P' for v in self.last_selections.values()}
        self.last_checks = dict(methods=marks,subtests={})
        key = 'tests.test_case.Report.test_ok'
        if full and b'return 1' in source['producer.py']:
            marks[key] = 'E'
            self.last_upstream_paths = {key:[[0,1],0]} if self.upstream_targets else None
            return False,'SEMANTIC','mock failure'
        if full and self.omit:
            del marks['tests.test_case.Producer.test_ok']
        if full and self.stale:
            self.last_revision = 'old'
        return True,'PASS','trusted'


class ReopenTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)/'project'
        self.output = root.parent/'fixed'
        root.mkdir()
        (root/'producer.py').write_text('def produce():\n    return 1\n')
        (root/'report.py').write_text('from producer import produce\ndef report():\n    pass\n')
        plan = dict(nodes=[
            dict(id='producer',file='producer.py',symbol='produce',goal='Build record.',
                 tests=['tests.test_case.Producer'],depends=[]),
            dict(id='report',file='report.py',symbol='report',goal='Report.',
                 tests=['tests.test_case.Report'],depends=['producer'])])
        state = self.state = core.State.init(root,plan)
        self.addCleanup(state.db.close)
        data = state.get()
        receipt = dict(candidate_revision=data['revision'], checks_sha256='fixture')
        data['nodes']['producer'].update(status='DONE',evidence=receipt)
        core._write_coverage(state.db,receipt,core._pass_ids(
            dict(methods={'tests.test_case.Producer.test_ok':'P'},subtests={})))
        state.save(data,'SETUP',{})
        self.before = state.snapshot()
        self.model = Adapter()
        self.verifier = Receipts()

    def invoke(self,limit=3):
        return reopen.run_with_reopen(self.state,self.model,'mid','D',3,
            reopen_to=self.output,verifier=self.verifier,navigator=True,
            verified_repair=True,initial_navigation=True,repair_policy='adaptive',max_calls=limit)

    def test_receipted_fork(self):
        self.assertTrue(self.invoke(),self.state.events())
        self.assertEqual(self.state.snapshot(),self.before)
        self.assertEqual([k for k,_ in self.model.requests],['report','report','producer'])
        fork = core.State(self.output/'reopened-project')
        self.addCleanup(fork.db.close)
        data = fork.get()
        self.assertEqual((data['calls'],data['input_tokens'],data['output_tokens'],data['unknown_usage_calls']),
                         (3,36,9,0))
        self.assertEqual(data['nodes']['report']['attempts'],3)
        self.assertTrue(all(n['status']=='DONE' for n in data['nodes'].values()))
        self.assertEqual(core.read_json(self.output/'active-project.json')['revision'],core.revision(fork.snapshot()))
        records = [e for e in fork.events() if e['kind']=='REQUEST']
        self.assertEqual(len(records),3)
        self.assertEqual(records[-1]['request_sha256'],
                         core.digest(core.canon(core.model_messages(self.model.requests[-1][1]))))
        self.assertEqual(len([e for e in fork.events() if e['kind']=='MODEL_RESPONSE']),3)

    def test_explicit_budget_prevents_extra_dispatch(self):
        self.assertFalse(self.invoke(2))
        self.assertEqual(len(self.model.requests),2)
        self.assertFalse(self.output.exists())

    def test_missing_previous_check_blocks_promotion(self):
        self.verifier.omit = True
        self.assertFalse(self.invoke())
        self.assertEqual(self.state.snapshot(),self.before)
        self.assertFalse((self.output/'active-project.json').exists())
        self.assertEqual(self.state.events()[-1]['kind'],'UPSTREAM_ROLLBACK')

    def test_stale_integration_receipt_refused(self):
        self.verifier.stale = True
        self.assertFalse(self.invoke())
        self.assertFalse((self.output/'active-project.json').exists())

    def test_no_existing_or_nested_output(self):
        self.output.mkdir()
        with self.assertRaises(core.VCPNError):
            self.invoke()
        self.output = self.state.root/'nested'
        with self.assertRaises(core.VCPNError):
            self.invoke()
        self.assertEqual(self.model.requests,[])
