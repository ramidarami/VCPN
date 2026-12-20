"""Offline contracts, revision safety and the real watcher. All source examples stay inert."""
from contextlib import closing
from pathlib import Path
import json
import os
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch

from vcpn import core, structural, watch

BASE = b'def format_line(text):\n    return text.strip()\n'
STUB = b'def format_line(text):\n    pass\n'
RULES = dict(scope='', imports='', calls='', lock=True)


class Structural(unittest.TestCase):
    def compare(self, before, after, **rules):
        contract = structural.Contract({'lib.py':before}, {**RULES,**rules})
        return contract.compare({'lib.py':after})

    def test_stubs_and_required_call_reported_without_source_text(self):
        item = self.compare(BASE, STUB, calls='lib.py:format_line -> text.strip')
        self.assertEqual({'missing_call','stub'}, {x['code'] for x in item['issues']})
        self.assertNotIn('return text', json.dumps(item))

    def test_nested_scope_does_not_meet_direct_call_obligation(self):
        item = self.compare(BASE, b'def format_line(text):\n def f(): return text.strip()\n return f\n',
                            calls='lib.py:format_line -> text.strip')
        self.assertEqual('missing_call',item['issues'][0]['code'])

    def test_requires_real_declaration_at_approval(self):
        for args in (dict(scope='lib.py:missing'),dict(scope='../lib.py'),
                     dict(calls='lib.py:format_line -> save'), dict(imports='x...y'),dict(lock=1)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.compare(BASE,BASE,**args)

    def test_syntax_must_be_valid_at_approval(self):
        with self.assertRaises(ValueError):
            self.compare(b'return 999', BASE)

    def test_ambiguous_method_scope_is_refused(self):
        src=b'class X:\n def method(self): return 1\n def method(self): return 2'
        with self.assertRaises(ValueError):
            self.compare(src,src,scope='lib.py:X.method')

    def test_renaming_or_shadowing_a_definition(self):
        result=self.compare(BASE,BASE+STUB)
        self.assertIn('signature',[x['code'] for x in result['issues']])

    def test_class_contract_and_authorized_method_body(self):
        old=b'class View(A):\n def run(self): return 1'
        self.assertEqual('intact',self.compare(old,old.replace(b'1',b'2'),scope='lib.py:View.run')['state'])
        item=self.compare(old,old.replace(b'(A)',b'(B)'),scope='lib.py:View.run')
        self.assertEqual({'scope','signature'}, {x['code'] for x in item['issues']})

    def test_unsupported_dynamic_calls_never_executed(self):
        blob = b'raise AssertionError("must not run")\n'+BASE
        item=self.compare(blob,blob+b'getattr(remote,"send")()\n')
        self.assertEqual('intact',item['state'])

    def test_file_scope_and_unapproved_new_file(self):
        original = {'lib.py':BASE}
        contract=structural.Contract(original,dict(RULES,scope='lib.py'))
        item=contract.compare({**original,'src/extra.py':b'pass'})
        self.assertEqual('scope',item['issues'][0]['code'])

    def test_unlocked_changes_still_visible(self):
        self.assertEqual('review',self.compare(BASE, STUB,lock=False)['state'])
        self.assertEqual('violation',self.compare(BASE, BASE+b'import remote.io',lock=False,imports='remote')['state'])

    def test_declaration_order_and_comment_not_semantics(self):
        self.assertEqual('intact',self.compare(BASE, b'# note\n'+BASE,scope='lib.py:format_line')['state'])

    def test_token_equivalence_does_not_claim_behavior(self):
        item=self.compare(BASE, BASE.replace(b'strip',b'lstrip'))
        self.assertEqual(['lib.py'],item['changed'])
        self.assertNotIn('passed',item)
        self.assertNotIn('verified',item)


class StructureWorkspace(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base=Path(folder.name).resolve()
        self.root=base/'project'
        self.root.mkdir()
        self.file=self.root/'lib.py'
        self.file.write_bytes(BASE)
        self.vault=base/'private'
        self.events=[]
        self.g=self.guard()
        self.g._info['running']=True
        self.g._tick()
        self.worker=patch('vcpn.watch_checks.run',return_value=(True,{'a'},1))
        self.calls=self.worker.start()
        self.addCleanup(self.worker.stop)

    def guard(self):
        g=watch.Guard(self.root,self.vault,lambda kind,**fields:self.events.append(kind))
        self.addCleanup(g.stop)
        g.configure()
        g.debounce=0
        return g

    def params(self):
        return dict(consent=True,revision=self.g.status()['revision'],seal=self.g.structure_status()['seal'])

    def agree(self, **rules):
        self.g.structure_action('structure_accept',dict(self.params(),rules={**RULES,**rules}))

    def restore(self, **args):
        self.g.structure_action('structure_restore',{**self.params(),'path':'lib.py',**args})

    def tick(self):
        self.g._tick()
        self.g._tick()

    def defect(self):
        self.agree()
        self.file.write_bytes(STUB)
        self.tick()

    def test_empty_suite_never_becomes_green(self):
        self.defect()
        self.assertEqual('violation',self.g.structure_status()['state'])
        self.restore()
        self.assertEqual(BASE,self.file.read_bytes())
        self.assertIsNone(self.g.status()['baseline'])
        self.assertIsNone(self.g.status()['passed'])
        self.calls.assert_not_called()

    def test_no_implicit_consent_and_stale_approval(self):
        args=dict(self.params(),rules=RULES)
        with self.assertRaises(ValueError):
            self.g.structure_action('structure_accept',dict(args,consent=False))
        self.file.write_bytes(STUB)
        with self.assertRaises(ValueError):
            self.g.structure_action('structure_accept',args)
        self.assertFalse(self.g.structure_status()['seal'])

    def test_must_select_an_existing_finding(self):
        self.defect()
        for arg in (dict(path='../lib.py'),dict(path='random.py'),dict(consent=False),dict(seal='old')):
            with self.assertRaises(ValueError):
                self.restore(**arg)
        self.assertEqual(STUB,self.file.read_bytes())

    def test_restore_preserves_unrelated_changes(self):
        self.defect()
        outside=self.root/'other.py'
        outside.write_bytes(b'name=43')
        with self.assertRaises(ValueError):
            self.restore()
        self.tick()
        self.restore()
        self.assertEqual(b'name=43',outside.read_bytes())
        self.assertEqual(['other.py'],self.g.structure_status()['changed'])
        with closing(sqlite3.connect(self.g._store.path)) as db:
            self.assertEqual(STUB,db.execute('SELECT content FROM structure_backup').fetchone()[0])

    def test_restore_one_function_through_console_action(self):
        from vcpn.service import Service
        from vcpn import workspace as ws
        self.file.write_bytes(BASE + b'\ndef fee():\n    return 2\n')
        env = patch.dict(os.environ, VCPN_HOME=str(self.vault / 'profile'))
        env.start()
        self.addCleanup(env.stop)
        folder = ws.open_store(self.root, create=True)
        ws.settings(self.root, folder, create=True)
        service = Service(self.root, folder)
        self.addCleanup(service.stop)
        self.g = service.guard
        self.g._info['running'] = True
        self.g.debounce = 0
        self.tick()
        self.agree()
        changed = STUB + b'\ndef fee():\n    return 7\n'
        self.file.write_bytes(changed)
        self.tick()
        self.assertEqual({'lib.py':['format_line']}, service.status()['structure']['symbol_targets'])
        service.action('structure_restore_symbol', dict(self.params(), path='lib.py', symbol='format_line'))
        self.assertEqual(BASE + b'\ndef fee():\n    return 7\n', self.file.read_bytes())
        self.assertEqual('intact', self.g.structure_status()['state'])
        self.assertIsNone(self.g.status()['passed'])
        self.calls.assert_not_called()
        with closing(sqlite3.connect(self.g._store.path)) as db:
            self.assertEqual(changed, db.execute('SELECT content FROM structure_backup').fetchone()[0])

    def test_symbol_request_cannot_fall_back_or_apply_to_stale_edits(self):
        self.defect()
        args = dict(self.params(), path='lib.py')
        for symbol in (None, 'other', '../format_line'):
            with self.subTest(symbol=symbol), self.assertRaises(ValueError):
                self.g.structure_action('structure_restore_symbol', dict(args, symbol=symbol))
        self.assertEqual(STUB, self.file.read_bytes())
        self.file.write_bytes(STUB + b'# edited after approval\n')
        with self.assertRaises(ValueError):
            self.g.structure_action('structure_restore_symbol', dict(args, symbol='format_line'))
        self.assertEqual(STUB + b'# edited after approval\n', self.file.read_bytes())

    def test_ambiguous_and_invalid_files_only_offer_explicit_file_restore(self):
        self.agree()
        for broken in (BASE + STUB, STUB + b'x = (\n', b'@wrap\n' + STUB):
            with self.subTest(broken=broken):
                self.file.write_bytes(broken)
                self.tick()
                status = self.g.structure_status()
                self.assertEqual({}, status['symbol_targets'])
                self.assertEqual(['lib.py'], status['targets'])

    def test_partial_restore_preserves_crlf_bom_and_unterminated_sibling(self):
        bom = b'\xef\xbb\xbf'
        self.file.write_bytes(bom + BASE + b'\nfee = 2')
        self.tick()
        self.agree()
        self.file.write_bytes(bom + STUB.replace(b'\n', b'\r\n') + b'\r\nfee = 7')
        self.tick()
        self.g.structure_action('structure_restore_symbol', dict(self.params(), path='lib.py', symbol='format_line'))
        self.assertEqual(bom + BASE.replace(b'\n', b'\r\n') + b'\r\nfee = 7', self.file.read_bytes())

    def test_deleted_file_restore_and_late_arrival(self):
        self.agree()
        self.file.unlink()
        self.tick()
        self.file.write_bytes(b'x=1')
        with self.assertRaises(ValueError):
            self.restore()
        self.assertEqual(b'x=1',self.file.read_bytes())
        self.file.unlink()
        self.tick()
        self.restore()
        self.assertEqual(BASE,self.file.read_bytes())

    def test_possible_rename_does_not_duplicate_the_file(self):
        self.agree()
        self.file.rename(self.root/'renamed.py')
        self.tick()
        self.assertEqual([],self.g.structure_status()['targets'])
        with self.assertRaises(ValueError):
            self.restore()

    def test_protected_config_edit_stops_restore(self):
        self.defect()
        (self.root/'pyproject.toml').write_bytes(b'[project]\n')
        self.tick()
        self.assertEqual([],self.g.structure_status()['targets'])

    def test_tampered_bytes_and_restart(self):
        self.defect()
        with closing(sqlite3.connect(self.g._store.path)) as db, db:
            db.execute("UPDATE blobs SET data=? WHERE slot='structure'",(b'bad',))
        with self.assertRaises(ValueError):
            self.restore()
        self.assertEqual('unavailable', self.guard().structure_status()['state'])
        self.assertEqual(STUB,self.file.read_bytes())

    def test_failed_write_keeps_preimage_and_source(self):
        self.defect()
        with patch('vcpn.structure_store.os.replace',side_effect=PermissionError):
            with self.assertRaises(ValueError):
                self.restore()
        self.assertEqual(STUB,self.file.read_bytes())
        self.assertEqual([self.file],list(self.root.iterdir()))

    def test_stale_policy_after_reference_replacement(self):
        self.defect()
        old=self.params()
        self.agree(lock=False)
        with self.assertRaises(ValueError):
            self.restore(**old)

    def test_readonly_inspection_and_automatic_tests_are_independent(self):
        self.g.configure('local','unittest',True,True)
        self.tick()
        rev=self.g.status()['baseline']
        self.assertTrue(rev)
        self.calls.reset_mock()
        self.defect()
        self.calls.assert_not_called()
        self.assertEqual('structure_review',self.g.status()['reason'])
        self.assertEqual(rev,self.g.status()['baseline'])
        self.assertFalse(self.g.status()['can_rollback'])
        self.assertEqual(STUB,self.file.read_bytes())

    def test_manually_enabled_tests_do_not_run_on_structure_polls(self):
        self.g.configure('local','unittest',False,False)
        self.tick()
        self.defect()
        self.calls.assert_not_called()
        self.g.check()
        self.tick()
        self.calls.assert_called_once()

    def test_confirmation_removes_only_the_reference(self):
        self.defect()
        self.g.structure_action('structure_disable',self.params())
        self.assertEqual('off',self.guard().structure_status()['state'])
        self.assertEqual(STUB,self.file.read_bytes())

    def test_manual_request_cannot_follow_a_different_save(self):
        self.g.configure('local','unittest',False,False)
        self.tick()
        self.agree()
        self.g.check()
        self.file.write_bytes(STUB)
        self.tick()
        self.calls.assert_not_called()
        self.assertEqual('violation',self.g.structure_status()['state'])

    def test_test_failures_still_detected_for_permitted_structural_change(self):
        self.g.configure('local','unittest',True,False)
        self.tick()
        self.agree()
        self.calls.return_value=(False,set(),1)
        self.file.write_bytes(BASE.replace(b'strip()',b'lower()'))
        self.tick()
        self.assertEqual('intact',self.g.structure_status()['state'])
        self.assertEqual('regression',self.g.status()['state'])
        self.assertEqual(1,self.g.status()['lost'])

    def test_watcher_restart_debounce_and_self_write(self):
        self.agree()
        worker=self.guard()
        worker.interval=.025
        worker.debounce=.18
        def wait(state):
            until=time.monotonic()+8
            while time.monotonic()<until:
                if worker.structure_status()['state']==state:
                    return
                time.sleep(.012)
            self.fail(str(worker.structure_status()))
        worker.start()
        wait('intact')
        self.file.write_bytes(b'def partial(')
        time.sleep(.04)
        self.file.write_bytes(STUB)
        wait('violation')
        self.assertEqual(['stub'],[x['code'] for x in worker.structure_status()['issues']])
        worker.structure_action('structure_restore',dict(consent=True,revision=worker.status()['revision'],
                                 seal=worker.structure_status()['seal'],path='lib.py'))
        wait('intact')
        time.sleep(.26)
        self.assertEqual(BASE,self.file.read_bytes())
        self.assertEqual(1,self.events.count('structure.violation'))
        self.calls.assert_not_called()
