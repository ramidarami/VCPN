"""Static fixtures only. Neither the tests being parsed nor the draft are run."""
import tempfile
import unittest
from pathlib import Path

from vcpn import core, development


METHOD = 'tests.test_port.Check.test_transfer'
NODE = dict(id='transfer', file='sample.py', symbol='transfer',
            goal='Each member has a pending flag.', tests=[METHOD])
DRAFT = """def transfer(rows):
    return [dict(row) for row in rows if row.get('pending')], None
"""
PUBLIC = """from sample import transfer as update
def invoke(items):
    return update(items)
class Check:
    def test_transfer(self):
        changes, token = invoke(private_batch)
        self.assertIsNone(token)
        self.assertFalse(changes[731]['pending'], 'PRIVATE_MESSAGE')
"""


def fixture(text=PUBLIC, draft=DRAFT, mark='F'):
    source = {'sample.py': draft.encode(), 'tests/test_port.py': text.encode()}
    record = dict(content=draft, revision=core.revision(source), binding=dict(node='transfer'),
                  checks=dict(methods={METHOD: mark}, subtests={}))
    return record, source


class NestedObservation(unittest.TestCase):
    def test_only_navigated_retry_gets_the_bound_read(self):
        from test_navigation_candidate import Model

        class Receipt:
            def __init__(self):
                self.revisions = []

            def __call__(self, src, tests, full):
                self.last_revision = core.revision(src)
                self.revisions.append(self.last_revision)
                ok = len(self.revisions) > 1
                self.last_selections = {t: [t] for t in tests}
                self.last_checks = dict(methods={METHOD: 'P' if ok else 'F'}, subtests={})
                self.last_facts = []
                self.last_development = [] if ok else ['test_transfer AssertionError']
                return ok, 'PASS' if ok else 'SEMANTIC', 'PRIVATE_DETAIL'

        for mode in ('A', 'D'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                (root/'tests').mkdir()
                (root/'tests/test_port.py').write_bytes(PUBLIC.encode())
                (root/'sample.py').write_bytes(b'def transfer(rows):\n    pass\n')
                state = core.State.init(root, {'nodes': [NODE.copy()]})
                model = Model([DRAFT.split('\n', 1)[1], '    return rows, None'])
                verifier = Receipt()
                try:
                    ok = core.run(state, model, mode=mode, navigator=True, verifier=verifier,
                                  max_attempts=2, development_feedback=True, control_retries=mode=='A',
                                  verified_repair=mode=='D', repair_policy='navigate' if mode=='D' else None)
                    events = [e for e in state.events() if e['kind']=='REQUEST']
                finally:
                    state.db.close()
                self.assertTrue(ok)
                self.assertEqual(len(events), 2)
                self.assertNotIn('nested field', model.prompts[0])
                self.assertEqual("nested field 'pending'" in model.prompts[1], mode=='D')
                self.assertEqual(events[1].get('public_read_revision'),
                                 verifier.revisions[0] if mode=='D' else None)
                for private in ('PRIVATE_', '731', 'private_batch', 'test_port.py'):
                    self.assertNotIn(private, ''.join(model.prompts))

    def test_only_related_output_names_survive(self):
        receipt, source = fixture()
        result, = development.nested_observations(receipt, NODE, source)
        self.assertIn("'pending'", result)
        self.assertIn("separate component", result)
        for text in ('731', 'token', 'changes', 'private_batch', 'PRIVATE_MESSAGE',
                     'assert', 'False', 'None', 'test_port', 'sample.py', 'invoke'):
            self.assertNotIn(text, result)

    def test_direct_call_nested_mapping(self):
        text = """from sample import transfer
class Check:
    def test_transfer(self):
        result = transfer(raw)
        self.assertEqual(12345, result["PRIVATE_KEY"][20]["pending"])
"""
        receipt, source = fixture(text, "def transfer(raw):\n    return {'pending': raw}\n")
        result, = development.nested_observations(receipt, NODE, source)
        self.assertIn("'pending'", result)
        for value in ('PRIVATE_KEY', '12345', '20', 'separate component'):
            self.assertNotIn(value, result)

    def test_enforce_revision_and_selected_failed_method(self):
        receipt, source = fixture()
        for node, edit, change in [
                (dict(NODE, tests=['tests.test_port.Other']), {}, {}),
                (dict(NODE, id='later'), {}, {}),
                (NODE, {'content': DRAFT+'\n'}, {}),
                (NODE, {'revision':'old'}, {}),
                (NODE, {}, {'sample.py': b''}),
                (NODE, {}, {'tests/test_port.py': b''})]:
            self.assertEqual(development.nested_observations(receipt | edit, node, source | change), [])
        for mark in ('P', 'E', 'N'):
            receipt, source = fixture(mark=mark)
            self.assertEqual(development.nested_observations(receipt, NODE, source), [])

    def test_never_export_a_key_from_tests_alone(self):
        for goal, draft in [('Return records.', DRAFT), (NODE['goal'], DRAFT.replace('pending', 'done'))]:
            receipt, source = fixture(draft=draft)
            self.assertEqual(development.nested_observations(receipt, dict(NODE, goal=goal), source), [])

    def test_ambiguous_or_unrelated_public_reads_are_skipped(self):
        for text in [
            PUBLIC.replace('from sample', 'from other'),
            PUBLIC.replace('return update(items)', 'return transform(update(items))'),
            PUBLIC.replace('invoke(private_batch)', 'unrelated(private_batch)'),
            PUBLIC.replace('changes[731]', 'unrelated[731]'),
            PUBLIC.replace('changes[731]', 'changes[unknown]'),
            PUBLIC.replace('class Check:', 'update = other\nclass Check:'),
            PUBLIC.replace('class Check:', 'from other import update\nclass Check:'),
            PUBLIC.replace('self.assertIsNone(token)', 'changes = other_input'),
            PUBLIC.replace('self.assertIsNone(token)', 'changes, token = invoke(other_input)'),
            PUBLIC.replace("['pending']", '[unknown]'),
        ]:
            with self.subTest(text=text):
                receipt, source = fixture(text)
                self.assertEqual(development.nested_observations(receipt, NODE, source), [])
