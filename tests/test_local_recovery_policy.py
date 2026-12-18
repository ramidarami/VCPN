"""Recovery and policy selection using synthetic source and receipts only."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from test_pending_contract import ACCEPTED, ORIGINAL, SELECTOR, Receipt, SyntheticModel
from vcpn import cli, core
from vcpn.local_verifier import LocalVerifier


class LocalRollback(unittest.TestCase):
    def setUp(self):
        # A bug in recovery must fail the test before starting a subprocess.
        self.execute = patch.object(core.subprocess, 'run', side_effect=AssertionError('host execution'))
        self.execute.start()
        self.addCleanup(self.execute.stop)

    def staged(self, *, written=True, local=True):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root/'counter.py').write_bytes(ORIGINAL)
        plan = {'nodes':[dict(id='counter', file='counter.py', symbol='count',
                              goal='Add seventeen.', tests=[SELECTOR])]}
        state = core.State.init(root, plan)
        self.addCleanup(state.db.close)
        verifier = LocalVerifier() if local else Receipt()
        verifier.seen, verifier.fault = [], None
        stop = '_finish_promotion' if written else 'atomic_write'
        with patch.object(LocalVerifier, '__call__', Receipt.__call__), \
                patch.object(core, stop, side_effect=InterruptedError('simulated interruption')), \
                self.assertRaises(InterruptedError):
            core.run(state, SyntheticModel(), navigator=True, verifier=verifier, max_calls=1, max_attempts=1)
        self.assertIs(state.get()['pending']['local_staged'], local)
        self.assertEqual(state.snapshot()['counter.py'], ACCEPTED if written else ORIGINAL)
        self.assertEqual(verifier.seen, [(ACCEPTED,[SELECTOR],True)])
        return state

    def test_run_stages_origin_and_rollback_keeps_spent_attempts(self):
        state = self.staged()
        self.assertTrue(core.recover(state, LocalVerifier(), rollback=True))
        with self.assertRaisesRegex(core.VCPNError, 'attempt budget exhausted'):
            core.run(state, SyntheticModel(), navigator=True, verifier=Receipt(), max_calls=2, max_attempts=1)
        self.assertEqual(state.get()['calls'], 1)

    def test_rollback_both_sides_once_without_verification_or_budget_reset(self):
        for written in (False, True):
            with self.subTest(written=written):
                state = self.staged(written=written)
                expected = state.get()
                expected['pending'] = None
                expected['nodes']['counter']['status'] = 'ACTIVE'
                with patch.object(LocalVerifier, '__call__', side_effect=AssertionError('verification')):
                    self.assertTrue(core.recover(state, LocalVerifier(), rollback=True))
                    self.assertFalse(core.recover(state, LocalVerifier(), rollback=True))
                self.assertEqual(state.get(), expected)
                self.assertEqual(state.snapshot()['counter.py'], ORIGINAL)
                self.assertIsNone(state.db.execute('SELECT 1 FROM pending_promotion').fetchone())
                self.assertIsNone(core.read_json(state.cap/'handoff.pulse.json')['pending'])
                self.assertEqual([e['kind'] for e in state.events()].count('RECOVER_ROLLBACK'), 1)
                self.assertNotIn('return n + 17', core.canon(state.events()))

    def test_interruption_after_restoring_bytes_retains_retryable_intent(self):
        state = self.staged()
        previous = state.get()
        save = state.save

        def interrupt(data, kind, event):
            if kind == 'RECOVER_ROLLBACK':
                raise InterruptedError('commit interrupted')
            save(data, kind, event)

        with patch.object(state, 'save', side_effect=interrupt), self.assertRaises(InterruptedError):
            core.recover(state, LocalVerifier(), rollback=True)
        self.assertEqual(state.snapshot()['counter.py'], ORIGINAL)
        self.assertEqual(state.get(), previous)
        self.assertTrue(core.recover(state, LocalVerifier(), rollback=True))

    def test_isolated_recovery_remains_required_for_promotion(self):
        state = self.staged()
        for verifier in (None, core.verify, LocalVerifier()):
            with self.assertRaisesRegex(core.VCPNError, 'isolated verifier'):
                core.recover(state, verifier)
        for verifier in (None, core.verify, Receipt()):
            with self.assertRaises(core.VCPNError):
                core.recover(state, verifier, rollback=True)
        self.assertEqual(state.get()['nodes']['counter']['status'], 'VERIFYING')
        self.assertTrue(core.recover(state, Receipt()))
        self.assertEqual(state.get()['nodes']['counter']['status'], 'DONE')

    def test_nonlocal_or_unknown_intent_cannot_be_rolled_back(self):
        for origin in ('isolated', 'unknown', 'legacy'):
            with self.subTest(origin=origin):
                state = self.staged(local=False)
                data = state.get()
                if origin == 'unknown':
                    del data['pending']['local_staged']
                    state.db.execute('UPDATE pending_promotion SET intent=?',
                                     (core.digest(core.canon(data['pending'])),))
                if origin == 'legacy':
                    data['pending'] = {k:data['pending'][k] for k in ('before','after','node')}
                    state.db.execute('DELETE FROM pending_promotion')
                state.save(data, 'SYNTHETIC_INTENT', {})
                with self.assertRaises(core.VCPNError):
                    core.recover(state, LocalVerifier(), rollback=True)
                self.assertEqual(state.get(), data)
                self.assertEqual(state.snapshot()['counter.py'], ACCEPTED)

    def test_rollback_refuses_payload_contract_and_source_changes(self):
        for field in ('original', 'candidate', 'contract', 'source'):
            with self.subTest(field=field):
                state = self.staged()
                if field == 'contract':
                    core.write_json(state.cap/'manifest.yaml', {'name':'changed'})
                elif field == 'source':
                    (state.root/'counter.py').write_bytes(ACCEPTED + b'# edit\n')
                else:
                    with state.db:
                        state.db.execute(f'UPDATE pending_promotion SET {field}=?', (b'edited',))
                before = state.snapshot(), state.get()
                with self.assertRaises(core.VCPNError):
                    core.recover(state, LocalVerifier(), rollback=True)
                self.assertEqual((state.snapshot(), state.get()), before)

    def test_rollback_never_overwrites_a_change_during_scope_check(self):
        state = self.staged()
        external = ACCEPTED + b'# external edit\n'
        restore = core.restore_partial

        def changed(*args):
            candidate = restore(*args)
            (state.root/'counter.py').write_bytes(external)
            return candidate

        with patch.object(core, 'restore_partial', side_effect=changed), self.assertRaises(core.VCPNError):
            core.recover(state, LocalVerifier(), rollback=True)
        self.assertEqual(state.snapshot()['counter.py'], external)
        self.assertIsNotNone(state.get()['pending'])

    def test_cli_rollback_needs_flag_and_does_not_grant_execution_consent(self):
        state = self.staged()
        args = ['--project', str(state.root), 'recover', '--rollback']
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()), patch('sys.stdin.isatty', return_value=True), \
                patch('builtins.input', side_effect=['NO','ALLOW']) as prompt:
            self.assertEqual(cli.main(args), 2)
            prompt.assert_not_called()
            args.append('--allow-local-exec')
            self.assertEqual(cli.main(args), 2)
            self.assertEqual(state.snapshot()['counter.py'], ACCEPTED)
            self.assertEqual(cli.main(args), 0)
            self.assertEqual(cli.main(args), 0)
            self.assertEqual(prompt.call_count, 2)
        self.assertFalse((state.cap/'local-exec-consent.json').exists())
        self.assertEqual(state.snapshot()['counter.py'], ORIGINAL)


class PolicyBanner(unittest.TestCase):
    def test_display_matches_run_configuration(self):
        hyperv = ['--sandbox','hyperv','--verified-local-service']
        local = ['--allow-local-exec']
        for flags, policy, warning in (
                (hyperv, 'guarded', ''),
                (hyperv + ['--repair-policy','shadow'], 'shadow', ''),
                (hyperv + ['--repair-policy','guided'], 'guided', ''),
                (hyperv + ['--live-review'], 'guided', ''),
                (local, 'guided', 'local D uses guided'),
                (local + ['--mode','A'], 'legacy', 'one legacy attempt'),
                (local + ['--mode','A','--control-retries'], 'control', ''),
                (local + ['--no-navigator'], 'legacy', '')):
            with self.subTest(flags=flags):
                args = cli.build_parser().parse_args(['run','--provider','ollama','--model','sample',*flags])
                with patch.object(cli,'choose_verifier'), patch.object(cli,'ollama_adapter',return_value=SyntheticModel()), \
                        patch.object(cli,'run',return_value=True) as run, patch.object(cli,'State') as state, \
                        redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
                    state.get.return_value = {'nodes':{}}
                    self.assertEqual(cli.execute(args,state), 0)
                self.assertIn('Repair policy: ' + policy, out.getvalue())
                self.assertEqual(bool(err.getvalue()), bool(warning))
                self.assertIn(warning, err.getvalue())
                verified = policy in ('guarded','shadow')
                self.assertEqual(run.call_args.kwargs['verified_repair'], verified)
                self.assertEqual(run.call_args.kwargs['repair_policy'], policy if verified else None)
