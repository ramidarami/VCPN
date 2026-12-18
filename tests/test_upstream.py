"""Trusted synthetic simulation. No provider, external process or user code."""
import tempfile
import unittest
from pathlib import Path

from vcpn import core, upstream
from vcpn._test_script import OBSERVATION_SCRIPT


PLAN = {'nodes':[
    dict(id='producer',file='producer.py',symbol='produce',goal='Return integer capacity.',
         tests=['tests.test_case.Producer'],depends=[]),
    dict(id='alternative',file='alternative.py',symbol='fallback',goal='Return a neutral capacity.',
         tests=['tests.test_case.Alternative'],depends=[]),
    dict(id='report',file='report.py',symbol='report',goal='Return verified capacity.',
         tests=['tests.test_case.Report'],depends=['producer','alternative']),
]}
SOURCES = {'producer.py':b'def produce():\n    return 1\n',
           'alternative.py':b'def fallback():\n    return 0\n',
           'report.py':b'def report():\n    raise NotImplementedError\n',
           'tests/test_case.py':b'import unittest\n'}
SELECTORS = {sel:[sel+'.test_a'] for n in PLAN['nodes'] for sel in n['tests']}
FULL = dict(methods={sel[0]:'P' for sel in SELECTORS.values()},subtests={})


class Verifier:
    def __init__(self, reject=None):
        self.calls = []
        self.reject = reject

    def __call__(self,source,selectors,full):
        self.calls.append((source,selectors,full))
        self.last_revision = core.revision(source)
        self.last_selections = {k:SELECTORS[k] for k in selectors}
        self.last_checks = dict(methods={SELECTORS[k][0]:'P' for k in selectors},subtests={})
        if self.reject is not None:
            key,next_mark = self.reject
            if key in self.last_checks['methods']:
                self.last_checks['methods'][key] = next_mark
        if self.reject is not None and next_mark!='P':
            return True,'PASS','receipt with missing evidence'
        return True,'PASS','trusted simulation'


class Integration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        project = self.root/'project'
        for name,data in SOURCES.items():
            path = project/name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(data)
        self.state = core.State.init(project,PLAN)
        self.addCleanup(self.state.db.close)
        self.before = self.state.snapshot()
        data = self.state.get()
        data['scope'] = 12
        for node in PLAN['nodes'][:2]:
            data['nodes'][node['id']]['status'] = 'DONE'
        receipt = dict(candidate_revision=data['revision'],checks_sha256='trusted fixture')
        # The reopened producer is also the current contract's receipt anchor.
        data['nodes']['producer']['evidence'] = receipt
        core._write_coverage(self.state.db,receipt,core._pass_ids(dict(
            methods={SELECTORS[n['tests'][0]][0]:'P' for n in PLAN['nodes'][:2]},subtests={})))
        data['nodes']['report']['status'] = 'VERIFYING'
        self.state.save(data,'SIMULATION',{})
        self.data = self.state.get()
        self.draft = {**self.before,'report.py':b'def report():\n    return produce() + 1\n'}
        self.fixed = {**self.draft,'producer.py':b'def produce():\n    return 2\n'}
        self.floor = dict(methods={SELECTORS['tests.test_case.Producer'][0]:'P'},subtests={})

    def promote(self,verifier):
        return upstream.promote(self.state,self.data,PLAN['nodes'][2],PLAN['nodes'][0],
                                self.before,self.draft,self.fixed,self.floor,core._pass_ids(self.floor),
                                verifier,self.root)

    def test_fork_keeps_previous_revision_and_publishes_combined_receipt(self):
        verifier = Verifier()
        fork,reason = self.promote(verifier)
        self.addCleanup(fork.db.close)
        self.assertEqual(reason,'promoted')
        self.assertEqual(fork.snapshot(),self.fixed)
        self.assertEqual(self.state.snapshot(),self.before)
        self.assertEqual(core.read_json(self.root/'active-project.json')['revision'],core.revision(self.fixed))
        self.assertEqual([full for _,_,full in verifier.calls],[True,False])
        self.assertEqual(fork.get()['nodes']['report']['evidence']['candidate_revision'],core.revision(self.fixed))

    def test_lost_pass_never_updates_pointer(self):
        verifier = Verifier((SELECTORS['tests.test_case.Producer'][0],'F'))
        self.assertEqual(self.promote(verifier),(None,'integration_failed'))
        self.assertEqual(self.state.snapshot(),self.before)
        self.assertFalse((self.root/'active-project.json').exists())

    def test_multiple_different_causes_abstains(self):
        report = 'tests.test_case.Report'
        checks = dict(methods={**FULL['methods'],report+'.test_a':'E',report+'.test_b':'E'},subtests={})
        selections = {**SELECTORS,report:[report+'.test_a',report+'.test_b']}
        paths = {report+'.test_a':[[0],0],report+'.test_b':[[1],1]}
        targets = [('producer.py','produce'),('alternative.py','fallback')]
        self.assertIsNone(upstream.attribute(self.data,PLAN['nodes'][2],checks,selections,paths,targets))
        paths[report+'.test_b'] = [[0,1],0]
        result = upstream.attribute(self.data,PLAN['nodes'][2],checks,selections,paths,targets)
        self.assertEqual(result[0]['id'],'producer')
        self.assertEqual(result[1],'exception_origin')

    def test_assertion_compares_passing_path(self):
        report = 'tests.test_case.Report'
        checks = dict(methods={**FULL['methods'],report+'.test_a':'F',report+'.test_b':'P'},subtests={})
        selections = {**SELECTORS,report:[report+'.test_a',report+'.test_b']}
        targets = [('producer.py','produce'),('alternative.py','fallback')]
        paths = {report+'.test_a':[[0,1],None],report+'.test_b':[[1],None]}
        result = upstream.attribute(self.data,PLAN['nodes'][2],checks,selections,paths,targets)
        self.assertEqual(result[0]['id'],'producer')
        self.assertEqual(result[1],'failed_passed_path_difference')

    def test_prompt_uses_only_public_files_and_scoped_edit(self):
        prompt = upstream.repair_prompt(self.data,PLAN['nodes'][0],PLAN['nodes'][2],self.draft,'exception_origin')
        self.assertIn('producer.py',prompt)
        self.assertNotIn('test_case',prompt)
        self.assertEqual(upstream.edit_upstream(self.draft,PLAN['nodes'][0],
                                               '{"body":"    return 2"}',1024),self.fixed)

    def test_guest_marker_works_on_real_python_frames(self):
        # The Python code below is a trusted synthetic fixture.
        import os, subprocess, sys
        root = self.state.root
        (root/'producer.py').write_text('def produce():\n    raise TypeError("private value")\n',encoding='utf8')
        (root/'tests/test_case.py').write_text(
            'import unittest\nfrom producer import produce\nclass Test(unittest.TestCase):\n'
            '    def test_failure(self):\n        produce()\n',encoding='utf8')
        source = upstream.instrument_paths(OBSERVATION_SCRIPT,[('producer.py','produce')])
        command = [sys.executable,'-I','-B','-X','utf8','-c',source,'["tests.test_case.Test"]','0']
        run = subprocess.run(command,cwd=root,capture_output=True,text=True,env={**os.environ,'PYTHONUTF8':'1'})
        self.assertEqual(run.returncode,1,run.stderr)
        paths,_ = upstream.split_paths(run.stdout,[('producer.py','produce')],
                                       {'methods':{'tests.test_case.Test.test_failure':'E'}})
        self.assertEqual(paths,{'tests.test_case.Test.test_failure':[[0],0]})
        self.assertNotIn('private value',next(l for l in run.stdout.splitlines() if l.startswith(upstream.MARKER)))


if __name__=='__main__':
    unittest.main()
