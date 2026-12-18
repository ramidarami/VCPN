import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from vcpn import core
from vcpn.models import ScriptedModel
from vcpn.repair_observation import preserves_checks, split_receipt


class RepairObservationTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.file = self.root/'task.py'
        self.file.write_text('def target():\n    return 0\n',encoding='utf-8')
        self.state = core.State.init(self.root,{'nodes':[{'id':'step','file':'task.py',
            'symbol':'target','goal':'Fix the target.','tests':['tests.Test'],'depends':[]}]})
        self.addCleanup(self.state.db.close)

    def exercise(self, *, lose_pass=False, wrong_revision=False):
        model = ScriptedModel()
        model.provider = 'ollama'
        prompts = []
        older = {'methods':{'a':'P','b':'F'},'subtests':{'a.case':'P'}}
        newer = {'methods':{'a':'F','b':'P'},'subtests':{}}

        def reply(prompt,node,attempt):
            prompts.append(prompt)
            old = 1 if attempt==3 and not wrong_revision else 0
            return json.dumps({'file':'task.py','old':f'    return {old}\n',
                               'new':f'    return {attempt}\n'}),None

        def verify(source, _tests, _full):
            number = int(source['task.py'].decode().split()[-1])
            verify.last_revision = 'stale' if wrong_revision else core.revision(source)
            verify.last_checks = {1:older,2:newer,3:{'methods':{'a':'P','b':'P'},
                'subtests':{} if lose_pass else {'a.case':'P'}}}[number]
            return number==3,'PASS' if number==3 else 'SEMANTIC','Failed verification'

        model.complete = reply
        return core.run(self.state,model,verifier=verify,max_calls=3),prompts

    def test_retry_keeps_best_draft_and_uses_its_revision(self):
        ok,prompts = self.exercise()
        self.assertTrue(ok)
        self.assertIn('return 1',prompts[2])
        self.assertNotIn('return 2',prompts[2])
        requests = [event for event in self.state.events() if event['kind']=='REQUEST']
        self.assertEqual(requests[2]['observation_revision'],requests[2]['edit_revision'])
        self.assertIn('return 3',self.file.read_text())
        self.assertNotIn('partial_candidate',self.state.get()['nodes']['step'])

    def test_previously_passing_subtest_cannot_disappear(self):
        ok,_ = self.exercise(lose_pass=True)
        self.assertFalse(ok)
        self.assertIn('return 0',self.file.read_text())

    def test_stale_observation_is_not_used_for_repair(self):
        ok,prompts = self.exercise(wrong_revision=True)
        self.assertTrue(ok)
        self.assertIn('return 0',prompts[2])
        self.assertNotIn('REPAIR_CANDIDATE_HELD',[event['kind'] for event in self.state.events()])

    def test_receipt_keeps_method_and_subtest_identity_separate(self):
        checks,detail = split_receipt('Ran 1 test\nVCPN_TEST_CHECKS '
                                     '{"methods":{"x":"P"},"subtests":{"x":"P"}}\n')
        self.assertEqual(detail,'Ran 1 test\n')
        self.assertFalse(preserves_checks({'methods':{'x':'P'},'subtests':{}},checks))
