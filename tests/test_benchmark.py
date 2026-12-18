import json
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from vcpn import benchmark, cli, core
from vcpn.models import Completion, LocalModel


class BenchmarkTests(unittest.TestCase):
    def test_full_line_anchor_handles_crlf_and_original_indentation(self):
        node = {'file': 'shop.py', 'symbol': 'shipping'}
        source = {'shop.py': b'def shipping(n):\r\n    return 5\r\n'}
        response = {'file': 'shop.py', 'old': 'return 5', 'new': '    return 0'}
        with self.assertRaisesRegex(core.PatchError, 'full-line anchor'):
            core.apply_patch(source, node, json.dumps(response), 24, whole_lines=True)
        response.update(old='    return 5\n', new='    return 0\n')
        candidate, _ = core.apply_patch(source, node, json.dumps(response), 24, whole_lines=True)
        self.assertEqual(candidate['shop.py'], b'def shipping(n):\r\n    return 0\r\n')

    def test_ollama_measurements_preserve_unknown_values_and_send_seed(self):
        client = LocalModel('ollama', benchmark.ENDPOINT, benchmark.MODELS[0], seed=17)
        body = {'message': {'content': '{}'}, 'prompt_eval_count': 22, 'eval_count': 0,
                'load_duration': 510, 'prompt_eval_duration': None, 'eval_duration': 13,
                'total_duration': True}
        with patch.object(client.opener, 'open') as open_response:
            open_response.return_value.__enter__.return_value.read.return_value = json.dumps(body).encode()
            result = client.complete_measured('test')
            payload = json.loads(open_response.call_args.args[0].data)
            self.assertEqual(payload['options']['seed'], 17)
        self.assertEqual((result.input_tokens, result.output_tokens), (22, 0))
        self.assertEqual((result.load_ns, result.eval_ns), (510, 13))
        self.assertIsNone(result.prompt_eval_ns)
        self.assertIsNone(result.total_ns)
        self.assertGreaterEqual(result.wall_ns, 0)

    def test_runner_keeps_rejected_response_and_failed_attempt(self):
        model = benchmark.MODELS[0]
        metadata = {'/api/version': {'version': 'mock'}, '/api/show': {},
                    '/api/tags': {'models': [{'name': model, 'digest': 'mock-digest'}]},
                    '/api/ps': {'models': []}}
        with TemporaryDirectory() as directory:
            output = Path(directory) / 'trial.json'
            with patch.object(benchmark, 'metadata', side_effect=lambda _, path, *args: metadata[path]):
                with patch.object(LocalModel, 'complete_measured',
                                  side_effect=[Completion('invalid', None, 5, 100), TimeoutError]):
                    with self.assertRaises(TimeoutError):
                        benchmark.run_trials(model, 42, 1, output)
            report = json.loads(output.read_text(encoding='utf-8'))
        first, second = report['rows']
        self.assertEqual(report['status'], 'INCOMPLETE')
        self.assertEqual((first['mode'], second['mode']), ('A', 'C'))
        self.assertEqual(first['status'], 'STRUCTURE_REJECTED')
        self.assertEqual(first['raw_response'], 'invalid')
        self.assertEqual(len(first['raw_response_sha256']), 64)
        self.assertTrue(second['dispatch_attempted'])
        self.assertEqual(second['status'], 'REQUEST_FAILED')
        self.assertGreaterEqual(second['attempt_wall_ns'], 0)

    def test_complete_pilot_keeps_trials_paired_and_static(self):
        model = benchmark.MODELS[0]
        metadata = {'/api/version': {'version': 'mock'}, '/api/show': {},
                    '/api/tags': {'models': [{'name': model, 'digest': 'mock-digest'}]},
                    '/api/ps': {'models': []}}
        with TemporaryDirectory() as directory:
            output = Path(directory) / 'trial.json'
            with patch.object(benchmark, 'metadata', side_effect=lambda _, path, *args: metadata[path]):
                with patch.object(LocalModel, 'complete_measured', return_value=Completion('invalid', 4, 2, 100)):
                    benchmark.run_trials(model, 42, 2, output)
            report = json.loads(output.read_text(encoding='utf-8'))
            with self.assertRaises(FileExistsError):
                benchmark.run_trials(model, 42, 2, output)
        self.assertEqual(report['status'], 'COMPLETE_STATIC')
        self.assertEqual(report['semantic_verification'], 'NOT_RUN')
        self.assertEqual([row['mode'] for row in report['rows']], list('ACCACAAC'))
        self.assertEqual(len(report['rows']), report['request_cap'])

    def test_fixture_execution_flag_does_not_authorize_real_models(self):
        with TemporaryDirectory() as directory:
            project = Path(directory)
            (project / 'sample.py').write_text('def fix():\n    return 0\n', encoding='utf-8')
            plan = {'nodes': [{'id': 'fix', 'file': 'sample.py', 'symbol': 'fix', 'goal': 'fix',
                               'tests': ['tests.test_sample.TestSample']}]}
            cli.State.init(project, plan).db.close()
            with redirect_stderr(StringIO()) as stderr, patch.object(LocalModel, 'confirm_installed') as connect:
                self.assertEqual(cli.main(['--project', directory, 'run', '--provider', 'ollama',
                                           '--model', 'example', '--allow-exec']), 2)
                connect.assert_not_called()
            self.assertIn('--allow-local-exec or --sandbox hyperv', stderr.getvalue())
