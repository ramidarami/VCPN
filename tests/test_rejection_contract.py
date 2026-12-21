import copy
import json
from pathlib import Path
import tempfile
import unittest

from vcpn import core, rejection_contract as contract


class ReceiptVerifier:
    def __init__(self, receipts):
        self.receipts = iter(receipts)

    def __call__(self, source, *, full):
        assert full and contract.TEST_PATH in source
        self.last_revision = core.revision(source)
        self.last_checks = {'methods': next(self.receipts), 'subtests': {}}
        ok = set(self.last_checks['methods'].values()) == {'P'}
        return ok, 'PASS' if ok else 'SEMANTIC', ''


class RejectionContracts(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.ref, self.draft = self.base/'ref', self.base/'draft'
        for path in (self.ref, self.draft):
            path.mkdir()
            (path/'example.py').write_bytes(b'')
        self.spec = {'module':'example', 'factory':'create', 'operation':'operate',
                     'contexts':[{'id':'clean','args':[],'prefix':[]},
                                 {'id':'after_edit','args':[3],'prefix':[{'kind':'valid'}]}],
                     'rejections':[{'id':'bad_command','entry':{'kind':'unknown'},'status':'invalid'}]}
        prefix = 'tests.test_vcpn_rejection_contract.RejectionContract.'
        self.one = prefix+'test_clean__bad_command'
        self.two = prefix+'test_after_edit__bad_command'
        self.ordinary = 'tests.test_local.Smoke.test_retained'

    def test_creates_bounded_cross_product(self):
        program, ids = contract.compile_contract(self.spec)
        compile(program, 'generated.py', 'exec')
        self.assertEqual(ids, {'test_clean__bad_command', 'test_after_edit__bad_command'})
        longer = copy.deepcopy(self.spec)
        longer['rejections'] = [dict(id=f'r_{i}', entry=None, status='invalid') for i in range(7)]
        with self.assertRaisesRegex(ValueError, 'at most'):
            contract.compile_contract(longer)

    def test_recovers_failure_and_preserves_working_checks(self):
        vp = ReceiptVerifier([{self.one:'P',self.two:'F',self.ordinary:'P'},
                              {self.one:'P',self.two:'P',self.ordinary:'P'}])
        row = contract.compare(self.ref,self.draft,self.spec,vp)
        self.assertTrue(row['accepted'])
        self.assertEqual(row['reference_contract_pass'],1)
        self.assertEqual(row['candidate_contract_pass'],2)
        self.assertEqual(row['recovered_checks'],[self.two])
        self.assertFalse((self.draft/contract.TEST_PATH).exists())

    def test_refuses_development_pass_loss(self):
        vp = ReceiptVerifier([{self.one:'P',self.two:'F',self.ordinary:'P'},
                              {self.one:'P',self.two:'P',self.ordinary:'F'}])
        row = contract.compare(self.ref,self.draft,self.spec,vp)
        self.assertFalse(row['accepted'])
        self.assertEqual(row['lost_checks'],[self.ordinary])

    def test_requires_each_probe_and_completed_outcome(self):
        for incomplete in ({self.one:'P'}, {self.one:'P',self.two:'S'}):
            with self.subTest(incomplete=incomplete), self.assertRaises(ValueError):
                contract.compare(self.ref,self.draft,self.spec,ReceiptVerifier([incomplete]))

    def test_refuses_changed_tests_before_execution(self):
        (self.draft/'test_edited.py').touch()
        with self.assertRaisesRegex(ValueError,'identical'):
            contract.compare(self.ref,self.draft,self.spec,ReceiptVerifier([]))

    def test_refuses_changed_project_during_verification(self):
        tested = self.draft/'example.py'
        vp = ReceiptVerifier([{self.one:'P',self.two:'P'}, {self.one:'P',self.two:'P'}])

        def advancing(source, *, full):
            checked = vp(source, full=full)
            advancing.last_checks = vp.last_checks
            advancing.last_revision = vp.last_revision
            tested.write_bytes(b'# changed')
            return checked
        with self.assertRaisesRegex(ValueError,'changed while'):
            contract.compare(self.ref,self.draft,self.spec,advancing)

    def test_manifest_rejects_duplicate_keys(self):
        path = self.base/'contract.json'
        path.write_bytes(b'{"module":"a","module":"b"}')
        with self.assertRaisesRegex(ValueError,'unique'):
            contract._read_spec(path)

    def test_invalid_symbols_and_collision_with_reserved_test(self):
        malformed = dict(self.spec, module='sample.bad')
        with self.assertRaisesRegex(ValueError,'identifiers'):
            contract.compile_contract(malformed)
        path = self.draft/contract.TEST_PATH
        path.parent.mkdir()
        path.touch()
        with self.assertRaisesRegex(ValueError,'already in use'):
            contract.compare(self.ref,self.draft,self.spec,ReceiptVerifier([]))

    def test_read_spec_accepts_valid_utf8(self):
        path=self.base/'manifest.json'
        path.write_text(json.dumps(self.spec),encoding='utf8')
        self.assertEqual(contract._read_spec(path),self.spec)

    def test_export_never_runs_project_code_or_requires_hyperv(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from types import SimpleNamespace

        path=self.base/'manifest.json'
        path.write_text(json.dumps(self.spec),encoding='utf8')
        output=StringIO()
        with redirect_stdout(output):
            self.assertEqual(contract.execute(SimpleNamespace(command='contract-export',spec=path,example=False)),0)
        self.assertEqual(output.getvalue().encode(),contract.compile_contract(self.spec)[0])
