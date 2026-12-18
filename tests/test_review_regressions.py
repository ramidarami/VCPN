"""Independent review regression cases; no inference model required."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from vcpn import core
from vcpn.core import State, VCPNError, PatchError, apply_patch, packet, profile, sources, verify, run, read_json
from vcpn.models import LocalModel, ScriptedModel

ROOT = Path(__file__).resolve().parents[1]


class ReviewRegressions(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / 'project'
        shutil.copytree(ROOT / 'examples/mini_shop', self.root)
        self.plan = read_json(self.root / 'plan.json')
        self.addCleanup(self.temp.cleanup)

    def init(self):
        s = State.init(self.root, self.plan)
        self.addCleanup(s.db.close)
        return s

    def edit(self, body, old, new, fenced=False):
        src = {'sample.py': body.encode()}
        node = {'file': 'sample.py', 'symbol': 'target'}
        raw = json.dumps({'file': 'sample.py', 'old': old, 'new': new})
        if fenced:
            raw = '```json\n' + raw + '\n```'
        return apply_patch(src, node, raw, 24)[0]['sample.py'].decode()

    def test_missing_newline_before_next_function(self):
        self.assertEqual(self.edit('def target():\n    return 1\ndef other():\n    return 3\n', '    return 1\n', '    return 2'), 'def target():\n    return 2\ndef other():\n    return 3\n')

    def test_single_fenced_json(self):
        self.assertEqual(self.edit('def target():\n    return 1\n', 'return 1', 'return 2', fenced=True), 'def target():\n    return 2\n')

    def test_no_legacy_byte_proxy_preflight(self):
        self.plan['nodes'][0]['goal'] += 'x' * 6800
        s = self.init()
        adapter = LocalModel('ollama', 'http://127.0.0.1:1', 'test', 8192)
        with patch.object(adapter.opener, 'open', side_effect=TimeoutError) as send:
            self.assertFalse(run(s, adapter))
            send.assert_called_once()
            self.assertIn(self.plan['nodes'][0]['goal'],json.loads(send.call_args.args[0].data)['messages'][-1]['content'])
        d = s.get()
        self.assertEqual(d['calls'], 1)
        self.assertEqual(d['nodes']['discount']['attempts'], 1)
        self.assertFalse(any(e['kind'] == 'CONTEXT_LIMIT' for e in s.events()))

    def test_fixtures_and_single_final_execution(self):
        (self.root / 'tests' / 'fixture.json').write_text('{"value": 42}', encoding='utf-8')
        (self.root / 'tests' / 'test_data.py').write_text('''import json, unittest
from pathlib import Path
class DataTests(unittest.TestCase):
    def test_fixture_once(self):
        data = Path(__file__).with_name('fixture.json')
        self.assertEqual(json.loads(data.read_text())['value'], 42)
        marker = Path('marker')
        self.assertFalse(marker.exists(), 'test executed twice')
        marker.touch()
''', encoding='utf-8')
        result = verify(sources(self.root), ['tests.test_data.DataTests.test_fixture_once'], full=True)
        # Other deliberately incomplete sample tests still fail; data test must run exactly once and pass.
        self.assertIn('Ran 4 tests', result[2])
        self.assertNotIn('test_fixture_once', result[2])

    def test_final_suite_no_duplicates(self):
        src = {'tests/__init__.py': b'', 'tests/test_unique.py': b'''import unittest
class One(unittest.TestCase):
    n=0
    def test_once(self):
        type(self).n+=1
        self.assertEqual(type(self).n, 1)
'''}
        ok, _, log = verify(src, ['tests.test_unique.One.test_once'], full=True)
        self.assertTrue(ok, log)
        self.assertIn('Ran 1 test', log)

    def test_normal_repository_above_legacy_ceiling(self):
        for i in range(100):
            (self.root / f'extra_{i}.py').write_text('#' + 'x'*5000 + '\n', encoding='utf-8')
        s = self.init()
        self.assertGreater(len(sources(self.root)), 80)
        self.assertEqual(s.get()['revision'], core.revision(sources(self.root)))
