"""Completion must have a current receipt, even when there is no new edit."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_committed_coverage import Passing
from test_navigation_candidate import Model
from vcpn import cli, core


class CompletionGate(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / 'a.py').write_bytes(b'def keep(x):\n    pass\n')
        node = dict(id='keep', file='a.py', symbol='keep', goal='Keep the value.',
                    tests=['tests.test_values.TestKeep.test_value'])
        self.state = core.State.init(self.root, {'nodes': [node]})
        self.addCleanup(self.state.db.close)

    def finish(self):
        self.assertTrue(core.run(self.state, Model(['    return x']), navigator=True, verifier=Passing()))

    def test_missing_coverage_cannot_report_complete_again(self):
        self.finish()
        with self.state.db:
            self.state.db.execute('DELETE FROM committed_coverage')
        for fn in (core.run, core.run_project):
            model = Model([])
            with self.assertRaisesRegex(core.VCPNError, 'committed'):
                fn(self.state, model, navigator=True, verifier=Passing())
            self.assertFalse(model.prompts)

    def test_receipt_mismatch_refuses_handoff_before_model_mount(self):
        self.finish()
        with self.state.db:
            self.state.db.execute("UPDATE committed_coverage SET ids='[]'")
        model = Model([])
        model.identity = model.resume_identity = 'replacement'
        prior = self.state.get()['model']
        with self.assertRaisesRegex(core.VCPNError, 'committed'):
            core.run(self.state, model, navigator=True, verifier=Passing())
        self.assertEqual(self.state.get()['model'], prior)
        self.assertFalse(model.prompts)

    def test_no_new_call_for_valid_completion(self):
        self.finish()
        model = Model([])
        self.assertTrue(core.run(self.state, model, navigator=True, verifier=Passing()))
        self.assertFalse(model.prompts)

    def test_scripted_cli_does_not_silently_run_project_tests(self):
        args = cli.build_parser().parse_args(['run', '--allow-exec'])
        with patch('sys.stdin.isatty', return_value=False):
            with self.assertRaisesRegex(core.VCPNError, 'consent'):
                cli.choose_verifier(args, self.state, real=False)
