"""Offline tests for public ties. The verifier only uses scripted, trusted observations."""
import json
import tempfile
import unittest
from pathlib import Path

from test_contract_repair import HEAD, NODE
from test_navigation_candidate import Fake, Model
from vcpn import core, navigation


OPTIONS = dict(navigator=True, verified_repair=True, repair_policy='adaptive', max_attempts=3)
OLD_FACT = dict(event='return_path', line=2, executed=[2], branch=None)
TIE_FACT = dict(event='return_path', line=3, executed=[2, 3], branch=None)


class PromptDependentModel(Model):
    """Supply a trusted scripted answer conditional on the draft in the third request."""
    def __init__(self):
        super().__init__(('    return a', '    return b'))

    def complete(self, prompt, node, attempt):
        if attempt < 3:
            return super().complete(prompt, node, attempt)
        self.prompts.append(prompt)
        body = '    return c' if '    return b' in prompt else '    return d'
        return json.dumps({'body': body}), (7, 3)


class RevisionVerifier(Fake):
    """Read model-supplied text as data and return trusted fixture receipts."""
    def __init__(self):
        self.outcomes = None

    def __call__(self, source, tests, full):
        body = source['main.py'].decode().splitlines()[-1].strip()
        passed, marks, observation = {
            'return a': (False, 'PF', OLD_FACT),
            'return b': (False, 'PF', TIE_FACT),
            'return c': (True, 'PP', ''),
            'return d': (False, 'PF', OLD_FACT),
        }[body]
        self.last_revision = core.revision(source)
        self.last_checks = {'methods': {t: 'P' if passed else 'F' for t in tests},
                            'subtests': dict(zip(('a', 'b'), marks))}
        self.last_facts = [observation]
        return passed, 'PASS' if passed else 'SEMANTIC', 'WITHHELD_FIXTURE_DETAIL'


class TiedExploration(unittest.TestCase):
    def setup_state(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root/'main.py').write_text(HEAD + '    pass\n', encoding='utf8')
        state = core.State.init(root, {'nodes': [NODE]}, name='Fixture')
        self.addCleanup(state.db.close)
        return state

    def test_tie_unblocks_scripted_success_via_its_own_diagnosis(self):
        state = self.setup_state()
        model = PromptDependentModel()
        self.assertTrue(core.run(state, model, verifier=RevisionVerifier(), **OPTIONS))
        events = state.events()
        req = [event for event in events if event['kind']=='REQUEST']
        tagged, = [event for event in events if event['kind']=='REPAIR_CANDIDATE_TIED']
        self.assertEqual(len(req), 3)
        self.assertEqual(req[1]['edit_revision'], tagged['retained_revision'])
        self.assertEqual({req[2][k] for k in ('observation_revision','edit_revision','exploration_revision')},
                         {tagged['revision']})
        self.assertEqual(req[2]['retained_revision'], tagged['retained_revision'])
        self.assertIn('Failed return at line 3', model.prompts[-1])
        self.assertNotIn('Failed return at line 2', model.prompts[-1])
        self.assertNotIn('WITHHELD_FIXTURE_DETAIL', model.prompts[-1])
        self.assertIn(b'return c', state.snapshot()['main.py'])
        self.assertNotIn('exploration_candidate', state.get()['nodes'][NODE['id']])

    def test_tie_alone_changes_neither_done_nor_project_source(self):
        state = self.setup_state()
        model = Model(['    return a', '    return b', '    return d'])
        self.assertFalse(core.run(state, model, verifier=RevisionVerifier(), **OPTIONS))
        node = state.get()['nodes'][NODE['id']]
        self.assertEqual(node['status'], 'BLOCKED')
        self.assertIn('return a', node['partial_candidate']['content'])
        self.assertIn('return d', node['exploration_candidate']['content'])
        self.assertIn(b'pass', state.snapshot()['main.py'])
        self.assertEqual(len(model.prompts), 3)

    def test_public_swap_missing_subtest_or_new_exception_is_not_a_tie(self):
        reference = {'methods': {'test': 'F'}, 'subtests': {'a': 'P', 'b': 'F'}}
        for changed in ({'a': 'F', 'b': 'P'}, {'a': 'P'}, {'a': 'P', 'b': 'E'}):
            with self.subTest(changed=changed):
                self.assertFalse(navigation.tied_public_checks(
                    {'methods': {'test': 'F'}, 'subtests': changed}, reference))
        self.assertTrue(navigation.tied_public_checks(reference, reference))
        self.assertFalse(navigation.tied_public_checks({'methods': {'test':'F'}}, reference))

    def test_corrupt_saved_tie_is_dropped_without_losing_the_retained_draft(self):
        state = self.setup_state()
        model = PromptDependentModel()

        def interrupt(header):
            raise OSError('fixture interrupt before dispatch')

        with self.assertRaises(OSError):
            core.run(state, model, verifier=RevisionVerifier(), observe_header=interrupt, **OPTIONS)
        self.assertEqual(len(model.prompts), 2)
        status = state.get()
        status['nodes'][NODE['id']]['exploration_candidate']['content'] = HEAD+'    return d\n'
        state.save(status,'FIXTURE_TAMPER',{})
        self.assertFalse(core.run(state, model, verifier=RevisionVerifier(), **OPTIONS))
        events = state.events()
        req = [event for event in events if event['kind']=='REQUEST']
        self.assertEqual(len(req),3)
        self.assertTrue(any(e['kind']=='REPAIR_EXPLORATION_DISCARDED' for e in events))
        self.assertEqual(req[-1]['edit_revision'],req[-1]['retained_revision'])
        self.assertNotIn('exploration_revision',req[-1])
        self.assertIn('return a',state.get()['nodes'][NODE['id']]['partial_candidate']['content'])

    def test_whitespace_repeat_and_stale_binding_do_not_open_a_tie(self):
        checks = {'methods': {'test': 'F'}, 'subtests': {'a': 'P', 'b': 'F'}}
        held = dict(binding={'model': 'same'}, checks=checks, content=HEAD+'    return a\n')
        candidate = {'main.py': (HEAD+'    return (a)  # same AST\n').encode()}
        self.assertIsNone(navigation.tied_draft(held['binding'],candidate,NODE,checks,[],held))
        candidate['main.py'] = (HEAD+'    return b\n').encode()
        self.assertIsNone(navigation.tied_draft({'model': 'another'},candidate,NODE,checks,[],held))
