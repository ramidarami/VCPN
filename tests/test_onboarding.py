"""Only parse fixture projects. Never load their modules or run their tests."""
from contextlib import redirect_stdout, redirect_stderr
import io
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from vcpn import cli, core


EXAMPLES = Path(__file__).resolve().parents[1] / 'examples'


class Start(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cap = self.root / '.vcpn'

    def write(self, file, body):
        path = self.root / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding='utf-8')

    def project(self):
        self.write('calc.py', 'raise RuntimeError("PRIVATE")\ndef plus(a, b): return a+b\n')
        self.write('tests/sub/test_calc.py', '''from unittest import TestCase as Base
import calc as m
from calc import plus as add
raise RuntimeError("PRIVATE")
class Addition(Base):
    def test_one(self):
        self.assertEqual(add(1, 2), 3)
    def test_two(self):
        self.assertEqual(m.plus(1, 2), 3)
    def test_unrelated(self):
        add = sum
        self.assertEqual(add([1, 2]), 3)
''')

    def start(self, *args, code=0):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            result = cli.main(['--project', str(self.root), 'start', *args])
        self.assertEqual(result, code, out.getvalue())
        self.assertNotIn('PRIVATE', out.getvalue())
        if code:
            self.assertFalse(self.cap.exists())
        return out.getvalue()

    def data(self):
        state = core.State(self.root)
        try:
            return state.get()
        finally:
            state.db.close()

    def test_reject_invalid_discovery_path_even_if_linked_method_exists(self):
        self.project()
        self.write('tests/unsafe-name/test_extra.py', '')
        self.assertIn('Unsupported unittest module path', self.start('plus', '--accept', code=2))

    def test_preview_is_read_only_and_aliases_are_scoped(self):
        self.project()
        before = core.sources(self.root)
        preview = self.start('덧셈을 수정')
        self.assertIn('calc.py:plus', preview)
        self.assertIn('tests.sub.test_calc.Addition.test_one', preview)
        self.assertIn('tests.sub.test_calc.Addition.test_two', preview)
        self.assertNotIn('test_unrelated', preview)
        self.assertIn('2 of 3', preview)
        self.assertFalse(self.cap.exists())
        self.assertEqual(before, core.sources(self.root))
        self.assertIn('--accept --revision ' + core.revision(before), preview)

    def test_create_from_goal_preserves_sources_and_pending_state(self):
        shutil.copytree(EXAMPLES / 'mini_shop', self.root, dirs_exist_ok=True)
        before = core.sources(self.root)
        goal = 'Fix discount and shipping'
        preview = self.start(goal)
        self.assertIn('2 of 3', preview)
        result = self.start(goal, '--accept', '--revision', core.revision(before))
        self.assertIn('vcpn next', result)
        data = self.data()
        self.assertEqual(data['identity']['objective'], goal)
        first, second = data['plan']['nodes']
        self.assertEqual([first['symbol'], second['symbol']], ['discount', 'shipping'])
        self.assertEqual(first['tests'], ['tests.test_shop.ShopTests.test_discount'])
        self.assertEqual(second['depends'], [first['id']])
        self.assertEqual(data['calls'], 0)
        self.assertEqual({v['status'] for v in data['nodes'].values()}, {'PENDING'})
        self.assertEqual(before, core.sources(self.root))

    def test_no_plan_file_needed_and_helper_not_assumed(self):
        shutil.copytree(EXAMPLES / 'regression_demo', self.root, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns('plan.json'))
        self.start('Fix large orders', '--accept')
        node, = self.data()['plan']['nodes']
        self.assertEqual(node['symbol'], 'shipping_fee')
        self.assertEqual(len(node['tests']), 2)

    def test_ambiguous_goal_requires_selection_and_respects_order(self):
        shutil.copytree(EXAMPLES / 'mini_shop', self.root, dirs_exist_ok=True)
        self.assertIn('--target shop/cart.py:discount', self.start('Fix orders'))
        self.start('Fix orders', '--accept', code=2)
        self.start('Fix orders', '--target', 'shop/checkout.py:shipping',
                   '--target', 'shop/cart.py:discount', '--accept')
        self.assertEqual([n['symbol'] for n in self.data()['plan']['nodes']], ['shipping', 'discount'])

    def test_explicit_check_is_additive_and_requires_one_target(self):
        self.project()
        extra = 'tests.sub.test_calc.Addition.test_unrelated'
        self.start('Fix', '--check', extra, '--accept', code=2)
        self.start('Fix', '--target', 'calc.py:plus', '--check', extra + '_typo', '--accept', code=2)
        self.start('Fix', '--target', 'calc.py:plus', '--check', extra, '--accept')
        self.assertEqual(len(self.data()['plan']['nodes'][0]['tests']), 3)

    def test_indirect_check_is_only_allowed_when_explicit(self):
        self.project()
        self.write('extra.py', 'def helper(x): return x')
        target = ('Fix helper', '--target', 'extra.py:helper')
        self.start(*target, '--accept', code=2)
        self.start(*target, '--check', 'tests.sub.test_calc.Addition.test_one', '--accept')
        self.assertEqual(self.data()['plan']['nodes'][0]['file'], 'extra.py')

    def test_missing_unsupported_or_malformed_tests(self):
        self.start(' ', '--accept', code=2)
        self.start('Fix', '--accept', code=2)
        self.write('calc.py', 'def plus(): pass')
        for case in ['def test_plus(): pass', 'class C:\n    def test_plus(self): pass',
                     'import unittest\nclass C(unittest.TestCase):\n    @unittest.skip("skip")\n'
                     '    def test_plus(self): pass', 'def PRIVATE(:']:
            with self.subTest(case=case):
                self.write('tests/test_calc.py', case)
                self.start('Fix', '--accept', code=2)

    def test_targets_must_be_safe_unique_module_functions(self):
        self.project()
        self.write('tests/inside.py', 'def plus(): pass')
        for path in ('../calc.py', '/calc.py', r'..\calc.py', 'tests/inside.py', '.venv/calc.py'):
            self.start('Fix', '--target', path + ':plus', '--accept', code=2)
        self.start('Fix', '--target', 'calc.py:plus', '--target', 'calc.py:plus', '--accept', code=2)
        for extra in ('def plus(): pass', 'class C:\n    def plus(self): pass', 'plus = 1'):
            self.write('calc.py', 'def plus(): pass\n' + extra)
            self.start('Fix', '--target', 'calc.py:plus', '--accept', code=2)

    def test_reject_source_change_after_preview_and_during_init(self):
        self.project()
        old = core.revision(core.sources(self.root))
        self.write('data.txt', 'new')
        self.start('Fix', '--revision', old, '--accept', code=2)
        snapshot = core.sources(self.root)
        with patch.object(core, 'sources', side_effect=[snapshot, {**snapshot, 'data.txt': b'changed'}]):
            self.start('Fix', '--accept', code=2)

    def test_existing_capsule_never_opened_or_overwritten(self):
        self.project()
        self.write('.vcpn/state.sqlite', 'keep')
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(['--project', str(self.root), 'start', 'Fix', '--accept']), 2)
        self.assertEqual((self.cap / 'state.sqlite').read_bytes(), b'keep')
