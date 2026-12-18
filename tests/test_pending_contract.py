"""Durability at both sides of the file replacement, using synthetic receipts only."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from vcpn import core


SELECTOR = 'tests.test_counter.Counter'
ORIGINAL = b'def count(n):\n    pass\n\ndef other():\n    return 0\n'
ACCEPTED = ORIGINAL.replace(b'pass', b'return n + 17')


class SyntheticModel:
    identity = resume_identity = 'ollama:synthetic'
    provider = 'ollama'
    strict_anchors = True
    benchmark_model = {'details': {'quantization_level':'Q4_K_M'}, 'inference_sha256':'synthetic'}

    def complete(self, prompt, node, attempt):
        return core.canon({'body':'    return n + 17'}), (8, 4)


class Receipt:
    def __init__(self, fault=None):
        self.fault = fault
        self.seen = []

    def __call__(self, source, selectors, full):
        self.seen.append((source['counter.py'], list(selectors), full))
        self.last_revision = 'stale' if self.fault == 'stale' else core.revision(source)
        methods = [SELECTOR+'.test_count', SELECTOR+'.test_zero']
        self.last_selections = {SELECTOR: methods}
        self.last_checks = {'methods':dict.fromkeys(methods,'P'),
                            'subtests':{'caseA':'P','caseB':'P'}}
        if self.fault == 'subtest':
            self.last_checks['subtests'].pop('caseB')
        elif self.fault == 'method':
            self.last_checks['methods'].pop(methods.pop())
        elif self.fault == 'selection':
            self.last_selections = {}
        elif self.fault == 'skip':
            self.last_checks['subtests']['caseA'] = 'S'
        elif callable(self.fault):
            self.fault()
        return True, 'PASS', 'private verification output'


class InterruptedPromotion(unittest.TestCase):
    def interrupted(self, *, written=False):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        (root/'counter.py').write_bytes(ORIGINAL)
        plan = {'objective':'Keep the counter interface.', 'nodes':[
            dict(id='counter', file='counter.py', symbol='count', goal='Add seventeen.',
                 tests=[SELECTOR])]}
        state = core.State.init(root, plan)
        save = state.save

        def stop_on_done(data, kind, payload):
            if kind == 'NODE_DONE':
                raise InterruptedError('interrupted final database commit')
            save(data,kind,payload)

        stop = (patch.object(state,'save',side_effect=stop_on_done) if written else
                patch.object(core,'atomic_write',side_effect=InterruptedError('interrupted write')))
        try:
            with stop, self.assertRaises(InterruptedError):
                core.run(state,SyntheticModel(),navigator=True,verified_repair=True,
                         verifier=Receipt(),max_calls=1,max_attempts=1)
        finally:
            state.db.close()
        state = core.State(root)
        self.addCleanup(state.db.close)
        self.assertIsNotNone(state.get()['pending'])
        self.assertEqual(state.snapshot()['counter.py'], ACCEPTED if written else ORIGINAL)
        return state

    def test_resumes_exhausted_attempt_before_and_after_replacement(self):
        for written in (False,True):
            with self.subTest(written=written):
                state = self.interrupted(written=written)
                state.export()
                pulse = (state.cap/'handoff.pulse.json').read_text(encoding='utf-8')
                verifier = Receipt()
                self.assertTrue(core.recover(state,verifier))
                self.assertFalse(core.recover(state,verifier))
                self.assertEqual(verifier.seen,[(ACCEPTED,[SELECTOR],True)])
                d = state.get()
                self.assertEqual(state.snapshot()['counter.py'],ACCEPTED)
                self.assertEqual(d['revision'],core.revision(state.snapshot()))
                self.assertEqual(d['nodes']['counter']['status'],'DONE')
                self.assertEqual((d['calls'],d['input_tokens'],d['output_tokens']),(1,8,4))
                self.assertIsNone(d['pending'])
                self.assertIsNone(state.db.execute('SELECT 1 FROM pending_promotion').fetchone())
                exported = pulse + core.canon(d) + core.canon(state.events())
                self.assertNotIn('return n + 17',exported)
                self.assertNotIn('private verification output',exported)
                self.assertNotIn('caseB',exported)

    def test_incomplete_receipts_never_commit_either_revision(self):
        for written in (False,True):
            state = self.interrupted(written=written)
            initial = state.get()
            for fault in ('stale','subtest','method','selection','skip'):
                with self.subTest(written=written,fault=fault):
                    with self.assertRaises(core.VCPNError):
                        core.recover(state,Receipt(fault))
                    self.assertEqual(state.get(),initial)
                    self.assertEqual(state.snapshot()['counter.py'],ACCEPTED if written else ORIGINAL)
            self.assertTrue(core.recover(state,Receipt()))

    def test_real_recovery_refuses_host_verification(self):
        state = self.interrupted()
        for verifier in (None,core.verify):
            with self.assertRaises(core.VCPNError):
                core.recover(state,verifier)
        self.assertEqual(state.snapshot()['counter.py'],ORIGINAL)

    def test_project_or_roadmap_changes_stop_before_verification(self):
        for name, key in (('manifest.yaml','objective'),('roadmap.graph.json','nodes')):
            with self.subTest(name=name):
                state = self.interrupted()
                path = state.cap/name
                content = core.read_json(path)
                content[key] = 'changed'
                core.write_json(path,content)
                verifier = Receipt()
                with self.assertRaises(core.VCPNError):
                    core.recover(state,verifier)
                self.assertFalse(verifier.seen)
                self.assertEqual(state.snapshot()['counter.py'],ORIGINAL)

    def test_recovery_never_overwrites_an_edit_during_verification(self):
        state = self.interrupted()
        external = ORIGINAL + b'# external edit\n'
        verifier = Receipt(lambda: (state.root/'counter.py').write_bytes(external))
        with self.assertRaises(core.VCPNError):
            core.recover(state,verifier)
        self.assertEqual(state.snapshot()['counter.py'],external)
        self.assertIsNotNone(state.get()['pending'])

    def test_scope_is_checked_even_with_consistent_payload_hashes(self):
        for changed in (ACCEPTED.replace(b'return 0',b'return 1'),
                        ACCEPTED.replace(b'count(n)',b'count(n, extra)')):
            with self.subTest(changed=changed):
                state = self.interrupted()
                d = state.get()
                d['pending']['after'] = core.revision({'counter.py':changed})
                state.db.execute('UPDATE pending_promotion SET candidate=?, intent=?',
                                 (changed,core.digest(core.canon(d['pending']))))
                state.save(d,'SYNTHETIC_CORRUPTION',{})
                verifier = Receipt()
                with self.assertRaises(core.VCPNError):
                    core.recover(state,verifier)
                self.assertFalse(verifier.seen)
                self.assertEqual(state.snapshot()['counter.py'],ORIGINAL)
