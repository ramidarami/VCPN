"""Trusted, authored receipts and local fixture. No model call or recorded output."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from vcpn import core, navigation
from vcpn.local_verifier import LocalVerifier


NODE = dict(id='segment', file='sample.py', symbol='segment',
            goal='Return the inclusive endpoint pair.', tests=['tests.test_dev.Checks'])
METHOD = NODE['tests'][0]+'.test_pair'
REPORT = 'test_pair AssertionError assertEqual(tuple, tuple), left shorter'


class RestartMemory(unittest.TestCase):
    def setUp(self):
        self.src = {'sample.py':b'def segment(x):\n    pass\n'}
        self.binding = dict(node='segment',base=core.revision(self.src),model='offline',
                            mode='D',repair_policy='navigate',development_feedback=True)
        self.verified = {}
        self.a = self.draft('return (x,)')
        self.b = self.draft('return tuple([x])')

    def draft(self, body):
        text = 'def segment(x):\n    '+body+'\n'
        rev = core.revision({'sample.py':text.encode()})
        self.verified[core.digest(core.canon([self.binding,rev]))]='SEMANTIC'
        return dict(content=text,binding=self.binding.copy(),revision=rev,
                    checks={'methods':{METHOD:'F'},'subtests':{}},development=[REPORT])

    def restart(self, reason='PUBLIC_TIE'):
        return navigation.restart_targets(self.b,self.binding,NODE,self.b['revision'],
                                          issue=reason,prior=self.a,source=self.src,
                                          verified=self.verified)

    def test_same_public_observation_on_two_different_revisions(self):
        self.assertEqual(self.restart()['stable_comparisons'],
                         {'test_pair':'assertEqual(tuple, tuple), left shorter'})
        self.assertNotIn('stable_comparisons',self.restart('NO_CHANGE'))
        self.assertNotIn('stable_comparisons',self.restart('REPETITION'))

    def test_no_change_requires_matching_draft_and_observations(self):
        self.a = deepcopy(self.b)
        self.assertNotIn('stable_comparisons',self.restart())
        self.assertIn('stable_comparisons',self.restart('NO_CHANGE'))
        self.a['development'] = []
        self.assertNotIn('stable_comparisons',self.restart('NO_CHANGE'))

    def test_no_carry_from_stale_or_unverified_data(self):
        for name, value in [('content','bad'), ('revision','bad'), ('binding',dict(self.binding,model='other')),
                            ('development',None), ('checks',{}), ('development',[REPORT+' raw'])]:
            with self.subTest(name=name,value=value):
                saved=self.a[name]
                self.a[name]=value
                self.assertNotIn('stable_comparisons',self.restart())
                self.a[name]=saved
        self.verified.clear()
        self.assertNotIn('stable_comparisons',self.restart())

    def test_skip_ambiguous_unsupported_or_nonpublic_data(self):
        malformed = [REPORT+', check used exposed', REPORT+' line 6',
                     REPORT.replace('tuple','customer_id'), REPORT.replace('assertEqual','read_text'),
                     REPORT.replace('left shorter','578339'), REPORT.replace('AssertionError','TypeError')]
        for rows in [[REPORT,REPORT], [None], *([bad] for bad in malformed)]:
            with self.subTest(rows=rows):
                for draft in (self.a,self.b):
                    draft['development']=rows
                self.assertNotIn('stable_comparisons',self.restart())
        for draft in (self.a,self.b):
            draft['development']=[REPORT]
            draft['checks']['methods']['tests.other.Checks.test_pair']='F'
        self.assertNotIn('stable_comparisons',self.restart())
        for draft in (self.a,self.b):
            del draft['checks']['methods'][METHOD]
        self.assertNotIn('stable_comparisons',self.restart())

    def test_only_common_summary_with_confident_failed_mark(self):
        for draft in (self.a,self.b):
            draft['development']=['test_pair AssertionError assertEqual(int, int), left > right, check used length']
        data=self.restart()
        self.assertEqual(data['stable_comparisons'],{'test_pair':'assertEqual(int, int), left > right'})
        self.assertEqual(data['observations'],{'test_pair':['length']})
        self.a['development']=[REPORT]
        self.assertNotIn('stable_comparisons',self.restart())
        self.a['development']=self.b['development']
        self.a['checks']['methods'][METHOD]='E'
        self.assertNotIn('stable_comparisons',self.restart())


class AuthoredResponses:
    provider='ollama'
    identity=resume_identity='offline-authored'
    strict_anchors=True
    benchmark_model={'details':{'quantization_level':'Q4_K_M'},'inference_sha256':'offline'}

    def __init__(self, second):
        self.prompts=[]
        self.bodies=iter(['    return (x,)',second,'    return (x, x + 1)'])

    def complete(self,prompt,node,attempt):
        self.prompts.append(prompt)
        return core.canon({'body':next(self.bodies)}),(7,3)


class RestartFlow(unittest.TestCase):
    def test_navigation_uses_previous_comparison_without_reviving_draft(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root/'sample.py').write_text('def segment(x):\n    pass\n')
            (root/'tests').mkdir()
            (root/'tests/test_dev.py').write_text('''import unittest
from sample import segment
class Checks(unittest.TestCase):
    def test_pair(self):
        self.assertEqual(segment(714), (714,715), "DO_NOT_RELAY")
    def test_type(self):
        self.assertIsInstance(segment(23),tuple)
''')
            state=core.State.init(root,{'nodes':[NODE.copy()]},name='Offline sample')
            model=AuthoredResponses('    return tuple([x])')
            try:
                ok=core.run(state,model,mode='D',navigator=True,development_feedback=True,
                            verifier=LocalVerifier(),max_attempts=3,verified_repair=True,
                            repair_policy='navigate')
                requests=[e for e in state.events() if e['kind']=='REQUEST']
            finally:
                state.db.close()
            self.assertTrue(ok)
            self.assertEqual(len(requests),3)
            self.assertTrue(requests[2]['restart_from_committed'])
            self.assertEqual(requests[2]['edit_revision'],requests[0]['edit_revision'])
            self.assertIsNone(requests[2]['observation_revision'])
            self.assertEqual(requests[2]['development_reports'],[])
            self.assertEqual(requests[2]['prior_public_checks']['stable_comparisons'],
                             {'test_pair':'assertEqual(tuple, tuple), left shorter'})
            self.assertIn('Prior drafts failed test_pair',model.prompts[2])
            self.assertNotIn('Prior drafts failed',model.prompts[0])
            for text in ('return tuple([x])','return (x,)','DO_NOT_RELAY','714','715',
                         'function line','tests.test_dev'):
                self.assertNotIn(text,model.prompts[2])
