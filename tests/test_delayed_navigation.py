from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from vcpn import core
from vcpn.models import ScriptedModel


class DelayedNavigationTests(unittest.TestCase):
    def starting_project(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)/'sample'
        shutil.copytree(Path(__file__).resolve().parents[1]/'examples/mini_shop',root)
        state = core.State.init(root,core.read_json(root/'plan.json'))
        self.addCleanup(state.db.close)
        return state

    def test_control_packets_are_preserved_until_a_repeated_failure(self):
        prompts = {}
        for mode in ('A','D'):
            state = self.starting_project()
            model = ScriptedModel(behavior='pass')
            model.provider = 'ollama'
            prompts[mode] = []
            complete = model.complete

            def reply(prompt, node, attempt):
                prompts[mode].append(core.model_messages(prompt))
                return (('malformed',None) if attempt<3 else complete(prompt,node,attempt))

            with patch.object(model,'complete',side_effect=reply):
                result = core.run(state,model,mode=mode,control_retries=mode=='A',max_calls=3)
            self.assertEqual(result,mode=='D')
        self.assertEqual(prompts['A'],prompts['D'][:2])
        self.assertIn('Target function:',prompts['D'][2][-1]['content'])
        self.assertNotIn('[WHERE WE ARE]',prompts['D'][2][-1]['content'])

    def test_alternate_does_not_exceed_the_budget(self):
        state = self.starting_project()
        model = ScriptedModel(behavior='invalid')
        model.provider = 'ollama'
        self.assertFalse(core.run(state,model,max_calls=2))
        self.assertEqual(state.get()['calls'],2)
        self.assertNotIn('ALTERNATE_REPAIR_QUEUED',[event['kind'] for event in state.events()])

    def test_first_valid_candidate_does_not_invoke_repair(self):
        state = self.starting_project()
        model = ScriptedModel(behavior='pass')
        model.provider = 'ollama'
        self.assertTrue(core.run(state,model,mode='D'))
        requests = [event for event in state.events() if event['kind']=='REQUEST']
        self.assertEqual([e['request_mode'] for e in requests],['A'])
        self.assertFalse(requests[0]['alternate_repair'])
