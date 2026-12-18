import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from vcpn import cli, core
from vcpn.hyperv import trial_receipt
from vcpn.models import LocalModel, ScriptedModel

EXAMPLE = Path(__file__).resolve().parents[1] / 'examples' / 'mini_shop'


class AlphaCliTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.project = Path(temporary.name) / 'shop'
        shutil.copytree(EXAMPLE, self.project)
        self.state = core.State.init(self.project, core.read_json(self.project / 'plan.json'))
        self.addCleanup(self.state.db.close)

    def arguments(self, tag, *extra):
        return ['--project', str(self.project), 'run', '--provider', 'ollama', '--model', tag, *extra]

    def test_local_consent_and_true_done(self):
        model = ScriptedModel('ollama:local-A', 'pass')
        model.provider = 'ollama'
        model.strict_anchors = True
        model.benchmark_model = {'details': {'quantization_level': 'Q4_K_M'}, 'inference_sha256': 'test'}
        fixture = model.complete
        def body_packet(*args):
            patch_json, usage = fixture(*args)
            return json.dumps({'body': json.loads(patch_json)['new']}), usage
        with patch.object(model, 'complete', side_effect=body_packet), patch.object(cli, 'ollama_adapter', return_value=model) as connect:
            with patch('sys.stdin.isatty', return_value=True), patch('builtins.input', side_effect=['NO', 'ALLOW']) as prompt:
                self.assertEqual(cli.main(self.arguments('local-A', '--allow-local-exec')), 2)
                connect.assert_not_called()
                self.assertEqual(cli.main(self.arguments('local-A', '--allow-local-exec')), 0)
                self.assertEqual(cli.main(self.arguments('local-A', '--allow-local-exec')), 0)
                self.assertEqual(prompt.call_count, 2)
        self.assertEqual([node['status'] for node in self.state.get()['nodes'].values()], ['DONE', 'DONE'])
        requests = [event for event in self.state.events() if event['kind'] == 'REQUEST']
        self.assertEqual([event['profile'] for event in requests], ['initial', 'initial'])

    def test_digest_handoff_resumes_a_blocked_node(self):
        model = ScriptedModel('ollama:local-A', 'invalid')
        model.resume_identity = 'digest-A'
        self.assertFalse(core.run(self.state, model, max_calls=6))
        alias = ScriptedModel('ollama:alias-A', 'pass')
        alias.resume_identity = 'digest-A'
        with self.assertRaisesRegex(core.VCPNError, 'BLOCKED'):
            core.run(self.state, alias, max_calls=6)
        other = ScriptedModel('ollama:local-B', 'pass')
        other.resume_identity = 'digest-B'
        self.assertTrue(core.run(self.state, other, max_calls=6))
        self.assertEqual(self.state.get()['calls'], 3)
        self.assertEqual(sum(event['kind']=='HANDOFF_RESUME' for event in self.state.events()), 1)

    def test_matched_control_can_retry_within_same_call_budget(self):
        model = ScriptedModel('matched-control', 'repair')
        self.assertTrue(core.run(self.state, model, mode='A', max_attempts=3, max_calls=2,
                                 control_retries=True))
        state = self.state.get()
        self.assertEqual((state['calls'], state['nodes']['discount']['status']), (2, 'DONE'))
        self.assertFalse(any('header_sha256' in event for event in self.state.events()))

    def test_hyperv_receipt_retries_windows_file_sharing(self):
        reads = [PermissionError(), 'COMPLETE', PermissionError(), 'COMPLETE', 'verified serial receipt']
        with patch.object(Path, 'read_text', side_effect=reads), patch('vcpn.hyperv.time.sleep'):
            self.assertEqual(trial_receipt(Path('trial-1'), time.monotonic()+1), 'verified serial receipt')

    def test_stage2_is_bounded_and_requires_repeated_semantic_failure(self):
        model = ScriptedModel('ollama:local-A', 'pass')
        advisory = LocalModel('ollama', 'http://127.0.0.1:11434', 'upper')
        baseline = model.complete

        def respond(prompt, node, attempt):
            if attempt <= 2:
                if attempt == 2:
                    self.assertIn('Rejected implementation', prompt)
                return json.dumps({'file': node['file'], 'old': '    return total - rate\n',
                                   'new': '    return total + rate\n'}), (20, 10)
            self.assertIn('Check the discount formula.', prompt)
            return baseline(prompt, node, attempt)

        with patch.object(model, 'complete', side_effect=respond), patch.object(
                advisory, 'complete_advice', return_value=('{"advice":"Check the discount formula."}', (40, 5))) as advise:
            self.assertTrue(core.run(self.state, model, mode='E', max_calls=5, adviser=advisory))
            advise.assert_called_once()
            prompt = advise.call_args.args[0]
            self.assertIn('Return ONLY JSON {"advice":"..."}', prompt)
            self.assertNotIn('"file":"...","old"', prompt)
        after = self.state.get()
        self.assertEqual((after['calls'], after['stage2_calls'], after['paid_calls']), (4, 1, 0))
        self.assertEqual(after['nodes']['discount']['status'], 'DONE')

    def test_scoped_checkout_sees_existing_imports_and_prerequisite_signatures(self):
        project = EXAMPLE.parents[1] / 'benchmarks' / 'orderdesk'
        plan = core.read_json(project / 'plan.json')
        states = {node['id']: {'status': 'DONE'} for node in plan['nodes']}
        states['checkout']['status'] = 'PENDING'
        state = {'name': 'OrderDesk', 'plan': plan, 'nodes': states}
        prompt = core.packet(state, plan['nodes'][-1], core.sources(project), 24, core.profile('mid'),
                             'D', None, 3072)
        self.assertIn('from .inventory import reserve', prompt)
        self.assertIn('orderdesk/inventory.py def reserve(order, stock):', prompt)
        self.assertIn('orderdesk/pricing.py def discount(subtotal, coupon):', prompt)
        self.assertIn('orderdesk/order.py def normalize(lines):', prompt)
        self.assertIn('Return a new dict mapping', prompt)
