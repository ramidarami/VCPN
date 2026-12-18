"""The only local code invoked here is the checksum-pinned shipping example."""
from contextlib import closing, redirect_stdout
import importlib.util
import io
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from vcpn import core, watch, watch_checks, walkthrough


def project(folder, src):
    folder.mkdir()
    for name, body in src.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)


SAVED = (True, {'existing', 'new'}, 2)
REGRESSED = (False, {'new'}, 2)


class Watcher(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        work = Path(tmp.name)
        self.root = work / 'shop'
        self.store = work / 'store'
        project(self.root, walkthrough._fixture())
        self.file = self.root / 'shop.py'
        self.before = self.file.read_bytes()
        self.events = []
        self.guard = watch.Guard(self.root, self.store, lambda kind, **fields: self.events.append((kind, fields)))
        self.addCleanup(self.guard.stop)
        self.guard.interval = .025
        self.guard.debounce = .065
        self.worker = self.enter_patch('vcpn.watch_checks.run', return_value=SAVED)

    def enter_patch(self, *args, **kwargs):
        item = patch(*args, **kwargs)
        self.addCleanup(item.stop)
        return item.start()

    def wait(self, state):
        stop = time.monotonic() + 8
        while time.monotonic() < stop:
            info = self.guard.status()
            if info['state'] == state:
                return info
            time.sleep(.01)
        self.fail(f'Expected {state}, saw {self.guard.status()} events {self.events}')

    def start(self, automatic=True, auto_rollback=False):
        self.guard.configure('local', 'unittest', automatic, auto_rollback)
        self.guard.start()
        if not automatic:
            self.guard.check()
        return self.wait('passed')

    def regression(self, auto=False):
        self.start(auto_rollback=auto)
        self.worker.return_value = REGRESSED
        self.file.write_bytes(self.before + b'\n# changed\n')
        return self.wait('restored' if auto else 'regression')

    def test_discovery_never_imports_test_module(self):
        (self.root / 'test_independent.py').write_bytes(b'raise RuntimeError\ndef test_x(): pass\n')
        info = watch.discover(self.root)
        self.assertEqual((info['test_files'], info['unittest'], info['pytest']), (2, 2, 1))
        self.assertEqual(info['framework'], 'pytest')
        self.worker.assert_not_called()

    def test_off_and_explicit_check_modes(self):
        self.guard.start()
        self.wait('watching')
        with self.assertRaises(ValueError):
            self.guard.check()
        with self.assertRaises(ValueError):
            self.guard.configure('off', automatic=True)
        with self.assertRaises(ValueError):
            self.guard.configure('hyperv', 'pytest', True)
        self.guard.configure('local', 'unittest', False)
        self.wait('watching')
        self.file.write_bytes(self.before + b'\n')
        time.sleep(.25)
        self.worker.assert_not_called()
        self.guard.check()
        self.wait('passed')
        self.assertEqual(self.worker.call_count, 1)

    def test_debounce_manual_rollback_no_retrigger_and_backup(self):
        item = self.regression()
        changed = self.file.read_bytes()
        self.assertTrue(item['can_rollback'])
        self.assertEqual((item['passed'], item['lost'], item['total']), (1, 1, 2))
        self.assertEqual(self.guard.rollback(item['revision'])['state'], 'restored')
        self.assertEqual(self.file.read_bytes(), self.before)
        with closing(sqlite3.connect(self.store / 'guard.sqlite3')) as db:
            row = db.execute("SELECT data FROM blobs WHERE slot='before_rollback' AND path='shop.py'").fetchone()
        self.assertEqual(row[0], changed)
        time.sleep(.28)
        self.assertEqual(self.worker.call_count, 2)
        with self.assertRaises(ValueError):
            self.guard.rollback(item['revision'])
        self.assertNotIn(self.before.decode(), str(self.events))

    def test_auto_requires_new_green_in_same_session(self):
        self.start(auto_rollback=True)
        self.guard.stop()
        self.file.write_bytes(self.before + b'\n')
        self.worker.return_value = REGRESSED
        self.guard.start()
        item = self.wait('regression')
        self.assertTrue(item['can_rollback'])
        self.assertEqual(self.file.read_bytes(), self.before + b'\n')
        self.guard.rollback(item['revision'])
        self.assertEqual(self.file.read_bytes(), self.before)

    def test_auto_rolls_back_known_loss_once(self):
        item = self.regression(auto=True)
        self.assertEqual(item['baseline'], item['revision'])
        self.assertEqual(self.file.read_bytes(), self.before)
        time.sleep(.28)
        self.assertEqual(self.worker.call_count, 2)
        self.assertIn('watch.regression', [k for k, _ in self.events])

    def test_restart_recovers_manual_button_without_retesting(self):
        self.start(automatic=False)
        self.guard.stop()
        self.file.write_bytes(self.before + b'\n')
        self.guard = watch.Guard(self.root, self.store, lambda *a, **kw: None)
        self.addCleanup(self.guard.stop)
        self.guard.configure('local', 'unittest', False)
        self.guard.start()
        item = self.wait('watching')
        if not item['revision']:
            self.guard._tick()
        item = self.guard.status()
        self.assertTrue(item['can_rollback'])
        self.guard.rollback(item['revision'])
        self.assertEqual(self.file.read_bytes(), self.before)
        self.assertEqual(self.worker.call_count, 1)

    def test_replaced_root_cannot_inherit_approval(self):
        self.guard.configure('local', 'unittest', True)
        self.root.rename(self.root.with_name('previous'))
        project(self.root, walkthrough._fixture())
        self.guard.start()
        self.wait('error')
        self.worker.assert_not_called()

    def test_edit_after_receipt_not_overwritten(self):
        item = self.regression()
        changed = self.before + b'\n# second edit\n'
        self.file.write_bytes(changed)
        with self.assertRaises(ValueError):
            self.guard.rollback(item['revision'])
        self.assertEqual(self.file.read_bytes(), changed)

    def test_no_deletion_of_new_files(self):
        self.start(auto_rollback=True)
        self.worker.return_value = REGRESSED
        (self.root / 'new_file.txt').write_text('preserve')
        self.assertFalse(self.wait('regression')['can_rollback'])
        self.assertEqual((self.root / 'new_file.txt').read_text(), 'preserve')

    def test_missing_previous_test_blocks_green_even_on_pass_result(self):
        saved = self.start()
        self.worker.return_value = (True, {'new'}, 1)
        self.file.write_bytes(self.before + b'\n')
        item = self.wait('regression')
        self.assertEqual(item['lost'], 1)
        self.assertEqual(item['baseline'], saved['revision'])

    def test_weakened_test_body_blocks_before_execution(self):
        self.start(auto_rollback=True)
        (self.root / 'tests' / 'test_shop.py').write_bytes(b'\n')
        item = self.wait('unavailable')
        self.assertEqual(item['reason'], 'checks_changed')
        self.assertEqual(self.worker.call_count, 1)
        self.assertFalse(item['can_rollback'])

    def test_partial_prior_pass_protected_without_rollback(self):
        self.worker.return_value = (False, {'a'}, 2)
        self.guard.configure('local', 'unittest', True, True)
        self.guard.start()
        self.assertIsNone(self.wait('failed')['baseline'])
        self.worker.return_value = (False, {'b'}, 2)
        self.file.write_bytes(self.before + b'\n')
        item = self.wait('regression')
        self.assertEqual(item['lost'], 1)
        self.assertFalse(item['can_rollback'])

    def test_discard_receipt_if_source_changes_during_test(self):
        def side(source, mode, framework, cancel, selectors):
            if self.worker.call_count == 1:
                self.file.write_bytes(self.before + b'\n# newer')
                return SAVED
            return REGRESSED
        self.worker.side_effect = side
        self.guard.configure('local', 'unittest', True)
        self.guard.start()
        item = self.wait('failed')
        self.assertIsNone(item['baseline'])
        self.assertEqual(item['lost'], 0)

    def test_pending_promotion_blocks_recovery(self):
        state = core.State.init(self.root, core.read_json(self.root / 'plan.json'))
        with closing(state.db):
            item = self.regression()
            row = state.get()
            row['pending'] = {'node': 'fee'}
            state.save(row, 'FIXTURE', {})
            with self.assertRaises(ValueError):
                self.guard.rollback(item['revision'])
        self.assertNotEqual(self.file.read_bytes(), self.before)

    def test_cancel_disables_pending_execution(self):
        started = threading.Event()
        def side(source, mode, framework, cancel, selectors):
            started.set()
            cancel.wait(3)
            return SAVED
        self.worker.side_effect = side
        self.guard.configure('local', 'unittest', True)
        self.guard.start()
        self.assertTrue(started.wait(5))
        self.guard.configure('off')
        self.wait('watching')
        self.assertIsNone(self.guard.status()['baseline'])
        self.guard.stop()
        self.assertFalse(self.guard.status()['running'])

    def test_refuse_project_local_store(self):
        with self.assertRaises(ValueError):
            watch.Guard(self.root, self.root / 'logs', self.guard._emit)

    def test_corrupt_snapshot_blocks_restore(self):
        item = self.regression()
        with closing(sqlite3.connect(self.store / 'guard.sqlite3')) as db, db:
            db.execute("UPDATE blobs SET data=? WHERE slot='green' AND path='shop.py'", (b'corrupt',))
        with self.assertRaises(ValueError):
            self.guard.rollback(item['revision'])
        self.assertNotEqual(self.file.read_bytes(), self.before)

    def test_debounce_burst(self):
        self.guard.debounce = .35
        self.start()
        for index in range(4):
            self.file.write_bytes(self.before + b'\n' * (1 + index))
            time.sleep(.04)
        self.wait('passed')
        self.assertEqual(self.worker.call_count, 2)

    def test_idle_polling_and_same_size_edit_with_preserved_timestamp(self):
        self.start()
        stamp = self.file.stat()
        with patch.object(self.guard._store, 'scan', wraps=self.guard._store.scan) as scan:
            time.sleep(.18)
            scan.assert_not_called()
            self.file.write_bytes(self.before.replace(b'False', b'True '))
            os.utime(self.file, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
            with self.guard._lock:
                self.guard._refresh = 0
            deadline = time.monotonic() + 5
            while self.worker.call_count == 1 and time.monotonic() < deadline:
                time.sleep(.02)
            self.assertEqual(self.worker.call_count, 2)


class CheckReceipts(unittest.TestCase):
    def test_no_empty_receipt_or_missing_pytest_pass(self):
        with patch('vcpn.watch_checks._local', return_value=(True, dict(methods={}, subtests={}))):
            with self.assertRaisesRegex(watch_checks.Unavailable, 'no_tests'):
                watch_checks.run({}, 'local', 'unittest', threading.Event())
        with patch('vcpn.watch_checks.importlib.util.find_spec', return_value=None):
            with self.assertRaisesRegex(watch_checks.Unavailable, 'pytest_missing'):
                watch_checks.run({}, 'local', 'pytest', threading.Event())

    def test_hyperv_never_falls_back_or_accepts_stale(self):
        with patch.dict(os.environ, {'VCPN_HYPERV_SESSION': 'session', 'VCPN_HYPERV_MEDIA': 'media'}):
            engine = Mock(return_value=(True, 'PASS', 'details'), last_revision='other')
            with patch('vcpn.hyperv.HyperVVerifier', return_value=engine):
                with self.assertRaisesRegex(watch_checks.Unavailable, 'hyperv_receipt'):
                    watch_checks.run({}, 'hyperv', 'unittest', threading.Event())
                engine.last_revision = core.revision({})
                engine.last_checks = dict(methods={'test': 'P'}, subtests={})
                ok, passed, total = watch_checks.run({}, 'hyperv', 'unittest', threading.Event())
                self.assertTrue(ok and len(passed) == total == 1)

    def test_trusted_shipping_unittest_and_optional_pytest(self):
        source = walkthrough._fixture()
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch) / 'fixture'
            project(root, source)
            with redirect_stdout(io.StringIO()):
                walkthrough.start(root)
                partial = core.sources(root)
                walkthrough.resume(root)
                complete = core.sources(root)
        frameworks = ['unittest']
        if importlib.util.find_spec('pytest') is not None:
            frameworks.append('pytest')
        for framework in frameworks:
            with self.subTest(framework=framework):
                cancel = threading.Event()
                selectors = ['tests.test_shop.Shipping.test_small_order']
                ok, ids, total = watch_checks.run(complete, 'local', framework, cancel, selectors)
                self.assertTrue(ok and len(ids) == total == 2)
                ok, remaining, total = watch_checks.run(partial, 'local', framework, cancel)
                self.assertFalse(ok)
                self.assertEqual((len(remaining), total, len(ids - remaining)), (1, 2, 1))
                with self.assertRaisesRegex(watch_checks.Unavailable, 'missing_selection'):
                    watch_checks.run(complete, 'local', framework, cancel, ['tests.test_shop.Absent'])
