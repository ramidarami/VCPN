"""Exercise the user-facing handoff. Receipts here are simulated. No candidate runs."""
from contextlib import redirect_stdout, redirect_stderr
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from vcpn import bridge, cli, core, memory
from vcpn.progress import Session
from vcpn.walkthrough import _fixture


class Receipt:
    def __init__(self):
        self.calls = []
        self.last_selections = None
        self.alter = lambda methods: None

    def __call__(self, source, selectors, full):
        self.calls.append((selectors, full))
        self.last_revision = core.revision(source)
        self.last_checks = {'methods': {s: 'P' for s in selectors}, 'subtests': {}}
        self.alter(self.last_checks)
        return True, 'PASS', 'simulated'


class Bridge(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / 'sample'
        self.path = self.root.parent / 'draft.py'
        for name, content in _fixture().items():
            file = self.root / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(content)
        self.state = core.State.init(self.root, core.read_json(self.root / 'plan.json'))
        self.addCleanup(self.state.db.close)
        self.before = self.state.snapshot()
        self.receipt = Receipt()

    def cmd(self, *args, code=0):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            ret = cli.main(['--project', str(self.root), *map(str, args)])
        self.assertEqual(ret, code, out.getvalue())
        return out.getvalue()

    def draft(self):
        self.cmd('next', '--draft', self.path)
        self.replace('raise NotImplementedError', 'return 5')

    def replace(self, old, new):
        self.path.write_text(self.path.read_text().replace(old, new), encoding='utf8')

    def preview(self):
        return self.cmd('review', self.path).split('Candidate SHA256: ')[1].strip()

    def approve(self, digest, code=0):
        with patch('vcpn.hyperv.HyperVVerifier', return_value=self.receipt):
            return self.cmd('review', self.path, '--apply', digest, '--hyperv-session', 'session',
                            '--hyperv-media', 'media', code=code)

    def test_next_and_decision_for_current_step_only(self):
        memory.record(self.state, 'rule', 'do not change units')
        memory.record(self.state, 'later', 'unrelated', 'offer')
        task = json.loads(self.cmd('next', '--json'))
        self.assertEqual(task['next']['symbol'], 'shipping_fee')
        self.assertEqual(task['next']['decisions'][0]['text'], 'do not change units')
        self.assertNotIn('unrelated', str(task))
        self.assertNotIn('NotImplementedError', str(task))
        self.assertNotIn(str(self.root), str(task))

    def test_mcp_default_denies_task_and_opt_in_grants_only_current_brief(self):
        for share in (False, True):
            session = Session(self.root, share)
            session.state = 'ready'
            call = dict(jsonrpc='2.0', id=1, method='tools/call', params=dict(name='vcpn_next'))
            reply = session.rpc(call)
            self.assertEqual('error' not in reply, share)
            self.assertEqual('shipping_fee' in str(reply), share)
            self.assertNotIn('NotImplementedError', str(reply))
            self.assertNotIn('shipping_fee', str(session.call()))
            call['params']['arguments'] = {'project': '.'}
            self.assertIn('error', session.rpc(call))

    def test_missing_or_stale_capsule_never_shares_old_task(self):
        session = Session(self.root, True)
        (self.root / 'shop.py').write_text('# drift\n')
        self.assertIn('Source changed', self.cmd('next', code=2))
        msg = session.call('vcpn_next')
        self.assertTrue(msg['isError'])
        self.assertNotIn('shipping_fee', str(msg))

    def test_export_refuses_overwrite_and_in_project_paths(self):
        self.cmd('next', '--draft', self.root / '.draft.py', code=2)
        self.path.write_text('keep')
        self.cmd('next', '--draft', self.path, code=2)
        self.assertEqual(self.path.read_text(), 'keep')

    def test_preview_keeps_worktree_and_state_unchanged(self):
        self.draft()
        before = self.state.get()
        with patch('vcpn.hyperv.HyperVVerifier', side_effect=AssertionError):
            self.assertRegex(self.preview(), '^[a-f0-9]{64}$')
            self.replace('return 5', 'return 6')
            self.cmd('review', self.path, '--apply', 'incorrect', code=2)
        self.assertEqual(self.before, self.state.snapshot())
        self.assertEqual(before, self.state.get())

    def test_rejects_stale_ticket_after_decision(self):
        self.draft()
        memory.record(self.state, 'currency', 'keep')
        self.assertIn('ticket', self.cmd('review', self.path, code=2))

    def test_rejects_signature_change_escape_and_syntax(self):
        self.draft()
        orig = self.path.read_bytes()
        for old, new in [('total', 'extra'), ('return 5', 'return 5\noutside = 0'), ('return 5', 'if :')]:
            self.path.write_bytes(orig)
            self.replace(old, new)
            self.cmd('review', self.path, code=2)
        self.assertEqual(self.before, self.state.snapshot())

    def test_preview_hash_cannot_approve_later_edit(self):
        self.draft()
        key = self.preview()
        self.replace('return 5', 'return 6')
        self.approve(key, code=2)
        self.assertEqual(self.receipt.calls, [])
        self.assertEqual(self.before, self.state.snapshot())

    def test_no_real_verifier_without_session(self):
        self.draft()
        with patch.dict('os.environ', {}, clear=True):
            self.assertIn('Hyper-V', self.cmd('review', self.path, '--apply', self.preview(), code=2))
        self.assertEqual(self.before, self.state.snapshot())

    def test_missing_check_or_failed_mark_blocks_and_hud_still_works(self):
        self.draft()
        key = self.preview()
        for change in (lambda checks: checks['methods'].clear(),
                       lambda checks: checks['subtests'].update(detail='F')):
            self.receipt.alter = change
            self.approve(key, code=2)
            self.cmd('hud')
            self.assertEqual(self.before, self.state.snapshot())
            self.assertEqual(self.state.get()['calls'], 0)
            self.assertIsNone(self.state.get()['pending'])

    def test_previous_check_and_final_discovery_required(self):
        self.draft()
        first = self.preview()
        self.approve(first)
        self.cmd('hud')
        self.assertEqual(self.state.get()['revision'], first)
        self.assertEqual(bridge.brief(self.root)['done'], 1)
        self.path = self.root.parent / 'offer.py'
        self.cmd('next', '--draft', self.path)
        self.replace('return False', 'return total >= 50')
        key = self.preview()
        def regress(checks):
            if len(checks['methods']) > 1:
                checks['methods'].pop(next(iter(checks['methods'])))
        self.receipt.alter = regress
        self.approve(key, code=2)
        self.assertEqual(core.revision(self.state.snapshot()), first)
        self.receipt.alter = lambda checks: None
        self.approve(key)
        self.assertTrue(self.receipt.calls[-1][1])
        self.assertEqual(len(self.receipt.calls[-1][0]), 2)
        self.assertEqual([e['kind'] for e in self.state.events()].count('HANDOFF_RECHECK'), 2)
        self.assertIsNone(bridge.brief(self.root)['next'])
        self.assertEqual(self.state.get()['calls'], 0)

    def test_interrupt_retains_recovery_payload_and_isolation(self):
        self.draft()
        key = self.preview()
        with patch('vcpn.core.atomic_write', side_effect=OSError('simulated interruption')):
            self.approve(key, code=2)
        self.assertTrue(self.state.get()['pending']['requires_isolation'])
        self.cmd('next', code=2)
        with self.assertRaises(core.VCPNError):
            core.recover(self.state)
        self.assertEqual(self.before, self.state.snapshot())
